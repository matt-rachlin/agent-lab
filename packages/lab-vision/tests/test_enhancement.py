"""Tests for the upscale loaders, the tiling helper, and the /upscale route."""

from __future__ import annotations

import itertools

from fastapi.testclient import TestClient
from lab.vision.loaders._tiling import _starts, tiled_upscale
from lab.vision.loaders.base import Loader
from lab.vision.loaders.esrgan import SPEC as ESRGAN_SPEC
from lab.vision.loaders.esrgan import RealEsrganLoader
from lab.vision.loaders.swin2sr import SPEC as SWIN_SPEC
from lab.vision.loaders.swin2sr import Swin2SRLoader
from lab.vision.service import VisionService, _encode_png, create_app
from lab.vision.tasks import MetricsPayload, UpscalePayload, UpscaleResponse
from PIL import Image

ZERO_METRICS = MetricsPayload(
    model="stub",
    lease_ms=1.0,
    inference_ms=0.5,
    peak_vram_bytes=8192,
    idle_allocated_bytes=0,
    idle_reserved_bytes=0,
)


def test_upscale_loaders_implement_frozen_abi() -> None:
    for loader, spec in ((RealEsrganLoader(), ESRGAN_SPEC), (Swin2SRLoader(), SWIN_SPEC)):
        assert isinstance(loader, Loader)
        assert loader.spec == spec
        assert spec.format == "safetensors"
        assert spec.checkpoint.endswith(".safetensors")
        assert len(spec.revision) == 40
        assert loader.loaded is False


def test_esrgan_checkpoint_is_top_level_file() -> None:
    assert ESRGAN_SPEC.checkpoint == "RealESRGAN_x4plus.safetensors"
    assert ESRGAN_SPEC.license_id == "bsd-3-clause"


def test_starts_cover_and_flush_last_tile() -> None:
    assert _starts(100, 256, 224) == [0]  # smaller than a tile
    starts = _starts(1000, 256, 224)
    assert starts[0] == 0
    assert starts[-1] == 1000 - 256  # flush last tile
    assert all(b > a for a, b in itertools.pairwise(starts))


def test_tiled_upscale_reconstructs_full_canvas() -> None:
    # A fake x2 "model" (nearest resize) must tile to an artefact-free 2x canvas.
    source = Image.new("RGB", (200, 150))
    for x in range(200):
        for y in range(0, 150, 30):
            source.putpixel((x, y), (x % 256, 0, 0))

    def fake_x2(tile: Image.Image) -> Image.Image:
        return tile.resize((tile.width * 2, tile.height * 2), Image.Resampling.NEAREST)

    out = tiled_upscale(source, fake_x2, scale=2, tile=64, overlap=16)
    assert out.size == (400, 300)
    reference = source.resize((400, 300), Image.Resampling.NEAREST)
    assert out.tobytes() == reference.tobytes()  # seam-crop yields the exact canvas


class _StubUpscaleService(VisionService):
    def __init__(self) -> None:
        pass

    def upscale(self, payload: UpscalePayload) -> UpscaleResponse:
        encoded, sha = _encode_png(Image.new("RGB", (16, 16), (10, 20, 30)))
        method = "swin2sr-classical-x4" if payload.model == "swin2sr" else "realesrgan-x4plus"
        return UpscaleResponse(
            image_base64=encoded,
            sha256=sha,
            width=16,
            height=16,
            scale=4,
            method=method,
            model=payload.model,
            metrics=ZERO_METRICS,
        )


def test_upscale_route_selects_backend() -> None:
    client = TestClient(create_app(_StubUpscaleService()))
    response = client.post("/upscale", json={"image_base64": "eA==", "model": "swin2sr"})
    assert response.status_code == 200
    assert response.json()["method"] == "swin2sr-classical-x4"
