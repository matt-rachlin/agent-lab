"""Persistent CPU-model pool with a zero-idle-VRAM inference boundary."""

from __future__ import annotations

import base64
import binascii
import gc
import hashlib
import importlib
import io
import os
import threading
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol, TypeVar, cast

from fastapi import FastAPI, HTTPException
from lab.vision.gpu_worker import GpuWorkerManager, InProcessWorkerManager, WorkerManager
from lab.vision.loaders.base import Loader
from lab.vision.loaders.birefnet import BiRefNetLoader
from lab.vision.loaders.depth_anything import DepthAnythingLoader
from lab.vision.loaders.dfine import COCO_LABELS, DFineLoader, normalize_coco_query
from lab.vision.loaders.esrgan import RealEsrganLoader
from lab.vision.loaders.florence2 import (
    CAPTION_BRIEF,
    CAPTION_DETAILED,
    CAPTION_MORE_DETAILED,
    OCR,
    OCR_WITH_REGION,
    Florence2Loader,
)
from lab.vision.loaders.gdino import GroundingDinoLoader
from lab.vision.loaders.rtdetr import RtDetrLoader
from lab.vision.loaders.sam2 import Sam2Loader
from lab.vision.loaders.swin2sr import Swin2SRLoader
from lab.vision.loaders.upernet import UperNetLoader
from lab.vision.loaders.vitpose import VitPoseLoader
from lab.vision.loaders.wd_tagger import WdTaggerLoader
from lab.vision.ops.canny import canny, softedge_approx
from lab.vision.ops.tile import tile
from lab.vision.tasks import (
    Box,
    BoxPayload,
    CallMetrics,
    CaptionDetail,
    CaptionPayload,
    CaptionResponse,
    ControlPayload,
    ControlResponse,
    DepthPayload,
    DepthRequest,
    DepthResponse,
    DetectionPayload,
    DetectPayload,
    DetectRequest,
    DetectResponse,
    FlorenceRequest,
    KeypointPayload,
    MaskPayload,
    MetricsPayload,
    OcrPayload,
    OcrResponse,
    PersonPayload,
    Point,
    PosePayload,
    PoseRequest,
    PoseResponse,
    RemoveBackgroundPayload,
    RemoveBackgroundRequest,
    RemoveBackgroundResponse,
    SegmentPayload,
    SegmentRequest,
    SegmentResponse,
    SemanticSegPayload,
    SemanticSegRequest,
    SemanticSegResponse,
    TagItemPayload,
    TagPayload,
    TagRequest,
    TagResponse,
    TextRegionPayload,
    UpscaleModel,
    UpscalePayload,
    UpscaleRequest,
    UpscaleResponse,
)
from PIL import Image, UnidentifiedImageError

RequestT = TypeVar("RequestT")
ResultT = TypeVar("ResultT")
LeaseFactory = Callable[[str], AbstractContextManager[str]]


class CudaUnavailable(RuntimeError):
    """The sidecar was asked to infer without a CUDA device."""


class IdleVramViolation(RuntimeError):
    """A loader retained CUDA allocations after its cleanup boundary."""


class CudaRuntime(Protocol):
    def is_available(self) -> bool: ...

    def synchronize(self) -> None: ...

    def reset_peak_memory_stats(self) -> None: ...

    def max_memory_allocated(self) -> int: ...

    def memory_allocated(self) -> int: ...

    def memory_reserved(self) -> int: ...

    def empty_cache(self) -> None: ...


class _CudaModule(Protocol):
    def is_available(self) -> bool: ...

    def synchronize(self) -> None: ...

    def reset_peak_memory_stats(self) -> None: ...

    def max_memory_allocated(self) -> int: ...

    def memory_allocated(self) -> int: ...

    def memory_reserved(self) -> int: ...

    def empty_cache(self) -> None: ...


class _TorchModule(Protocol):
    cuda: _CudaModule
    _C: object


class _TorchCudaRuntime:
    """Adapter over ``torch.cuda`` that adds a best-effort cuBLAS-workspace clear.

    ``torch._C._cuda_clearCublasWorkspaces()`` releases the ~9.5 MiB cuBLAS
    workspace that ``empty_cache`` alone leaves behind; it is guarded with
    ``getattr`` because older torch builds lack it.
    """

    def __init__(self, module: _TorchModule) -> None:
        self._module = module
        self._cuda = module.cuda

    def is_available(self) -> bool:
        return self._cuda.is_available()

    def synchronize(self) -> None:
        self._cuda.synchronize()

    def reset_peak_memory_stats(self) -> None:
        self._cuda.reset_peak_memory_stats()

    def max_memory_allocated(self) -> int:
        return self._cuda.max_memory_allocated()

    def memory_allocated(self) -> int:
        return self._cuda.memory_allocated()

    def memory_reserved(self) -> int:
        return self._cuda.memory_reserved()

    def empty_cache(self) -> None:
        self._cuda.empty_cache()

    def clear_cublas_workspaces(self) -> None:
        clear = getattr(self._module._C, "_cuda_clearCublasWorkspaces", None)
        if clear is not None:
            clear()


