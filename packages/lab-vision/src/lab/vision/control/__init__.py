"""``kind`` -> control image: the only thing ``controlled_t2i`` imports (plan §Phase-1).

``preprocess(image, kind) -> PIL.Image`` resolves every ControlNet-Union condition to
its control map, composing the pure ops (canny/softedge/tile/skeleton/normal/mask) and
the GPU-backed loaders (depth/pose/segment). An unknown condition raises the named
:class:`UnsupportedControlType` — the slot never receives a silent wrong image.

The weightless kinds (canny/lineart/anime, hed/pidi/scribble, tile, repaint/inpaint)
run with no model. The GPU-backed kinds (depth, normal, openpose/pose, segment/seg)
run the real pinned loaders; a loader whose weights are absent self-degrades by raising
``ModelLoadError`` (it never falls back to a pickle or a wrong image). Loaders are
injectable, mirroring :class:`lab.vision.service.VisionService`, so the dispatch is
tested with fakes without a GPU.
"""

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING, TypeVar

from lab.vision.loaders.base import Device, Loader
from lab.vision.loaders.depth_anything import DepthAnythingLoader
from lab.vision.loaders.rtdetr import RtDetrLoader
from lab.vision.loaders.upernet import UperNetLoader
from lab.vision.loaders.vitpose import VitPoseLoader
from lab.vision.ops.canny import canny, softedge_approx
from lab.vision.ops.mask_ops import repaint_control
from lab.vision.ops.normal import depth_to_normal
from lab.vision.ops.skeleton import COCO17_ORDER, CocoKeypoint, coco17_to_openpose18, draw_bodypose
from lab.vision.ops.tile import tile
from lab.vision.tasks import (
    DepthRequest,
    DepthResult,
    DetectRequest,
    DetectResult,
    Keypoint,
    PoseRequest,
    PoseResult,
    SemanticSegRequest,
    SemanticSegResult,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from PIL.Image import Image as PILImage

__all__ = [
    "SUPPORTED_CONTROL_KINDS",
    "ControlPreprocessor",
    "UnsupportedControlType",
    "preprocess",
]

_ReqT = TypeVar("_ReqT")
_ResT = TypeVar("_ResT")


class UnsupportedControlType(ValueError):
    """A control ``kind`` has no preprocessor — refuse rather than emit a wrong image."""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        super().__init__(f"unsupported control type: {kind!r}")


# Every ``CONTROL_UNION_INDEX`` key (and the caller's already-normalised forms) maps to
# a canonical preprocessor. A ``kind`` absent here raises ``UnsupportedControlType``.
_CANONICAL_KIND: dict[str, str] = {
    "canny": "canny",
    "lineart": "canny",
    "anime": "canny",
    "hed": "softedge",
    "pidi": "softedge",
    "scribble": "softedge",
    "tile": "tile",
    "repaint": "repaint",
    "inpaint": "repaint",
    "depth": "depth",
    "normal": "normal",
    "openpose": "openpose",
    "pose": "openpose",
    "segment": "segment",
    "seg": "segment",
}

#: The set of control kinds ``preprocess`` resolves (every ``CONTROL_UNION_INDEX`` key).
SUPPORTED_CONTROL_KINDS: frozenset[str] = frozenset(_CANONICAL_KIND)


def _best_device() -> Device:
    """Pick CUDA when a torch runtime offers it, else CPU (weightless kinds ignore this)."""
    try:
        import torch
    except ImportError:
        return "cpu"
    if torch.cuda.is_available():
        return "cuda"
    return "cpu"


class ControlPreprocessor:
    """Resolve a control ``kind`` to its control image, composing ops + real loaders.

    The GPU-backed loaders are injectable (defaulting to the pinned production loaders),
    exactly like :class:`VisionService`, so dispatch can be exercised with fakes on CPU.
    Pass ``device="cpu"`` to skip CUDA probing entirely (tests / CPU-only preprocessing).
    """

    def __init__(
        self,
        *,
        depth: Loader[DepthRequest, DepthResult] | None = None,
        person_detector: Loader[DetectRequest, DetectResult] | None = None,
        pose: Loader[PoseRequest, PoseResult] | None = None,
        segment: Loader[SemanticSegRequest, SemanticSegResult] | None = None,
        device: Device | None = None,
    ) -> None:
        self._depth = depth or DepthAnythingLoader()
        self._person_detector = person_detector or RtDetrLoader()
        self._pose = pose or VitPoseLoader()
        self._segment = segment or UperNetLoader()
        self._device: Device | None = device

    def preprocess(self, image: PILImage, kind: str) -> PILImage:
        """Return the control image for ``kind`` or raise ``UnsupportedControlType``."""
        canonical = _CANONICAL_KIND.get(kind.strip().lower())
        if canonical == "canny":
            return canny(image)
        if canonical == "softedge":
            return softedge_approx(image)
        if canonical == "tile":
            return tile(image)
        if canonical == "repaint":
            return repaint_control(image)
        if canonical == "depth":
            return self._depth_map(image)
        if canonical == "normal":
            return self._normal_map(image)
        if canonical == "openpose":
            return self._pose_map(image)
        if canonical == "segment":
            return self._segment_map(image)
        raise UnsupportedControlType(kind)

    def _run_loader(self, loader: Loader[_ReqT, _ResT], request: _ReqT) -> _ResT:
        """Load on CPU, move to the chosen device, infer, and return to CPU.

        A loader whose pinned safetensors are absent raises ``ModelLoadError`` from
        ``load()`` (its self-degradation) — this method never substitutes a fallback.
        """
        device = self._device if self._device is not None else _best_device()
        loader.load()
        loader.to_device(device)
        try:
            return loader.infer(request)
        finally:
            loader.to_cpu()

    def _depth_map(self, image: PILImage) -> PILImage:
        result = self._run_loader(self._depth, DepthRequest(image=image))
        return result.depth_map.convert("RGB")

    def _normal_map(self, image: PILImage) -> PILImage:
        result = self._run_loader(self._depth, DepthRequest(image=image))
        return depth_to_normal(result.depth_map)

    def _segment_map(self, image: PILImage) -> PILImage:
        result = self._run_loader(self._segment, SemanticSegRequest(image=image))
        return result.palette_map.convert("RGB")

    def _pose_map(self, image: PILImage) -> PILImage:
        # Stage 1: person boxes (RT-DETR). Stage 2: COCO-17 keypoints (ViTPose).
        detections = self._run_loader(
            self._person_detector, DetectRequest(image=image, query="person")
        )
        person_boxes = tuple(detection.box for detection in detections.objects)
        poses: list[list[tuple[float, float] | None]] = []
        if person_boxes:
            pose_result = self._run_loader(
                self._pose, PoseRequest(image=image, person_boxes=person_boxes)
            )
            for person in pose_result.people:
                poses.append(coco17_to_openpose18(_coco_keypoint_array(person.keypoints)))
        return draw_bodypose(image.size, poses)


def _coco_keypoint_array(keypoints: Sequence[Keypoint]) -> list[CocoKeypoint]:
    """Order a person's keypoints into the fixed COCO-17 layout by joint name."""
    by_name = {keypoint.name: keypoint for keypoint in keypoints}
    ordered: list[CocoKeypoint] = []
    for name in COCO17_ORDER:
        keypoint = by_name.get(name)
        if keypoint is None:
            ordered.append((0.0, 0.0, 0.0))
        else:
            ordered.append((keypoint.x, keypoint.y, keypoint.score))
    return ordered


@cache
def _default_preprocessor() -> ControlPreprocessor:
    """The process-wide default preprocessor (production loaders, lazy CUDA probe)."""
    return ControlPreprocessor()


def preprocess(image: PILImage, kind: str) -> PILImage:
    """Module-level entry point: resolve ``kind`` via a lazily-built default preprocessor.

    This is the symbol ``lab.diffusion.pipelines.controlled_t2i`` imports. It uses the
    production loaders and probes CUDA on first GPU-backed call.
    """
    return _default_preprocessor().preprocess(image, kind)
