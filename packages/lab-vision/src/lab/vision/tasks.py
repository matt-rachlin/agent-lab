"""Typed task and wire contracts for the perception sidecar."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

DetectMode = Literal["auto", "open", "closed"]


@dataclass(frozen=True, slots=True)
class Point:
    x: float
    y: float
    foreground: bool = True


@dataclass(frozen=True, slots=True)
class Box:
    x_min: float
    y_min: float
    x_max: float
    y_max: float

    def __post_init__(self) -> None:
        if self.x_min >= self.x_max or self.y_min >= self.y_max:
            raise ValueError("box minimums must be strictly below maximums")


@dataclass(frozen=True, slots=True)
class Detection:
    label: str
    box: Box
    score: float


@dataclass(frozen=True, slots=True)
class Mask:
    """COCO-style uncompressed, column-major RLE plus audited geometry."""

    rle: tuple[int, ...]
    size: tuple[int, int]
    area: int
    box: Box
    score: float


@dataclass(frozen=True, slots=True)
class DetectRequest:
    image: Image.Image
    query: str
    threshold: float = 0.3


@dataclass(frozen=True, slots=True)
class SegmentRequest:
    image: Image.Image
    points: tuple[Point, ...] = ()
    boxes: tuple[Box, ...] = ()


@dataclass(frozen=True, slots=True)
class DetectResult:
    objects: tuple[Detection, ...]
    model: str

    @property
    def count(self) -> int:
        return len(self.objects)


@dataclass(frozen=True, slots=True)
class SegmentResult:
    masks: tuple[Mask, ...]
    model: str


@dataclass(frozen=True, slots=True)
class TextRegion:
    text: str
    box: Box


@dataclass(frozen=True, slots=True)
class FlorenceRequest:
    image: Image.Image
    task: str
    max_new_tokens: int = 1024


@dataclass(frozen=True, slots=True)
class FlorenceResult:
    text: str
    regions: tuple[TextRegion, ...]
    task: str
    model: str


@dataclass(frozen=True, slots=True)
class DepthRequest:
    image: Image.Image


@dataclass(frozen=True, slots=True)
class DepthResult:
    depth_map: Image.Image
    near_is_white: bool
    min_value: float
    max_value: float
    mean_value: float
    model: str


@dataclass(frozen=True, slots=True)
class UpscaleRequest:
    image: Image.Image
    tile: int = 512
    overlap: int = 32


@dataclass(frozen=True, slots=True)
class UpscaleResult:
    image: Image.Image
    scale: int
    method: str
    model: str


@dataclass(frozen=True, slots=True)
class RemoveBackgroundRequest:
    image: Image.Image
    # Max working side (px); the image is scaled so its longest side <= this, then
    # each side is floored to a multiple of 32 before the BiRefNet forward.
    resolution: int = 1024


@dataclass(frozen=True, slots=True)
class RemoveBackgroundResult:
    image: Image.Image  # RGBA cutout: original RGB + the BiRefNet alpha matte
    alpha_mean: float  # mean of the alpha matte in [0, 1] — a cheap quality signal
    method: str
    model: str


@dataclass(frozen=True, slots=True)
class SemanticSegRequest:
    image: Image.Image


@dataclass(frozen=True, slots=True)
class SemanticSegResult:
    palette_map: Image.Image
    labels: tuple[str, ...]
    model: str


@dataclass(frozen=True, slots=True)
class Keypoint:
    x: float
    y: float
    score: float
    name: str


@dataclass(frozen=True, slots=True)
class Person:
    box: Box
    keypoints: tuple[Keypoint, ...]
    score: float


@dataclass(frozen=True, slots=True)
class PoseRequest:
    image: Image.Image
    person_boxes: tuple[Box, ...]


@dataclass(frozen=True, slots=True)
class PoseResult:
    people: tuple[Person, ...]
    model: str


@dataclass(frozen=True, slots=True)
class Tag:
    name: str
    prob: float
    category: str


@dataclass(frozen=True, slots=True)
class TagRequest:
    image: Image.Image
    threshold: float = 0.35


@dataclass(frozen=True, slots=True)
class TagResult:
    tags: tuple[Tag, ...]
    model: str


@dataclass(frozen=True, slots=True)
class CallMetrics:
    model: str
    lease_ms: float
    inference_ms: float
    peak_vram_bytes: int
    idle_allocated_bytes: int
    idle_reserved_bytes: int


class _WireModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PointPayload(_WireModel):
    x: float
    y: float
    foreground: bool = True


class BoxPayload(_WireModel):
    x_min: float
    y_min: float
    x_max: float
    y_max: float


class DetectPayload(_WireModel):
    image_base64: str = Field(min_length=1)
    query: str = Field(min_length=1)
    threshold: float = Field(default=0.3, ge=0.0, le=1.0)
    mode: DetectMode = "auto"


class SegmentPayload(_WireModel):
    image_base64: str = Field(min_length=1)
    query: str | None = None
    threshold: float = Field(default=0.3, ge=0.0, le=1.0)
    points: list[PointPayload] = Field(default_factory=list)
    boxes: list[BoxPayload] = Field(default_factory=list)


class DetectionPayload(_WireModel):
    label: str
    bbox: tuple[float, float, float, float]
    score: float


class MaskPayload(_WireModel):
    rle: list[int]
    size: tuple[int, int]
    area: int
    bbox: tuple[float, float, float, float]
    score: float


class MetricsPayload(_WireModel):
    model: str
    lease_ms: float
    inference_ms: float
    peak_vram_bytes: int
    idle_allocated_bytes: int
    idle_reserved_bytes: int


class DetectResponse(_WireModel):
    objects: list[DetectionPayload]
    count: int
    model: str
    metrics: MetricsPayload


class SegmentResponse(_WireModel):
    masks: list[MaskPayload]
    method: str
    metrics: list[MetricsPayload]


# --- Understanding: caption / OCR / tag ------------------------------------

CaptionDetail = Literal["brief", "detailed", "more_detailed"]


class CaptionPayload(_WireModel):
    image_base64: str = Field(min_length=1)
    detail: CaptionDetail = "brief"


class CaptionResponse(_WireModel):
    text: str
    model: str
    metrics: MetricsPayload


class OcrPayload(_WireModel):
    image_base64: str = Field(min_length=1)
    with_regions: bool = False


class TextRegionPayload(_WireModel):
    text: str
    bbox: tuple[float, float, float, float]


class OcrResponse(_WireModel):
    text: str
    regions: list[TextRegionPayload] | None
    model: str
    metrics: MetricsPayload


class TagPayload(_WireModel):
    image_base64: str = Field(min_length=1)
    threshold: float = Field(default=0.35, ge=0.0, le=1.0)


class TagItemPayload(_WireModel):
    tag: str
    prob: float
    category: str


class TagResponse(_WireModel):
    tags: list[TagItemPayload]
    model: str
    metrics: MetricsPayload


# --- Geometry: depth -------------------------------------------------------

DepthOutput = Literal["map", "stats"]


class DepthPayload(_WireModel):
    image_base64: str = Field(min_length=1)
    output: DepthOutput = "map"


class DepthResponse(_WireModel):
    image_base64: str | None
    sha256: str | None
    near_is_white: bool
    min_value: float
    max_value: float
    mean_value: float
    width: int
    height: int
    model: str
    metrics: MetricsPayload


# --- Enhancement: upscale --------------------------------------------------

UpscaleModel = Literal["realesrgan", "swin2sr"]


class UpscalePayload(_WireModel):
    image_base64: str = Field(min_length=1)
    scale: int = Field(default=4, ge=4, le=4)
    model: UpscaleModel = "realesrgan"
    tile: int = Field(default=512, ge=64, le=2048)
    overlap: int = Field(default=32, ge=0, le=256)


class UpscaleResponse(_WireModel):
    image_base64: str
    sha256: str
    width: int
    height: int
    scale: int
    method: str
    model: str
    metrics: MetricsPayload


# --- Matting: background removal / cutout ----------------------------------


class RemoveBackgroundPayload(_WireModel):
    image_base64: str = Field(min_length=1)
    # BiRefNet_dynamic accepts 256..2304 (multiples of 32); 1024 is the VRAM-safe
    # default for the 12 GB card. Larger values sharpen the matte but cost VRAM.
    resolution: int = Field(default=1024, ge=256, le=2304)


class RemoveBackgroundResponse(_WireModel):
    image_base64: str  # RGBA PNG (foreground RGB + alpha)
    sha256: str
    width: int
    height: int
    alpha_mean: float
    method: str
    model: str
    metrics: MetricsPayload


# --- Geometry: semantic segmentation --------------------------------------


class SemanticSegPayload(_WireModel):
    image_base64: str = Field(min_length=1)


class SemanticSegResponse(_WireModel):
    image_base64: str
    sha256: str
    labels: list[str]
    palette: str
    model: str
    metrics: MetricsPayload


# --- ControlNet preprocessors (pure ops, no weights) ----------------------

ControlKind = Literal["canny", "tile", "softedge"]


class ControlPayload(_WireModel):
    image_base64: str = Field(min_length=1)
    kind: ControlKind


class ControlResponse(_WireModel):
    image_base64: str
    sha256: str
    kind: ControlKind
    method: str
    width: int
    height: int


# --- Geometry: pose --------------------------------------------------------


class PosePayload(_WireModel):
    image_base64: str = Field(min_length=1)
    threshold: float = Field(default=0.3, ge=0.0, le=1.0)


class KeypointPayload(_WireModel):
    x: float
    y: float
    score: float
    name: str


class PersonPayload(_WireModel):
    bbox: tuple[float, float, float, float]
    score: float
    keypoints: list[KeypointPayload]


class PoseResponse(_WireModel):
    people: list[PersonPayload]
    model: str
    metrics: list[MetricsPayload]
