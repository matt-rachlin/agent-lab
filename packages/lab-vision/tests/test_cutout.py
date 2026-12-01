"""Tests for the BiRefNet cutout loader ABI, the /remove_background route, and
the client surface (remove_background + the newly exposed upscale knobs).

These are no-GPU unit tests: the real BiRefNet weights are never downloaded and
CUDA is never touched. Route behavior is exercised through a stub ``VisionService``
and the client through an httpx ``MockTransport``, mirroring ``test_enhancement``.
"""

from __future__ import annotations

import base64
import json

import httpx
from fastapi.testclient import TestClient
from lab.vision.client import VisionClient
from lab.vision.loaders.base import Loader
from lab.vision.loaders.birefnet import SPEC as BIREFNET_SPEC
from lab.vision.loaders.birefnet import BiRefNetLoader, _work_size
from lab.vision.service import VisionService, _encode_png, create_app
from lab.vision.tasks import (
    MetricsPayload,
    RemoveBackgroundPayload,
    RemoveBackgroundResponse,
    UpscalePayload,
    UpscaleResponse,
)
from PIL import Image

ZERO_METRICS = MetricsPayload(
    model="stub",
    lease_ms=1.0,
    inference_ms=0.5,
    peak_vram_bytes=8192,
    idle_allocated_bytes=0,
    idle_reserved_bytes=0,
)


def test_birefnet_loader_implements_frozen_abi() -> None:
    loader = BiRefNetLoader()
    assert isinstance(loader, Loader)
    assert loader.spec == BIREFNET_SPEC
    assert loader.spec.format == "safetensors"
    assert loader.spec.checkpoint.endswith(".safetensors")
    assert len(loader.spec.revision) == 40
    assert loader.loaded is False


def test_birefnet_spec_is_pinned_and_mit() -> None:
    assert BIREFNET_SPEC.key == "birefnet-dynamic"
    assert BIREFNET_SPEC.model_id == "ZhengPeng7/BiRefNet_dynamic"
    assert BIREFNET_SPEC.checkpoint == "model.safetensors"
    assert BIREFNET_SPEC.license_id == "mit"
    assert BIREFNET_SPEC.revision == "280306042f57b7a33854319da62fd86aaa89ec4c"


def test_work_size_floors_to_multiple_of_32_and_caps_long_side() -> None:
    # No upscaling: a small image stays put but is floored to a /32 grid.
    assert _work_size(100, 100, 1024) == (96, 96)
    # The long side is capped at max_side and both sides floored to /32.
    w, h = _work_size(4000, 3000, 1024)
    assert max(w, h) <= 1024
    assert w % 32 == 0
    assert h % 32 == 0
    # Aspect ratio is roughly preserved (4:3).
    assert abs((w / h) - (4000 / 3000)) < 0.05
    # A tiny image never collapses below the 32-px stride.
    assert _work_size(10, 5, 1024) == (32, 32)


class _StubCutoutService(VisionService):
    def __init__(self) -> None:
        pass

    def remove_background(self, payload: RemoveBackgroundPayload) -> RemoveBackgroundResponse:
        rgba = Image.new("RGBA", (8, 8), (10, 20, 30, 128))
        encoded, sha = _encode_png(rgba)
        return RemoveBackgroundResponse(
            image_base64=encoded,
            sha256=sha,
            width=8,
            height=8,
            alpha_mean=0.5,
            method="birefnet-dynamic",
            model="ZhengPeng7/BiRefNet_dynamic",
            metrics=ZERO_METRICS,
        )


def test_remove_background_route_returns_alpha_and_rgba() -> None:
    client = TestClient(create_app(_StubCutoutService()))
    response = client.post("/remove_background", json={"image_base64": "eA==", "resolution": 512})
    assert response.status_code == 200
    body = response.json()
    assert body["alpha_mean"] == 0.5
    assert body["method"] == "birefnet-dynamic"
    assert body["model"] == "ZhengPeng7/BiRefNet_dynamic"
    # The returned image really is RGBA (alpha channel present).
    raw = base64.b64decode(body["image_base64"])
    with Image.open(__import__("io").BytesIO(raw)) as decoded:
        assert decoded.mode == "RGBA"


def test_remove_background_payload_rejects_out_of_range_resolution() -> None:
    RemoveBackgroundPayload(image_base64="eA==", resolution=1024)
    for bad in (128, 4096):
        try:
            RemoveBackgroundPayload(image_base64="eA==", resolution=bad)
        except ValueError:
            continue
        raise AssertionError(f"resolution={bad} should be rejected")


def _capturing_client(captured: dict[str, object]) -> VisionClient:
    """A VisionClient whose transport records the last request and returns a canned
    RemoveBackground/Upscale response, so we can assert what the client sent."""

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = request.url.path
        captured["json"] = json.loads(request.content.decode())
        captured["timeout"] = request.extensions.get("timeout")
        if request.url.path == "/remove_background":
            body = RemoveBackgroundResponse(
                image_base64="eA==",
                sha256="0" * 64,
                width=8,
                height=8,
                alpha_mean=0.25,
                method="birefnet-dynamic",
                model="ZhengPeng7/BiRefNet_dynamic",
                metrics=ZERO_METRICS,
            ).model_dump()
        else:
            body = _upscale_stub().model_dump()
        return httpx.Response(200, json=body)

    client = VisionClient()
    client._client = httpx.Client(
        transport=httpx.MockTransport(handler), base_url="http://lab-vision"
    )
    return client


def _upscale_stub() -> UpscaleResponse:
    encoded, sha = _encode_png(Image.new("RGB", (4, 4)))
    return UpscaleResponse(
        image_base64=encoded,
        sha256=sha,
        width=4,
        height=4,
        scale=4,
        method="realesrgan-x4plus",
        model="stub",
        metrics=ZERO_METRICS,
    )


def test_client_remove_background_posts_expected_payload(tmp_path: object) -> None:
    from pathlib import Path

    image_path = Path(str(tmp_path)) / "in.png"
    Image.new("RGB", (4, 4)).save(image_path)
    captured: dict[str, object] = {}
    client = _capturing_client(captured)
    result = client.remove_background(image_path, resolution=768, timeout=250.0)
    assert result.alpha_mean == 0.25
    assert captured["url"] == "/remove_background"
    assert captured["json"] == {"image_base64": captured["json"]["image_base64"], "resolution": 768}  # type: ignore[index]
    # The per-request timeout override reached the transport (read leg = 250 s).
    assert captured["timeout"]["read"] == 250.0  # type: ignore[index]


def test_client_upscale_surfaces_tile_overlap_and_timeout(tmp_path: object) -> None:
    from pathlib import Path

    image_path = Path(str(tmp_path)) / "in.png"
    Image.new("RGB", (4, 4)).save(image_path)
    captured: dict[str, object] = {}
    client = _capturing_client(captured)
    client.upscale(image_path, model="swin2sr", tile=256, overlap=16, timeout=300.0)
    sent = captured["json"]
    assert isinstance(sent, dict)
    assert sent["tile"] == 256
    assert sent["overlap"] == 16
    assert sent["model"] == "swin2sr"
    assert captured["timeout"]["read"] == 300.0  # type: ignore[index]


def test_upscale_payload_carries_tile_overlap_defaults() -> None:
    payload = UpscalePayload(image_base64="eA==")
    assert payload.tile == 512
    assert payload.overlap == 32
