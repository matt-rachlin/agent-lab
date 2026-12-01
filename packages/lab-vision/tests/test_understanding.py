"""Tests for the Florence-2 caption/OCR loader and its routes."""

from __future__ import annotations

from fastapi.testclient import TestClient
from lab.vision.loaders.base import Loader
from lab.vision.loaders.florence2 import (
    OCR_WITH_REGION,
    SPEC,
    Florence2Loader,
    _as_text,
    _box_from_quad,
    _regions_from_ocr,
)
from lab.vision.loaders.wd_tagger import SPEC as WD_SPEC
from lab.vision.loaders.wd_tagger import WdTaggerLoader
from lab.vision.service import VisionService, create_app
from lab.vision.tasks import (
    CaptionPayload,
    CaptionResponse,
    MetricsPayload,
    OcrPayload,
    OcrResponse,
    TagItemPayload,
    TagPayload,
    TagResponse,
    TextRegionPayload,
)

ZERO_METRICS = MetricsPayload(
    model="florence-community/Florence-2-large-ft",
    lease_ms=1.0,
    inference_ms=0.5,
    peak_vram_bytes=2048,
    idle_allocated_bytes=0,
    idle_reserved_bytes=0,
)


def test_florence_loader_implements_frozen_abi() -> None:
    loader = Florence2Loader()
    assert isinstance(loader, Loader)
    assert loader.spec == SPEC
    assert SPEC.format == "safetensors"
    assert SPEC.checkpoint == "model.safetensors"
    assert len(SPEC.revision) == 40
    assert SPEC.license_id == "mit"
    assert loader.loaded is False


def test_as_text_handles_str_and_label_dict() -> None:
    assert _as_text("  a cat  ") == "a cat"
    assert _as_text({"labels": ["STOP", " AHEAD "]}) == "STOP AHEAD"


def test_box_from_quad_takes_bounding_extent() -> None:
    box = _box_from_quad([10, 20, 40, 22, 42, 60, 8, 58])
    assert box is not None
    assert (box.x_min, box.y_min, box.x_max, box.y_max) == (8.0, 20.0, 42.0, 60.0)


def test_box_from_quad_rejects_degenerate_and_malformed() -> None:
    assert _box_from_quad([0, 0, 0, 0, 0, 0, 0, 0]) is None
    assert _box_from_quad([1, 2, 3, 4]) is None


def test_regions_from_ocr_pairs_labels_with_boxes() -> None:
    parsed = {
        "quad_boxes": [[10, 20, 40, 22, 42, 60, 8, 58]],
        "labels": ["EXIT"],
    }
    regions = _regions_from_ocr(parsed)
    assert len(regions) == 1
    assert regions[0].text == "EXIT"
    assert OCR_WITH_REGION.startswith("<OCR")


class _StubFlorenceService(VisionService):
    def __init__(self) -> None:
        pass

    def caption(self, payload: CaptionPayload) -> CaptionResponse:
        return CaptionResponse(text=f"caption:{payload.detail}", model="stub", metrics=ZERO_METRICS)

    def ocr(self, payload: OcrPayload) -> OcrResponse:
        regions = (
            [TextRegionPayload(text="HI", bbox=(1, 2, 3, 4))] if payload.with_regions else None
        )
        return OcrResponse(text="HI", regions=regions, model="stub", metrics=ZERO_METRICS)


def test_caption_route() -> None:
    client = TestClient(create_app(_StubFlorenceService()))
    response = client.post("/caption", json={"image_base64": "eA==", "detail": "detailed"})
    assert response.status_code == 200
    assert response.json()["text"] == "caption:detailed"


def test_ocr_route_with_regions() -> None:
    client = TestClient(create_app(_StubFlorenceService()))
    response = client.post("/ocr", json={"image_base64": "eA==", "with_regions": True})
    assert response.status_code == 200
    body = response.json()
    assert body["text"] == "HI"
    assert body["regions"] == [{"text": "HI", "bbox": [1.0, 2.0, 3.0, 4.0]}]


def test_wd_tagger_loader_implements_frozen_abi() -> None:
    loader = WdTaggerLoader()
    assert isinstance(loader, Loader)
    assert loader.spec == WD_SPEC
    assert WD_SPEC.checkpoint == "model.safetensors"
    assert len(WD_SPEC.revision) == 40
    assert WD_SPEC.license_id == "apache-2.0"
    assert loader.loaded is False


class _StubTagService(VisionService):
    def __init__(self) -> None:
        pass

    def tag(self, payload: TagPayload) -> TagResponse:
        tags = [
            TagItemPayload(tag="1girl", prob=0.99, category="general"),
            TagItemPayload(tag="general", prob=0.9, category="rating"),
        ]
        return TagResponse(tags=tags, model="stub", metrics=ZERO_METRICS)


def test_tag_route() -> None:
    client = TestClient(create_app(_StubTagService()))
    response = client.post("/tag", json={"image_base64": "eA==", "threshold": 0.35})
    assert response.status_code == 200
    body = response.json()
    assert body["tags"][0]["tag"] == "1girl"
    assert body["tags"][0]["category"] == "general"
