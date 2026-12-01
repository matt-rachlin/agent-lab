"""Tests for the RT-DETR closed-set detection loader and route."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from lab.vision.loaders.base import Loader, ModelLoadError
from lab.vision.loaders.rtdetr import SPEC as RTDETR_SPEC
from lab.vision.loaders.rtdetr import RtDetrLoader
from lab.vision.service import VisionService, create_app
from lab.vision.tasks import DetectionPayload, DetectPayload, DetectResponse, MetricsPayload

ZERO_METRICS = MetricsPayload(
    model=RTDETR_SPEC.model_id,
    lease_ms=1.0,
    inference_ms=0.5,
    peak_vram_bytes=4096,
    idle_allocated_bytes=0,
    idle_reserved_bytes=0,
)


def test_rtdetr_loader_implements_frozen_abi() -> None:
    loader = RtDetrLoader()
    assert isinstance(loader, Loader)
    assert loader.spec == RTDETR_SPEC
    assert RTDETR_SPEC.checkpoint == "model.safetensors"
    assert len(RTDETR_SPEC.revision) == 40
    assert RTDETR_SPEC.license_id == "apache-2.0"
    assert loader.loaded is False


class _StubRtDetrService(VisionService):
    def __init__(self) -> None:
        pass

    def detect_rtdetr(self, payload: DetectPayload) -> DetectResponse:
        return DetectResponse(
            objects=[
                DetectionPayload(label=payload.query, bbox=(1, 2, 3, 4), score=0.8),
                DetectionPayload(label=payload.query, bbox=(5, 6, 7, 8), score=0.7),
            ],
            count=2,
            model=RTDETR_SPEC.model_id,
            metrics=ZERO_METRICS,
        )


def test_detect_rtdetr_route_counts() -> None:
    client = TestClient(create_app(_StubRtDetrService()))
    response = client.post("/detect_rtdetr", json={"image_base64": "eA==", "query": "apple"})
    assert response.status_code == 200
    assert response.json()["count"] == 2


def test_rtdetr_require_loaded_guards_before_load() -> None:
    loader = RtDetrLoader()
    with pytest.raises(ModelLoadError, match="not loaded"):
        loader._require_loaded()
