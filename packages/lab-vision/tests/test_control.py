"""Tests for the weightless ControlNet preprocessor ops and /control route."""

from __future__ import annotations

import numpy as np
import pytest
from fastapi.testclient import TestClient
from lab.vision.gpu_worker import InProcessWorkerManager
from lab.vision.ops.canny import canny, softedge_approx
from lab.vision.ops.tile import tile
from lab.vision.service import VisionService, create_app
from PIL import Image


def _structured_image() -> Image.Image:
    array = np.zeros((64, 64, 3), dtype=np.uint8)
    array[16:48, 16:48] = 255  # a white square gives real edges to detect
    return Image.fromarray(array, "RGB")


def test_canny_is_white_on_black_at_source_resolution() -> None:
    edges = canny(_structured_image())
    assert edges.size == (64, 64)
    assert edges.mode == "RGB"
    values = np.asarray(edges)
    assert values.max() == 255  # detected edges are white
    assert values.min() == 0  # background is black
    assert (values > 0).sum() > 0  # something was actually detected


def test_canny_rejects_bad_thresholds() -> None:
    with pytest.raises(ValueError, match="low < high"):
        canny(_structured_image(), low=200, high=100)


def test_softedge_blur_widens_the_edge_band() -> None:
    image = _structured_image()
    hard = np.asarray(canny(image))
    soft = np.asarray(softedge_approx(image, blur=5))
    assert (soft > 0).sum() >= (hard > 0).sum()  # blur spreads the edge


def test_tile_preserves_size_and_colour_low_frequency() -> None:
    image = _structured_image()
    control = tile(image, downscale=4, blur=3)
    assert control.size == image.size
    assert control.mode == "RGB"
    # Mean colour is preserved by a low-pass filter.
    assert abs(np.asarray(control).mean() - np.asarray(image).mean()) < 20.0


def test_tile_rejects_even_blur() -> None:
    with pytest.raises(ValueError, match="odd kernel"):
        tile(_structured_image(), blur=4)


def test_control_route_canny_and_tile() -> None:
    import base64
    import io

    buffer = io.BytesIO()
    _structured_image().save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    client = TestClient(create_app(InProcessWorkerManager(VisionService())))
    for kind, method in (
        ("canny", "canny"),
        ("tile", "tile"),
        ("softedge", "softedge-approx-canny"),
    ):
        response = client.post("/control", json={"image_base64": encoded, "kind": kind})
        assert response.status_code == 200
        body = response.json()
        assert body["kind"] == kind
        assert body["method"] == method
        assert body["width"] == 64
        assert len(body["sha256"]) == 64
