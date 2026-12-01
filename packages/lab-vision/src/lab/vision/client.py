"""Torch-free client for the host perception sidecar."""

from __future__ import annotations

import base64
import os
from pathlib import Path
from types import TracebackType

import httpx
from lab.vision.tasks import (
    BoxPayload,
    CaptionDetail,
    CaptionPayload,
    CaptionResponse,
    ControlKind,
    ControlPayload,
    ControlResponse,
    DepthOutput,
    DepthPayload,
    DepthResponse,
    DetectMode,
    DetectPayload,
    DetectResponse,
    OcrPayload,
    OcrResponse,
    PointPayload,
    PosePayload,
    PoseResponse,
    RemoveBackgroundPayload,
    RemoveBackgroundResponse,
    SegmentPayload,
    SegmentResponse,
    SemanticSegPayload,
    SemanticSegResponse,
    TagPayload,
    TagResponse,
    UpscaleModel,
    UpscalePayload,
    UpscaleResponse,
)


def default_socket_path() -> Path:
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    return Path(runtime_dir) / "lab-vision.sock"


class VisionClient:
    """Synchronous UDS client used by host routes and container proxies."""

    def __init__(self, socket_path: Path | None = None, *, timeout_sec: float = 120.0) -> None:
        socket = socket_path or default_socket_path()
        transport = httpx.HTTPTransport(uds=str(socket))
        self._client = httpx.Client(
            transport=transport,
            base_url="http://lab-vision",
            timeout=timeout_sec,
        )

    def __enter__(self) -> VisionClient:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def detect(
        self,
        image: Path,
        query: str,
        *,
        threshold: float = 0.3,
        mode: DetectMode = "auto",
    ) -> DetectResponse:
        payload = DetectPayload(
            image_base64=_encode_image(image),
            query=query,
            threshold=threshold,
            mode=mode,
        )
        response = self._client.post("/detect", json=payload.model_dump())
        response.raise_for_status()
        return DetectResponse.model_validate(response.json())

    def detect_rtdetr(self, image: Path, query: str, *, threshold: float = 0.3) -> DetectResponse:
        payload = DetectPayload(
            image_base64=_encode_image(image), query=query, threshold=threshold, mode="closed"
        )
        response = self._client.post("/detect_rtdetr", json=payload.model_dump())
        response.raise_for_status()
        return DetectResponse.model_validate(response.json())

    def segment(
        self,
        image: Path,
        *,
        query: str | None = None,
        points: tuple[PointPayload, ...] = (),
        boxes: tuple[BoxPayload, ...] = (),
        threshold: float = 0.3,
    ) -> SegmentResponse:
        payload = SegmentPayload(
            image_base64=_encode_image(image),
            query=query,
            points=list(points),
            boxes=list(boxes),
            threshold=threshold,
        )
        response = self._client.post("/segment", json=payload.model_dump())
        response.raise_for_status()
        return SegmentResponse.model_validate(response.json())

    def caption(self, image: Path, *, detail: CaptionDetail = "brief") -> CaptionResponse:
        payload = CaptionPayload(image_base64=_encode_image(image), detail=detail)
        response = self._client.post("/caption", json=payload.model_dump())
        response.raise_for_status()
        return CaptionResponse.model_validate(response.json())

    def ocr(self, image: Path, *, with_regions: bool = False) -> OcrResponse:
        payload = OcrPayload(image_base64=_encode_image(image), with_regions=with_regions)
        response = self._client.post("/ocr", json=payload.model_dump())
        response.raise_for_status()
        return OcrResponse.model_validate(response.json())

    def tag(self, image: Path, *, threshold: float = 0.35) -> TagResponse:
        payload = TagPayload(image_base64=_encode_image(image), threshold=threshold)
        response = self._client.post("/tag", json=payload.model_dump())
        response.raise_for_status()
        return TagResponse.model_validate(response.json())

    def control(self, image: Path, *, kind: ControlKind) -> ControlResponse:
        payload = ControlPayload(image_base64=_encode_image(image), kind=kind)
        response = self._client.post("/control", json=payload.model_dump())
        response.raise_for_status()
        return ControlResponse.model_validate(response.json())

    def depth(self, image: Path, *, output: DepthOutput = "map") -> DepthResponse:
        payload = DepthPayload(image_base64=_encode_image(image), output=output)
        response = self._client.post("/depth", json=payload.model_dump())
        response.raise_for_status()
        return DepthResponse.model_validate(response.json())

    def upscale(
        self,
        image: Path,
        *,
        model: UpscaleModel = "realesrgan",
        scale: int = 4,
        tile: int = 512,
        overlap: int = 32,
        timeout: float | None = None,
    ) -> UpscaleResponse:
        payload = UpscalePayload(
            image_base64=_encode_image(image),
            model=model,
            scale=scale,
            tile=tile,
            overlap=overlap,
        )
        # A large SR image can exceed the 120 s client default while staying under
        # the gpu_worker 300 s call timeout; `timeout` lets the caller raise it.
        response = self._client.post(
            "/upscale", json=payload.model_dump(), timeout=self._resolve_timeout(timeout)
        )
        response.raise_for_status()
        return UpscaleResponse.model_validate(response.json())

    def remove_background(
        self,
        image: Path,
        *,
        resolution: int = 1024,
        timeout: float | None = None,
    ) -> RemoveBackgroundResponse:
        payload = RemoveBackgroundPayload(image_base64=_encode_image(image), resolution=resolution)
        response = self._client.post(
            "/remove_background",
            json=payload.model_dump(),
            timeout=self._resolve_timeout(timeout),
        )
        response.raise_for_status()
        return RemoveBackgroundResponse.model_validate(response.json())

    def _resolve_timeout(self, timeout: float | None) -> httpx.Timeout:
        """Per-request override as an httpx.Timeout, or the client's own default."""
        return self._client.timeout if timeout is None else httpx.Timeout(timeout)

    def segment_semantic(self, image: Path) -> SemanticSegResponse:
        payload = SemanticSegPayload(image_base64=_encode_image(image))
        response = self._client.post("/segment_semantic", json=payload.model_dump())
        response.raise_for_status()
        return SemanticSegResponse.model_validate(response.json())

    def pose(self, image: Path, *, threshold: float = 0.3) -> PoseResponse:
        payload = PosePayload(image_base64=_encode_image(image), threshold=threshold)
        response = self._client.post("/pose", json=payload.model_dump())
        response.raise_for_status()
        return PoseResponse.model_validate(response.json())


def _encode_image(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")
