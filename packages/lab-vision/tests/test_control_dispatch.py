"""Tests for the ControlNet-Union control-image dispatch (``lab.vision.control``).

Covers every union kind's dispatch (GPU loaders faked like the sidecar tests), the
named ``UnsupportedControlType`` refusal, the weightless kinds producing a genuinely
transformed image, and the OpenPose skeleton conventions (Neck midpoint + limb colour).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pytest
from lab.diffusion.pipelines.controlled_t2i import (
    _PREPROCESS_KIND,
    CONTROL_UNION_INDEX,
    preprocess_control_images,
)
from lab.diffusion.request import ControlSignal, GenerationRequest
from lab.vision.control import (
    SUPPORTED_CONTROL_KINDS,
    ControlPreprocessor,
    UnsupportedControlType,
    preprocess,
)
from lab.vision.loaders.base import Device, ModelSpec
from lab.vision.loaders.depth_anything import SPEC as DEPTH_SPEC
from lab.vision.loaders.rtdetr import SPEC as RTDETR_SPEC
from lab.vision.loaders.upernet import SPEC as UPERNET_SPEC
from lab.vision.loaders.vitpose import SPEC as VITPOSE_SPEC
from lab.vision.ops.mask_ops import binarize, dilate, feather, repaint_control
from lab.vision.ops.normal import depth_to_normal
from lab.vision.ops.skeleton import (
    LIMB_SEQ,
    OPENPOSE18_KEYPOINTS,
    POSE_COLORS,
    coco17_to_openpose18,
    draw_bodypose,
)
from lab.vision.tasks import (
    Box,
    DepthRequest,
    DepthResult,
    Detection,
    DetectRequest,
    DetectResult,
    Keypoint,
    Person,
    PoseRequest,
    PoseResult,
    SemanticSegRequest,
    SemanticSegResult,
)
from PIL import Image

# --- fixtures --------------------------------------------------------------


def _structured_image() -> Image.Image:
    array = np.zeros((64, 64, 3), dtype=np.uint8)
    array[16:48, 16:48] = 255  # a white square gives real edges / structure
    return Image.fromarray(array, "RGB")


def _depth_ramp() -> Image.Image:
    row = np.linspace(0, 255, 64, dtype=np.uint8)
    ramp = np.tile(row, (64, 1))
    return Image.fromarray(ramp, "L")


@dataclass
class FakeDepthLoader:
    spec: ModelSpec
    device: Device = "cpu"
    load_calls: int = 0

    @property
    def loaded(self) -> bool:
        return self.load_calls > 0

    def load(self) -> None:
        self.load_calls += 1

    def to_device(self, device: Device) -> None:
        self.device = device

    def to_cpu(self) -> None:
        self.device = "cpu"

    def infer(self, request: DepthRequest) -> DepthResult:
        return DepthResult(
            depth_map=_depth_ramp(),
            near_is_white=True,
            min_value=0.0,
            max_value=1.0,
            mean_value=0.5,
            model=self.spec.model_id,
        )


@dataclass
class FakePersonDetector:
    spec: ModelSpec
    boxes: tuple[Box, ...] = (Box(4.0, 4.0, 60.0, 60.0),)
    device: Device = "cpu"
    load_calls: int = 0

    @property
    def loaded(self) -> bool:
        return self.load_calls > 0

    def load(self) -> None:
        self.load_calls += 1

    def to_device(self, device: Device) -> None:
        self.device = device

    def to_cpu(self) -> None:
        self.device = "cpu"

    def infer(self, request: DetectRequest) -> DetectResult:
        objects = tuple(Detection(label="person", box=box, score=0.9) for box in self.boxes)
        return DetectResult(objects=objects, model=self.spec.model_id)


@dataclass
class FakePoseLoader:
    spec: ModelSpec
    people: tuple[Person, ...]
    device: Device = "cpu"
    seen: list[PoseRequest] = field(default_factory=list)
    load_calls: int = 0

    @property
    def loaded(self) -> bool:
        return self.load_calls > 0

    def load(self) -> None:
        self.load_calls += 1

    def to_device(self, device: Device) -> None:
        self.device = device

    def to_cpu(self) -> None:
        self.device = "cpu"

    def infer(self, request: PoseRequest) -> PoseResult:
        self.seen.append(request)
        return PoseResult(people=self.people, model=self.spec.model_id)


@dataclass
class FakeSegmentLoader:
    spec: ModelSpec
    device: Device = "cpu"
    load_calls: int = 0

    @property
    def loaded(self) -> bool:
        return self.load_calls > 0

    def load(self) -> None:
        self.load_calls += 1

    def to_device(self, device: Device) -> None:
        self.device = device

    def to_cpu(self) -> None:
        self.device = "cpu"

    def infer(self, request: SemanticSegRequest) -> SemanticSegResult:
        palette = Image.new("RGB", request.image.size, (6, 230, 230))
        return SemanticSegResult(palette_map=palette, labels=("wall",), model=self.spec.model_id)


def _person_with_shoulders() -> Person:
    # Two shoulders at known x so the synthesised Neck sits at their midpoint.
    keypoints = (
        Keypoint(x=32.0, y=8.0, score=0.9, name="nose"),
        Keypoint(x=10.0, y=20.0, score=0.9, name="left_shoulder"),
        Keypoint(x=54.0, y=20.0, score=0.9, name="right_shoulder"),
    )
    return Person(box=Box(4.0, 4.0, 60.0, 60.0), keypoints=keypoints, score=0.9)


def _cpu_preprocessor(**loaders: object) -> ControlPreprocessor:
    return ControlPreprocessor(device="cpu", **loaders)  # type: ignore[arg-type]


# --- dispatch: weightless kinds -------------------------------------------


@pytest.mark.parametrize("kind", ["canny", "lineart", "anime"])
def test_canny_family_dispatches_to_canny(kind: str) -> None:
    control = _cpu_preprocessor().preprocess(_structured_image(), kind)
    values = np.asarray(control)
    assert control.mode == "RGB"
    assert values.max() == 255  # white edges detected
    assert (values > 0).sum() > 0


@pytest.mark.parametrize("kind", ["hed", "pidi", "scribble"])
def test_softedge_family_dispatches_to_softedge(kind: str) -> None:
    image = _structured_image()
    soft = np.asarray(_cpu_preprocessor().preprocess(image, kind))
    hard = np.asarray(_cpu_preprocessor().preprocess(image, "canny"))
    assert (soft > 0).sum() >= (hard > 0).sum()  # blur widens the edge band


def test_tile_dispatches_to_tile_and_is_not_identity() -> None:
    image = _structured_image()
    control = _cpu_preprocessor().preprocess(image, "tile")
    assert control.size == image.size
    assert not np.array_equal(np.asarray(control), np.asarray(image))  # low-pass changed it
    assert abs(np.asarray(control).mean() - np.asarray(image).mean()) < 20.0


def test_repaint_dispatches_and_blackens_the_hole() -> None:
    rgba = Image.new("RGBA", (32, 32), (200, 50, 50, 255))
    rgba.putpixel((5, 5), (200, 50, 50, 0))  # one transparent pixel = the hole
    control = _cpu_preprocessor().preprocess(rgba, "inpaint")
    assert control.mode == "RGB"
    assert control.getpixel((5, 5)) == (0, 0, 0)  # hole zeroed
    assert control.getpixel((20, 20)) == (200, 50, 50)  # kept region intact


# --- dispatch: GPU-backed kinds (faked loaders) ---------------------------


def test_depth_dispatches_to_depth_loader() -> None:
    depth = FakeDepthLoader(spec=DEPTH_SPEC)
    control = _cpu_preprocessor(depth=depth).preprocess(_structured_image(), "depth")
    assert depth.load_calls == 1
    assert depth.device == "cpu"  # returned to CPU after inference
    assert control.mode == "RGB"
    assert control.size == (64, 64)


def test_normal_dispatches_through_depth_and_is_front_blue() -> None:
    depth = FakeDepthLoader(spec=DEPTH_SPEC)
    control = _cpu_preprocessor(depth=depth).preprocess(_structured_image(), "normal")
    assert depth.load_calls == 1
    values = np.asarray(control)
    # A shallow ramp is dominated by the front-facing +z axis => blue channel highest.
    assert values[..., 2].mean() > values[..., 0].mean()
    assert values[..., 2].mean() > values[..., 1].mean()


def test_segment_dispatches_to_upernet() -> None:
    segment = FakeSegmentLoader(spec=UPERNET_SPEC)
    control = _cpu_preprocessor(segment=segment).preprocess(_structured_image(), "seg")
    assert segment.load_calls == 1
    assert control.mode == "RGB"
    assert control.getpixel((0, 0)) == (6, 230, 230)  # ADE20K palette colour


def test_openpose_dispatches_through_detector_then_pose() -> None:
    detector = FakePersonDetector(spec=RTDETR_SPEC)
    pose = FakePoseLoader(spec=VITPOSE_SPEC, people=(_person_with_shoulders(),))
    control = _cpu_preprocessor(person_detector=detector, pose=pose).preprocess(
        _structured_image(), "pose"
    )
    assert detector.load_calls == 1
    assert pose.load_calls == 1
    assert pose.seen[0].person_boxes == detector.boxes  # boxes flowed detector -> pose
    values = np.asarray(control)
    assert (values > 0).sum() > 0  # a skeleton was actually drawn


def test_openpose_with_no_people_is_a_blank_canvas() -> None:
    detector = FakePersonDetector(spec=RTDETR_SPEC, boxes=())
    pose = FakePoseLoader(spec=VITPOSE_SPEC, people=())
    control = _cpu_preprocessor(person_detector=detector, pose=pose).preprocess(
        _structured_image(), "openpose"
    )
    assert pose.load_calls == 0  # never invoked without person boxes
    assert np.asarray(control).max() == 0  # honest empty control, not a wrong image


# --- refusal ---------------------------------------------------------------


def test_unknown_kind_raises_named_error() -> None:
    with pytest.raises(UnsupportedControlType, match="depthmap"):
        _cpu_preprocessor().preprocess(_structured_image(), "depthmap")


def test_every_union_index_key_is_supported() -> None:
    normalized = {_PREPROCESS_KIND.get(key, key) for key in CONTROL_UNION_INDEX}
    assert normalized <= SUPPORTED_CONTROL_KINDS
    assert set(CONTROL_UNION_INDEX) <= SUPPORTED_CONTROL_KINDS


# --- skeleton conventions --------------------------------------------------


def test_neck_is_synthesised_at_the_shoulder_midpoint() -> None:
    pose = coco17_to_openpose18(_coco_from_person(_person_with_shoulders()))
    neck = pose[OPENPOSE18_KEYPOINTS.index("neck")]
    assert neck is not None
    assert neck == pytest.approx((32.0, 20.0))  # midpoint of x=10 and x=54, shared y=20


def test_neck_absent_when_a_shoulder_is_missing() -> None:
    coco = _coco_from_person(_person_with_shoulders())
    left_index = 5  # COCO-17 left_shoulder
    coco[left_index] = (coco[left_index][0], coco[left_index][1], 0.0)
    pose = coco17_to_openpose18(coco, min_score=0.5)
    assert pose[OPENPOSE18_KEYPOINTS.index("neck")] is None


def test_neck_shoulder_limb_uses_its_fixed_colour() -> None:
    # Neck (idx 1) at (60, 40); right_shoulder (idx 2) at (140, 40): a clean horizontal
    # limb whose midpoint sits far from any joint circle.
    pose: list[tuple[float, float] | None] = [None] * len(OPENPOSE18_KEYPOINTS)
    pose[1] = (60.0, 40.0)
    pose[2] = (140.0, 40.0)
    canvas = np.asarray(draw_bodypose((200, 80), [pose]))
    limb_index = LIMB_SEQ.index((1, 2))
    expected = tuple(round(channel * 0.6) for channel in POSE_COLORS[limb_index])
    midpoint = tuple(int(channel) for channel in canvas[40, 100])
    assert midpoint == expected  # limb drawn at 60% intensity in its identity colour


# --- ops directly ----------------------------------------------------------


def test_depth_to_normal_flat_surface_is_camera_facing() -> None:
    flat = Image.new("L", (16, 16), 128)
    normal = np.asarray(depth_to_normal(flat))
    assert int(normal[8, 8, 0]) == 128  # x = 0 -> mid red
    assert int(normal[8, 8, 1]) == 128  # y = 0 -> mid green
    assert int(normal[8, 8, 2]) == 255  # z = 1 -> full blue (front)


def test_mask_ops_binarize_dilate_feather() -> None:
    mask = Image.new("L", (16, 16), 0)
    mask.putpixel((8, 8), 255)
    hard = np.asarray(binarize(mask))
    assert set(np.unique(hard).tolist()) <= {0, 255}
    grown = np.asarray(dilate(mask, radius=2))
    assert (grown > 0).sum() > 1  # a single pixel grew
    softened = np.asarray(feather(mask, blur=5))
    assert 0 < softened.max() < 255  # blur produced intermediate values


def test_repaint_control_opaque_rgb_passes_through() -> None:
    image = _structured_image()
    control = repaint_control(image)
    assert np.array_equal(np.asarray(control), np.asarray(image))


# --- the caller ------------------------------------------------------------


def test_preprocess_control_images_imports_and_runs(tmp_path: object) -> None:
    from pathlib import Path

    assert isinstance(tmp_path, Path)
    source = tmp_path / "control.png"
    _structured_image().save(source)
    request = GenerationRequest(
        prompt="a cat",
        control_signals=[ControlSignal(kind="canny", path=source, weight=0.8)],
    )
    images = preprocess_control_images(request)
    assert len(images) == 1
    assert isinstance(images[0], Image.Image)
    assert np.asarray(images[0]).max() == 255  # real canny edges, run through the caller


def test_module_level_preprocess_matches_the_class() -> None:
    image = _structured_image()
    via_function = np.asarray(preprocess(image, "canny"))
    via_class = np.asarray(_cpu_preprocessor().preprocess(image, "canny"))
    assert np.array_equal(via_function, via_class)


def _coco_from_person(person: Person) -> list[tuple[float, float, float]]:
    from lab.vision.control import _coco_keypoint_array

    return _coco_keypoint_array(person.keypoints)