def torch_cuda_runtime() -> CudaRuntime:
    """Import torch lazily; importing the base service remains torch-free."""
    module = cast(_TorchModule, importlib.import_module("torch"))
    return _TorchCudaRuntime(module)


def gpu_lease_factory(owner: str) -> AbstractContextManager[str]:
    """Construct the mandatory per-call Valkey-backed GPU lease."""
    from lab.core.gpu_lease import gpu_lease

    return gpu_lease(owner, wait_sec=600.0, ttl_sec=1800)


@dataclass(frozen=True, slots=True)
class InferenceOutput[ResultT]:
    value: ResultT
    metrics: CallMetrics


# After ``to_cpu()+gc+empty_cache()+_cuda_clearCublasWorkspaces()`` the torch
# allocator does not return to a literal zero: a constant ~140 KiB framework floor
# (anchor-grid cache + allocator min block) remains, measured identical for D-FINE
# and Grounding-DINO. These floors are an order of magnitude below any model's
# footprint, so genuine model/tensor retention (megabytes+) still trips the guard.
# See analysis/layers-to-shipped-2026-07-16/lab-vision-gpu-cert-findings.md.
_IDLE_ALLOCATED_FLOOR = 4 * 1024 * 1024  # 4 MiB (measured residual ~143360 B)
_IDLE_RESERVED_FLOOR = 16 * 1024 * 1024  # 16 MiB (measured residual ~4 MiB)


class ModelPool:
    """Serialize GPU calls while preserving loader objects in CPU RAM.

    This class runs inside the GPU child process (see ``gpu_worker``); the parent
    never constructs it. It enforces the per-call rule: load on CPU, lease,
    transfer to CUDA, infer, transfer back, empty the CUDA cache, clear the cuBLAS
    workspace, and refuse a successful return unless the residual allocated/reserved
    bytes are within the named framework floor.

    The guard is "no idle MODEL VRAM inside the worker", not "literal zero bytes":
    a literal-zero guard is unsatisfiable because torch leaves a constant ~140 KiB
    framework floor after cleanup. The whole-process zero-idle-VRAM contract is met
    at a higher level — the child holds the ~310 MiB CUDA context only while alive,
    and the parent's watchdog kills it after an idle timeout so the sidecar process
    tree reports zero GPU VRAM when idle.
    """

    def __init__(
        self,
        *,
        cuda: CudaRuntime | None = None,
        lease_factory: LeaseFactory = gpu_lease_factory,
    ) -> None:
        self._cuda = cuda
        self._lease_factory = lease_factory
        self._call_lock = threading.Lock()

    @property
    def cuda(self) -> CudaRuntime:
        if self._cuda is None:
            self._cuda = torch_cuda_runtime()
        return self._cuda

    def infer(
        self,
        loader: Loader[RequestT, ResultT],
        request: RequestT,
    ) -> InferenceOutput[ResultT]:
        """Run one loader call and prove the post-call CUDA allocator is empty."""
        with self._call_lock:
            loader.load()
            cuda = self.cuda
            if not cuda.is_available():
                raise CudaUnavailable("lab-vision requires a CUDA-capable torch runtime")

            lease_started = time.perf_counter()
            inference_ms = 0.0
            peak_vram = 0
            result: ResultT
            with self._lease_factory(f"vision:{loader.spec.key}"):
                cuda.reset_peak_memory_stats()
                try:
                    loader.to_device("cuda")
                    cuda.synchronize()
                    inference_started = time.perf_counter()
                    result = loader.infer(request)
                    cuda.synchronize()
                    inference_ms = (time.perf_counter() - inference_started) * 1000.0
                    peak_vram = cuda.max_memory_allocated()
                finally:
                    loader.to_cpu()
                    gc.collect()
                    cuda.empty_cache()
                    # Clearing the cuBLAS workspace frees ~9.5 MiB of *allocated*
                    # bytes back into the caching allocator as reserved-but-free;
                    # a second empty_cache() returns those blocks to the driver so
                    # the reserved residual also falls to the framework floor.
                    clear = getattr(cuda, "clear_cublas_workspaces", None)
                    if clear is not None:
                        clear()
                    cuda.empty_cache()
                    cuda.synchronize()

            lease_ms = (time.perf_counter() - lease_started) * 1000.0
            idle_allocated = cuda.memory_allocated()
            idle_reserved = cuda.memory_reserved()
            if idle_allocated > _IDLE_ALLOCATED_FLOOR or idle_reserved > _IDLE_RESERVED_FLOOR:
                raise IdleVramViolation(
                    f"{loader.spec.key} retained CUDA model memory after cleanup: "
                    f"allocated={idle_allocated} (floor {_IDLE_ALLOCATED_FLOOR}), "
                    f"reserved={idle_reserved} (floor {_IDLE_RESERVED_FLOOR})"
                )

            metrics = CallMetrics(
                model=loader.spec.model_id,
                lease_ms=lease_ms,
                inference_ms=inference_ms,
                peak_vram_bytes=peak_vram,
                idle_allocated_bytes=idle_allocated,
                idle_reserved_bytes=idle_reserved,
            )
            return InferenceOutput(value=result, metrics=metrics)


