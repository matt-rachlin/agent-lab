"""Tests for the geometry loaders (depth) and their routes."""

from __future__ import annotations

import base64

import numpy as np
from fastapi.testclient import TestClient
from lab.vision.loaders.base import Loader
from lab.vision.loaders.depth_anything import SPEC as DEPTH_SPEC
from lab.vision.loaders.depth_anything import DepthAnythingLoader
from lab.vision.loaders.upernet import SPEC as UPERNET_SPEC
from lab.vision.loaders.upernet import UperNetLoader
from lab.vision.loaders.vitpose import COCO17_KEYPOINTS, VitPoseLoader
from lab.vision.loaders.vitpose import SPEC as VITPOSE_SPEC
from lab.vision.ops.palette import ADE20K_PALETTE, colorize
from lab.vision.service import VisionService, _encode_png, create_app
from lab.vision.tasks import (
    DepthPayload,
    DepthResponse,
    KeypointPayload,
    MetricsPayload,
    PersonPayload,
    PosePayload,
    PoseResponse,
    SemanticSegPayload,
    SemanticSegResponse,
)
from PIL import Image

ZERO_METRICS = MetricsPayload(
    model=DEPTH_SPEC.model_id,
    lease_ms=1.0,
    inference_ms=0.5,
    peak_vram_bytes=4096,
    idle_allocated_bytes=0,
    idle_reserved_bytes=0,
)


def test_depth_loader_implements_frozen_abi() -> None:
    loader = DepthAnythingLoader()
    assert isinstance(loader, Loader)
    assert loader.spec == DEPTH_SPEC
    assert DEPTH_SPEC.checkpoint == "model.safetensors"
    assert len(DEPTH_SPEC.revision) == 40
    assert DEPTH_SPEC.license_id == "apache-2.0"  # Small is the only Apache tier
    assert loader.loaded is False


def test_encode_png_roundtrips_and_hashes() -> None:
    image = Image.new("L", (4, 4), 128)
    encoded, digest = _encode_png(image)
    raw = base64.b64decode(encoded)
    assert raw[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(digest) == 64
    # Deterministic content -> stable hash.
    again, digest_again = _encode_png(image)
    assert digest == digest_again
    assert again == encoded


class _StubDepthService(VisionService):
    def __init__(self) -> None:
        pass

    def depth(self, payload: DepthPayload) -> DepthResponse:
        encoded: str | None = None
        sha: str | None = None
        if payload.output == "map":
            encoded, sha = _encode_png(Image.new("L", (8, 8), 200))
        return DepthResponse(
            image_base64=encoded,
            sha256=sha,
            near_is_white=True,
            min_value=0.1,
            max_value=9.0,
            mean_value=3.0,
            width=8,
            height=8,
            model="stub",
            metrics=ZERO_METRICS,
        )


def test_depth_route_map_returns_png() -> None:
    client = TestClient(create_app(_StubDepthService()))
    response = client.post("/depth", json={"image_base64": "eA==", "output": "map"})
    assert response.status_code == 200
    body = response.json()
    assert body["near_is_white"] is True
    assert body["image_base64"] is not None
    assert body["sha256"] is not None


def test_depth_route_stats_omits_image() -> None:
    client = TestClient(create_app(_StubDepthService()))
    response = client.post("/depth", json={"image_base64": "eA==", "output": "stats"})
    assert response.status_code == 200
    body = response.json()
    assert body["image_base64"] is None
    assert body["max_value"] == 9.0


def test_upernet_loader_implements_frozen_abi() -> None:
    loader = UperNetLoader()
    assert isinstance(loader, Loader)
    assert loader.spec == UPERNET_SPEC
    assert UPERNET_SPEC.license_id == "mit"
    assert loader.loaded is False


def test_ade20k_palette_is_150_and_colorize_clamps() -> None:
    assert len(ADE20K_PALETTE) == 150
    labels = np.array([[0, 149], [200, 5]], dtype=np.int64)
    rgb = colorize(labels)
    assert rgb.shape == (2, 2, 3)
    assert tuple(int(v) for v in rgb[0, 0]) == ADE20K_PALETTE[0]
    assert tuple(int(v) for v in rgb[1, 0]) == ADE20K_PALETTE[149]  # 200 clamps to 149


class _StubSegService(VisionService):
    def __init__(self) -> None:
        pass

    def segment_semantic(self, payload: SemanticSegPayload) -> SemanticSegResponse:
        encoded, sha = _encode_png(Image.new("RGB", (8, 8), ADE20K_PALETTE[4]))
        return SemanticSegResponse(
            image_base64=encoded,
            sha256=sha,
            labels=["wall", "tree"],
            palette="ade20k-150",
            model="stub",
            metrics=ZERO_METRICS,
        )


def test_segment_semantic_route() -> None:
    client = TestClient(create_app(_StubSegService()))
    response = client.post("/segment_semantic", json={"image_base64": "eA=="})
    assert response.status_code == 200
    body = response.json()
    assert body["palette"] == "ade20k-150"
    assert body["labels"] == ["wall", "tree"]


def test_vitpose_loader_abi_and_keypoint_order() -> None:
    loader = VitPoseLoader()
    assert isinstance(loader, Loader)
    assert loader.spec == VITPOSE_SPEC
    assert VITPOSE_SPEC.license_id == "apache-2.0"
    assert loader.loaded is False
    assert len(COCO17_KEYPOINTS) == 17
    assert COCO17_KEYPOINTS[0] == "nose"
    assert COCO17_KEYPOINTS[5:7] == ("left_shoulder", "right_shoulder")


class _StubPoseService(VisionService):
    def __init__(self) -> None:
        pass

    def pose(self, payload: PosePayload) -> PoseResponse:
        kps = [KeypointPayload(x=1.0, y=2.0, score=0.9, name=name) for name in COCO17_KEYPOINTS]
        person = PersonPayload(bbox=(0, 0, 10, 20), score=0.8, keypoints=kps)
        return PoseResponse(people=[person], model="stub", metrics=[ZERO_METRICS, ZERO_METRICS])


def test_pose_route_returns_17_keypoints() -> None:
    client = TestClient(create_app(_StubPoseService()))
    response = client.post("/pose", json={"image_base64": "eA=="})
    assert response.status_code == 200
    body = response.json()
    assert len(body["people"]) == 1
    assert len(body["people"][0]["keypoints"]) == 17
    assert len(body["metrics"]) == 2  # two leased GPU calls: RT-DETR then ViTPose
