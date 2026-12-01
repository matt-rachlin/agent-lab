"""Background-removal / matting recipe — BiRefNet via the vision sidecar (plan §1.1).

Produces a transparent-background PNG (RGBA cutout) using the BiRefNet_dynamic matting
model in the lab-vision perception sidecar. When the sidecar is unreachable the recipe
degrades to a **clearly-flagged** opaque passthrough (``method="unavailable"``,
``alpha_mean=1.0``) rather than raising — the caller always gets an artifact and the
method field records that no real matting ran.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from lab.diffusion.artifacts import ArtifactStore

if TYPE_CHECKING:
    from lab.vision.client import VisionClient

__all__ = ["CutoutResult", "cutout_image"]

_log = logging.getLogger("lab.diffusion.pipelines.cutout")

# Matting on a large input can exceed the 120 s client default; stay under the
# gpu_worker 300 s call timeout.
_MATTE_TIMEOUT_SEC = 300.0


@dataclass(frozen=True, slots=True)
class CutoutResult:
    """Outcome of a cutout run.

    Attributes:
        sha256: stored RGBA-PNG artifact SHA, or None when the safety gate refused it.
        method: the sidecar matting method (e.g. ``"birefnet-dynamic"``) or
            ``"unavailable"`` when the sidecar was unreachable (opaque passthrough).
        alpha_mean: mean of the alpha matte in [0, 1]; 1.0 for the opaque fallback.
        detail: human-readable note (e.g. the sidecar-unreachable hint).
    """

    sha256: str | None
    method: str
    alpha_mean: float = 1.0
    detail: str = ""


def cutout_image(
    src: str | Path,
    *,
    resolution: int = 1024,
    store: ArtifactStore | None = None,
    run_ref: str | None = None,
    cert_dir: str | None = None,
    parent_sha: str | None = None,
    vision_client: VisionClient | None = None,
) -> CutoutResult:
    """Remove the background from ``src`` → a transparent-PNG cutout artifact.

    Runs the vision sidecar's BiRefNet matting when reachable. When the sidecar is
    unreachable, returns a flagged opaque passthrough (``method="unavailable"``) — an
    artifact is always produced and the method field records that no matting ran.
    Persists through the shared safety/store/provenance path with a ``cutout`` edge.
    Pass ``vision_client`` to inject a client (tests); otherwise one is created per call.
    """
    from lab.diffusion.pipelines._common import persist_image
    from PIL import Image

    art_store = store or ArtifactStore()
    src_path = Path(src)

    cut, method, alpha_mean, detail = _cutout_via_sidecar(src_path, resolution, vision_client)
    if cut is None:
        detail = "vision sidecar unreachable; opaque passthrough (not a real cutout)"
        _log.info(detail)
        cut = Image.open(src_path).convert("RGBA")
        method, alpha_mean = "unavailable", 1.0

    sha = persist_image(
        cut,
        store=art_store,
        generator_model=f"birefnet-dynamic:{method}",
        prompt=f"background removal ({method})",
        run_ref=run_ref,
        cert_dir=cert_dir,
        edge_kind="cutout",
        parent_sha=parent_sha,
    )
    return CutoutResult(sha256=sha, method=method, alpha_mean=alpha_mean, detail=detail)


def _cutout_via_sidecar(
    src: Path, resolution: int, client: VisionClient | None
) -> tuple[Any, str, float, str]:
    """Call the sidecar; return ``(image, method, alpha_mean, detail)`` or ``(None, ...)``."""
    import base64
    import contextlib
    from io import BytesIO

    from PIL import Image

    try:
        from lab.vision.client import VisionClient
    except ImportError:
        return None, "", 1.0, ""

    vc = client or VisionClient()
    try:
        response = vc.remove_background(src, resolution=resolution, timeout=_MATTE_TIMEOUT_SEC)
    except Exception as exc:
        _log.info("vision remove_background failed (%s); passthrough fallback", type(exc).__name__)
        return None, "", 1.0, ""
    finally:
        if client is None:
            with contextlib.suppress(Exception):
                vc.close()

    cut = Image.open(BytesIO(base64.b64decode(response.image_base64))).convert("RGBA")
    return cut, response.method, response.alpha_mean, ""