class VisionService:
    """Route coordinator holding the three foundation loaders in CPU RAM."""

    def __init__(
        self,
        *,
        pool: ModelPool | None = None,
        sam2: Sam2Loader | None = None,
        gdino: GroundingDinoLoader | None = None,
        dfine: DFineLoader | None = None,
        florence2: Florence2Loader | None = None,
        depth: DepthAnythingLoader | None = None,
        realesrgan: RealEsrganLoader | None = None,
        swin2sr: Swin2SRLoader | None = None,
        upernet: UperNetLoader | None = None,
        rtdetr: RtDetrLoader | None = None,
        vitpose: VitPoseLoader | None = None,
        wd_tagger: WdTaggerLoader | None = None,
        birefnet: BiRefNetLoader | None = None,
    ) -> None:
        self.pool = pool or ModelPool()
        self.sam2 = sam2 or Sam2Loader()
        self.gdino = gdino or GroundingDinoLoader()
        self.dfine = dfine or DFineLoader()
        # Extended loaders build cheaply (no weights until ``load()``) and stay
        # lazy: the pool calls ``load()`` on first inference. Only the three
        # always-on foundation loaders are eagerly warmed by ``preload()`` so
        # sidecar startup and the core detection cert stay fast and robust.
        self.florence2 = florence2 or Florence2Loader()
        self.depth_loader = depth or DepthAnythingLoader()
        self.realesrgan = realesrgan or RealEsrganLoader()
        self.swin2sr = swin2sr or Swin2SRLoader()
        self.upernet = upernet or UperNetLoader()
        self.rtdetr = rtdetr or RtDetrLoader()
        self.vitpose = vitpose or VitPoseLoader()
        self.wd_tagger = wd_tagger or WdTaggerLoader()
        self.birefnet = birefnet or BiRefNetLoader()

    def preload(self) -> None:
        """Warm the always-on foundation loaders onto CPU without touching CUDA."""
        self.sam2.load()
        self.gdino.load()
        self.dfine.load()

    def detect(self, payload: DetectPayload) -> DetectResponse:
        image = _decode_image(payload.image_base64)
        query = normalize_coco_query(payload.query)
        if payload.mode == "closed" and query not in COCO_LABELS:
            raise ValueError(f"{payload.query!r} is not a COCO-80 label")
        use_closed = payload.mode == "closed" or (payload.mode == "auto" and query in COCO_LABELS)
        loader = self.dfine if use_closed else self.gdino
        output = self.pool.infer(
            loader,
            DetectRequest(image=image, query=payload.query, threshold=payload.threshold),
        )
        return DetectResponse(
            objects=[
                DetectionPayload(
                    label=item.label,
                    bbox=_box_tuple(item.box),
                    score=item.score,
                )
                for item in output.value.objects
            ],
            count=output.value.count,
            model=output.value.model,
            metrics=_metrics_payload(output.metrics),
        )

    def segment(self, payload: SegmentPayload) -> SegmentResponse:
        image = _decode_image(payload.image_base64)
        metrics: list[MetricsPayload] = []
        method = "sam2.1-hiera-tiny"
        boxes = tuple(_box_from_payload(box) for box in payload.boxes)
        points = tuple(Point(point.x, point.y, point.foreground) for point in payload.points)
        if payload.query is not None:
            if boxes or points:
                raise ValueError("text segmentation cannot be combined with point/box prompts")
            detection = self.detect(
                DetectPayload(
                    image_base64=payload.image_base64,
                    query=payload.query,
                    threshold=payload.threshold,
                )
            )
            metrics.append(detection.metrics)
            boxes = tuple(
                Box(
                    item.bbox[0],
                    item.bbox[1],
                    item.bbox[2],
                    item.bbox[3],
                )
                for item in detection.objects
            )
            method = "grounded-sam2.1"
            if not boxes:
                return SegmentResponse(masks=[], method=method, metrics=metrics)
        if not boxes and not points:
            raise ValueError("segment requires query, points, or boxes")

        output = self.pool.infer(
            self.sam2,
            SegmentRequest(image=image, points=points, boxes=boxes),
        )
        metrics.append(_metrics_payload(output.metrics))
        return SegmentResponse(
            masks=[
                MaskPayload(
                    rle=list(mask.rle),
                    size=mask.size,
                    area=mask.area,
                    bbox=_box_tuple(mask.box),
                    score=mask.score,
                )
                for mask in output.value.masks
            ],
            method=method,
            metrics=metrics,
        )

    def caption(self, payload: CaptionPayload) -> CaptionResponse:
        image = _decode_image(payload.image_base64)
        task = _CAPTION_TASKS[payload.detail]
        output = self.pool.infer(self.florence2, FlorenceRequest(image=image, task=task))
        return CaptionResponse(
            text=output.value.text,
            model=output.value.model,
            metrics=_metrics_payload(output.metrics),
        )

    def ocr(self, payload: OcrPayload) -> OcrResponse:
        image = _decode_image(payload.image_base64)
        task = OCR_WITH_REGION if payload.with_regions else OCR
        output = self.pool.infer(self.florence2, FlorenceRequest(image=image, task=task))
        regions: list[TextRegionPayload] | None = None
        if payload.with_regions:
            regions = [
                TextRegionPayload(text=region.text, bbox=_box_tuple(region.box))
                for region in output.value.regions
            ]
            text = " ".join(region.text for region in output.value.regions).strip()
        else:
            text = output.value.text
        return OcrResponse(
            text=text,
            regions=regions,
            model=output.value.model,
            metrics=_metrics_payload(output.metrics),
        )

    def control(self, payload: ControlPayload) -> ControlResponse:
        """Produce a weightless ControlNet preprocessor map (no GPU lease)."""
        image = _decode_image(payload.image_base64)
        if payload.kind == "canny":
            control_map, method = canny(image), "canny"
        elif payload.kind == "tile":
            control_map, method = tile(image), "tile"
        else:
            control_map, method = softedge_approx(image), "softedge-approx-canny"
        encoded, sha256 = _encode_png(control_map)
        return ControlResponse(
            image_base64=encoded,
            sha256=sha256,
            kind=payload.kind,
            method=method,
            width=control_map.width,
            height=control_map.height,
        )

    def tag(self, payload: TagPayload) -> TagResponse:
        image = _decode_image(payload.image_base64)
        output = self.pool.infer(
            self.wd_tagger, TagRequest(image=image, threshold=payload.threshold)
        )
        return TagResponse(
            tags=[
                TagItemPayload(tag=item.name, prob=item.prob, category=item.category)
                for item in output.value.tags
            ],
            model=output.value.model,
            metrics=_metrics_payload(output.metrics),
        )

    def depth(self, payload: DepthPayload) -> DepthResponse:
        image = _decode_image(payload.image_base64)
        output = self.pool.infer(self.depth_loader, DepthRequest(image=image))
        depth_map = output.value.depth_map
        encoded: str | None = None
        sha256: str | None = None
        if payload.output == "map":
            encoded, sha256 = _encode_png(depth_map)
        return DepthResponse(
            image_base64=encoded,
            sha256=sha256,
            near_is_white=output.value.near_is_white,
            min_value=output.value.min_value,
            max_value=output.value.max_value,
            mean_value=output.value.mean_value,
            width=depth_map.width,
            height=depth_map.height,
            model=output.value.model,
            metrics=_metrics_payload(output.metrics),
        )

    def upscale(self, payload: UpscalePayload) -> UpscaleResponse:
        image = _decode_image(payload.image_base64)
        loader = self._upscale_loader(payload.model)
        output = self.pool.infer(
            loader,
            UpscaleRequest(image=image, tile=payload.tile, overlap=payload.overlap),
        )
        enlarged = output.value.image
        encoded, sha256 = _encode_png(enlarged)
        return UpscaleResponse(
            image_base64=encoded,
            sha256=sha256,
            width=enlarged.width,
            height=enlarged.height,
            scale=output.value.scale,
            method=output.value.method,
            model=output.value.model,
            metrics=_metrics_payload(output.metrics),
        )

    def _upscale_loader(self, model: UpscaleModel) -> RealEsrganLoader | Swin2SRLoader:
        if model == "swin2sr":
            return self.swin2sr
        return self.realesrgan

    def remove_background(self, payload: RemoveBackgroundPayload) -> RemoveBackgroundResponse:
        image = _decode_image(payload.image_base64)
        output = self.pool.infer(
            self.birefnet,
            RemoveBackgroundRequest(image=image, resolution=payload.resolution),
        )
        cutout = output.value.image
        encoded, sha256 = _encode_png(cutout)
        return RemoveBackgroundResponse(
            image_base64=encoded,
            sha256=sha256,
            width=cutout.width,
            height=cutout.height,
            alpha_mean=output.value.alpha_mean,
            method=output.value.method,
            model=output.value.model,
            metrics=_metrics_payload(output.metrics),
        )

    def detect_rtdetr(self, payload: DetectPayload) -> DetectResponse:
        image = _decode_image(payload.image_base64)
        query = normalize_coco_query(payload.query)
        if query not in COCO_LABELS:
            raise ValueError(f"{payload.query!r} is not a COCO-80 label")
        output = self.pool.infer(
            self.rtdetr,
            DetectRequest(image=image, query=payload.query, threshold=payload.threshold),
        )
        return DetectResponse(
            objects=[
                DetectionPayload(label=item.label, bbox=_box_tuple(item.box), score=item.score)
                for item in output.value.objects
            ],
            count=output.value.count,
            model=output.value.model,
            metrics=_metrics_payload(output.metrics),
        )

    def pose(self, payload: PosePayload) -> PoseResponse:
        image = _decode_image(payload.image_base64)
        # Stage 1: RT-DETR person boxes (one leased GPU call).
        persons = self.pool.infer(
            self.rtdetr,
            DetectRequest(image=image, query="person", threshold=payload.threshold),
        )
        metrics = [_metrics_payload(persons.metrics)]
        person_boxes = tuple(item.box for item in persons.value.objects)
        if not person_boxes:
            return PoseResponse(people=[], model=self.vitpose.spec.model_id, metrics=metrics)
        # Stage 2: ViTPose keypoints for those boxes (a second leased GPU call).
        pose_out = self.pool.infer(
            self.vitpose, PoseRequest(image=image, person_boxes=person_boxes)
        )
        metrics.append(_metrics_payload(pose_out.metrics))
        return PoseResponse(
            people=[
                PersonPayload(
                    bbox=_box_tuple(person.box),
                    score=person.score,
                    keypoints=[
                        KeypointPayload(x=kp.x, y=kp.y, score=kp.score, name=kp.name)
                        for kp in person.keypoints
                    ],
                )
                for person in pose_out.value.people
            ],
            model=pose_out.value.model,
            metrics=metrics,
        )

    def segment_semantic(self, payload: SemanticSegPayload) -> SemanticSegResponse:
        image = _decode_image(payload.image_base64)
        output = self.pool.infer(self.upernet, SemanticSegRequest(image=image))
        encoded, sha256 = _encode_png(output.value.palette_map)
        return SemanticSegResponse(
            image_base64=encoded,
            sha256=sha256,
            labels=list(output.value.labels),
            palette="ade20k-150",
            model=output.value.model,
            metrics=_metrics_payload(output.metrics),
        )


