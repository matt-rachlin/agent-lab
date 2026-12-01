"""Upscale recipe — vision-sidecar super-resolution, PIL-Lanczos fallback (plan §1.1).

The quality path runs Real-ESRGAN / Swin2SR inside the lab-vision perception sidecar
(loader-side seam-aware tiling, zero idle VRAM) over its unix socket. When the sidecar
is unreachable the recipe degrades to a **clearly-flagged** PIL-Lanczos resize
(``method="pil-lanczos"``) rather than failing — the caller always gets an upscaled
artifact and can see which path ran.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from lab.diffusion.artifacts import ArtifactStore

if TYPE_CHECKING:
    from lab.vision.client import VisionClient

__all__ = ["UpscaleResult", "upscale_image"]

_log = logging.getLogger("lab.diffusion.pipelines.upscale")

# A large SR image can exceed the 120 s client default while staying under the
# gpu_worker 300 s call timeout.
_SR_TIMEOUT_SEC = 300.0


@dataclass(frozen=True, slots=True)
class UpscaleResult:
    """Outcome of an upscale run.

    Attributes:
        sha256: the stored artifact SHA (None if the safety gate refused it).
        method: the sidecar SR method (e.g. ``"realesrgan-x4plus"``) or
            ``"pil-lanczos"`` when the sidecar was unreachable.
        scale: the applied scale factor.
        width / height: output dimensions.
    """

    sha256: str | None
    method: str
    scale: int
    width: int
    height: int


def upscale_image(
    src: str | Path,
    *,
    scale: int = 4,
    store: ArtifactStore | None = None,
    generator_model: str = "realesrgan-x4",
    run_ref: str | None = None,
    cert_dir: str | None = None,
    parent_sha: str | None = None,
    vision_client: VisionClient | None = None,
) -> UpscaleResult:
    """Upscale ``src`` by ``scale`` and persist the result.

    Runs the vision sidecar's super-resolution when reachable, else a flagged
    PIL-Lanczos fallback. Persists through the shared safety/store/provenance path;
    when ``parent_sha`` is given an ``upscale`` lineage edge is recorded. Pass
    ``vision_client`` to inject a client (tests); otherwise one is created per call.
    """
    from lab.diffusion.pipelines._common import persist_image
    from PIL import Image

    art_store = store or ArtifactStore()
    src_path = Path(src)

    image, method = _upscale_via_sidecar(src_path, scale, vision_client)
    if image is None:
        _log.info("vision sidecar unreachable; PIL-Lanczos fallback (flagged)")
        source = Image.open(src_path).convert("RGB")
        image = source.resize(
            (source.width * scale, source.height * scale), Image.Resampling.LANCZOS
        )
        method = "pil-lanczos"

    sha = persist_image(
        image,
        store=art_store,
        generator_model=f"{generator_model}:{method}",
        prompt=f"upscale x{scale} ({method})",
        run_ref=run_ref,
        cert_dir=cert_dir,
        edge_kind="upscale",
        parent_sha=parent_sha,
    )
    return UpscaleResult(
        sha256=sha, method=method, scale=scale, width=image.width, height=image.height
    )


def _upscale_via_sidecar(src: Path, scale: int, client: VisionClient | None) -> tuple[Any, str]:
    """Call the sidecar; return ``(image, method)`` or ``(None, "")`` if unreachable."""
    import base64
    import contextlib
    from io import BytesIO

    from PIL import Image

    try:
        from lab.vision.client import VisionClient
    except ImportError:
        return None, ""

    vc = client or VisionClient()
    try:
        response = vc.upscale(src, scale=scale, timeout=_SR_TIMEOUT_SEC)
    except Exception as exc:
        _log.info("vision upscale failed (%s); PIL-Lanczos fallback", type(exc).__name__)
        return None, ""
    finally:
        if client is None:
            with contextlib.suppress(Exception):
                vc.close()

    image = Image.open(BytesIO(base64.b64decode(response.image_base64))).convert("RGB")
    return image, response.method