_CAPTION_TASKS: dict[CaptionDetail, str] = {
    "brief": CAPTION_BRIEF,
    "detailed": CAPTION_DETAILED,
    "more_detailed": CAPTION_MORE_DETAILED,
}


def _resolve_manager(manager: WorkerManager | VisionService | None) -> WorkerManager:
    """Accept a manager, a bare ``VisionService`` (wrapped in-process), or None.

    ``None`` builds the production ``GpuWorkerManager`` (parent stays torch-free).
    A ``VisionService`` is wrapped in an in-process manager for tests / CPU-only use.
    """
    if manager is None:
        return GpuWorkerManager()
    if isinstance(manager, VisionService):
        return InProcessWorkerManager(manager)
    return manager


def create_app(manager: WorkerManager | VisionService | None = None) -> FastAPI:
    """Build the perception API; every GPU route dispatches via ``manager.submit``.

    The parent process holds no models and never initializes CUDA — each route
    forwards its pydantic payload to the GPU child through the manager and returns
    the pydantic response unchanged, keeping the HTTP contract byte-identical.
    """
    worker = _resolve_manager(manager)
    app = FastAPI(title="lab-vision", version="0.0.1")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "pid": str(os.getpid())}

    @app.post("/detect", response_model=DetectResponse)
    def detect(payload: DetectPayload) -> DetectResponse:
        return cast(DetectResponse, _dispatch(worker, "detect", payload))

    @app.post("/segment", response_model=SegmentResponse)
    def segment(payload: SegmentPayload) -> SegmentResponse:
        return cast(SegmentResponse, _dispatch(worker, "segment", payload))

    @app.post("/caption", response_model=CaptionResponse)
    def caption(payload: CaptionPayload) -> CaptionResponse:
        return cast(CaptionResponse, _dispatch(worker, "caption", payload))

    @app.post("/ocr", response_model=OcrResponse)
    def ocr(payload: OcrPayload) -> OcrResponse:
        return cast(OcrResponse, _dispatch(worker, "ocr", payload))

    @app.post("/tag", response_model=TagResponse)
    def tag(payload: TagPayload) -> TagResponse:
        return cast(TagResponse, _dispatch(worker, "tag", payload))

    @app.post("/control", response_model=ControlResponse)
    def control(payload: ControlPayload) -> ControlResponse:
        return cast(ControlResponse, _dispatch(worker, "control", payload))

    @app.post("/depth", response_model=DepthResponse)
    def depth(payload: DepthPayload) -> DepthResponse:
        return cast(DepthResponse, _dispatch(worker, "depth", payload))

    @app.post("/upscale", response_model=UpscaleResponse)
    def upscale(payload: UpscalePayload) -> UpscaleResponse:
        return cast(UpscaleResponse, _dispatch(worker, "upscale", payload))

    @app.post("/remove_background", response_model=RemoveBackgroundResponse)
    def remove_background(payload: RemoveBackgroundPayload) -> RemoveBackgroundResponse:
        return cast(RemoveBackgroundResponse, _dispatch(worker, "remove_background", payload))

    @app.post("/segment_semantic", response_model=SemanticSegResponse)
    def segment_semantic(payload: SemanticSegPayload) -> SemanticSegResponse:
        return cast(SemanticSegResponse, _dispatch(worker, "segment_semantic", payload))

    @app.post("/detect_rtdetr", response_model=DetectResponse)
    def detect_rtdetr(payload: DetectPayload) -> DetectResponse:
        return cast(DetectResponse, _dispatch(worker, "detect_rtdetr", payload))

    @app.post("/pose", response_model=PoseResponse)
    def pose(payload: PosePayload) -> PoseResponse:
        return cast(PoseResponse, _dispatch(worker, "pose", payload))

    return app


def _dispatch(worker: WorkerManager, method: str, payload: object) -> object:
    """Route one call through the worker, mapping client errors to HTTP 422."""
    try:
        return worker.submit(method, payload)
    except (ValueError, UnidentifiedImageError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _decode_image(encoded: str) -> Image.Image:
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("image_base64 is not valid base64") from exc
    try:
        with Image.open(io.BytesIO(raw)) as image:
            return image.convert("RGB")
    except OSError as exc:
        raise UnidentifiedImageError("decoded payload is not a supported image") from exc


def _encode_png(image: Image.Image) -> tuple[str, str]:
    """Encode a CPU PIL image as (base64 PNG, sha256 of the PNG bytes)."""
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    raw = buffer.getvalue()
    return base64.b64encode(raw).decode("ascii"), hashlib.sha256(raw).hexdigest()


def _box_from_payload(payload: BoxPayload) -> Box:
    return Box(payload.x_min, payload.y_min, payload.x_max, payload.y_max)


def _box_tuple(box: Box) -> tuple[float, float, float, float]:
    return box.x_min, box.y_min, box.x_max, box.y_max


def _metrics_payload(metrics: CallMetrics) -> MetricsPayload:
    return MetricsPayload(
        model=metrics.model,
        lease_ms=metrics.lease_ms,
        inference_ms=metrics.inference_ms,
        peak_vram_bytes=metrics.peak_vram_bytes,
        idle_allocated_bytes=metrics.idle_allocated_bytes,
        idle_reserved_bytes=metrics.idle_reserved_bytes,
    )
