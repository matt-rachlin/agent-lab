"""Video post-processing chain — RIFE interpolation + Real-ESRGAN/SeedVR2 upscale
(plan §1.2, §4 Phase 5; EXP-D7). "The biggest cheap quality lever":

    "Generate short/low-res, then upscale + interpolate as separate passes.
    This is the single biggest lever for making 12 GB output look good."
    (video-diffusion.md, Post-processing)

RIFE (frame interpolation, real-time / tiny VRAM) runs first, then a spatial
upscale (Real-ESRGAN — fast/cheap; SeedVR2 — higher quality, one-step DiT
restorer) runs on the (possibly interpolated) frame sequence. Each stage is
independently toggleable and its runtime is lazily imported; an absent wheel
degrades to a **flagged skip** (never a silent no-op) exactly like
``pipelines/upscale.py``'s RealESRGAN-vs-PIL-Lanczos fallback.

Persists the final frame sequence as one video artifact through
``pipelines.t2v``'s shared safety→store→sign→row path
(:func:`~lab.diffusion.pipelines.t2v.persist_video`), with a ``video_post``
lineage edge back to the source clip when a ``parent_sha`` is given.

Heavy imports (torch, RIFE/RealESRGAN/SeedVR2 runtimes) live inside functions;
importing this module is safe in the torch-less gate venv.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from lab.diffusion.artifacts import ArtifactStore
from lab.diffusion.pipelines.t2v import frames_to_media, persist_video

__all__ = [
    "PostChainResult",
    "StepResult",
    "realesrgan_video_available",
    "rife_available",
    "run_post_chain",
    "seedvr2_available",
]

_log = logging.getLogger("lab.diffusion.pipelines.video_post")

_RIFE_SKIP_DETAIL = "RIFE runtime (rife-ncnn-vulkan-python) not installed (.venv-diffusion optional dep); interpolation skipped"
_REALESRGAN_SKIP_DETAIL = (
    "RealESRGAN runtime not installed (.venv-diffusion optional dep); upscale skipped"
)
_SEEDVR2_SKIP_DETAIL = (
    "SeedVR2 runtime not installed (no PyPI wheel today; GitHub-vendored only); upscale skipped"
)


def rife_available() -> bool:
    """True iff the RIFE frame-interpolation runtime imports.

    ``rife-ncnn-vulkan-python`` (PyPI, import name ``rife_ncnn_vulkan_python``)
    is the pip-installable RIFE binding used here (video-diffusion.md: "RIFE
    (rife47/rife49 recommended) ... real-time, tiny VRAM, best for 2x smoothing").
    """
    import importlib.util

    return importlib.util.find_spec("rife_ncnn_vulkan_python") is not None


def realesrgan_video_available() -> bool:
    """True iff the RealESRGAN runtime imports (reuses ``pipelines/upscale.py``'s
    dependency pair, applied per-frame instead of to a single image)."""
    import importlib.util

    return (
        importlib.util.find_spec("realesrgan") is not None
        and importlib.util.find_spec("basicsr") is not None
    )


def seedvr2_available() -> bool:
    """True iff a SeedVR2 runtime is importable.

    SeedVR2 has no PyPI wheel today (verified 2026-07-15: ``pypi.org/pypi/
    seedvr2/json`` 404s) — it ships only as a GitHub-vendored ComfyUI node, so
    this returns False until an out-of-band install lands. Kept as a probe
    (mirroring :func:`rife_available` / :func:`realesrgan_video_available`) so
    a later vendored install lights it up without a call-site change.
    """
    import importlib.util

    return importlib.util.find_spec("seedvr2") is not None


@dataclass(frozen=True, slots=True)
class StepResult:
    """Outcome of one post-chain stage.

    Attributes:
        step: ``"interpolate"`` | ``"upscale"``.
        method: the runtime that ran (``"rife"``, ``"realesrgan"``,
            ``"seedvr2"``), or ``"skipped"`` when its dependency was absent or
            the caller disabled the stage.
        ran: whether the stage actually transformed the frames.
        detail: human-readable note — always populated on a skip, so a caller
            never has to infer *why* a stage didn't run.
    """

    step: str
    method: str
    ran: bool
    detail: str = ""


@dataclass(frozen=True, slots=True)
class PostChainResult:
    """Outcome of the full interpolate→upscale→persist chain.

    Attributes:
        sha256: the persisted artifact SHA-256, or ``None`` if the output
            safety gate refused it.
        steps: one :class:`StepResult` per stage, in run order.
        fps: the final clip's frame rate (doubled by a successful RIFE pass).
        width / height: final frame dimensions.
    """

    sha256: str | None
    steps: list[StepResult]
    fps: int
    width: int
    height: int


def run_post_chain(
    frames: list[Any],
    *,
    fps: int,
    width: int,
    height: int,
    store: ArtifactStore | None = None,
    generator_model: str = "video-post-chain",
    prompt: str = "post-process (RIFE + upscale)",
    run_ref: str | None = None,
    cert_dir: str | None = None,
    parent_sha: str | None = None,
    interpolate: bool = True,
    upscale: bool = True,
    upscaler: str = "realesrgan",
    upscale_factor: int = 2,
) -> PostChainResult:
    """Run RIFE interpolation then a spatial upscale over ``frames``, then persist.

    ``interpolate``/``upscale`` toggle each stage independently; ``upscaler``
    selects ``"realesrgan"`` (default, fast) or ``"seedvr2"`` (quality, see
    :func:`seedvr2_available`'s no-PyPI-wheel caveat). A disabled or
    dependency-absent stage records a flagged :class:`StepResult` and passes
    ``frames`` through unchanged — the chain never silently drops a requested
    stage without saying so. Persists the final sequence through
    ``pipelines.t2v.persist_video`` with a ``video_post`` lineage edge when
    ``parent_sha`` is given.
    """
    steps: list[StepResult] = []
    out_frames = frames
    out_fps = fps

    if interpolate:
        out_frames, out_fps, step = _run_rife(out_frames, out_fps)
        steps.append(step)
    else:
        steps.append(StepResult("interpolate", "skipped", False, "interpolate=False"))

    if upscale:
        out_frames, step = _run_upscale(out_frames, upscaler, upscale_factor)
        steps.append(step)
    else:
        steps.append(StepResult("upscale", "skipped", False, "upscale=False"))

    out_width = getattr(out_frames[0], "width", width) if out_frames else width
    out_height = getattr(out_frames[0], "height", height) if out_frames else height

    art_store = store or ArtifactStore()
    data, ext, method = frames_to_media(out_frames, out_fps)
    duration_sec = (len(out_frames) / out_fps) if out_fps else 0.0
    sha = persist_video(
        data,
        ext,
        store=art_store,
        generator_model=f"{generator_model}:{method}",
        prompt=prompt,
        width=out_width,
        height=out_height,
        duration_sec=duration_sec,
        run_ref=run_ref,
        cert_dir=cert_dir,
        edge_kind="video_post" if parent_sha else None,
        parent_sha=parent_sha,
    )
    return PostChainResult(sha256=sha, steps=steps, fps=out_fps, width=out_width, height=out_height)


def _run_rife(frames: list[Any], fps: int) -> tuple[list[Any], int, StepResult]:
    if not rife_available():
        _log.info(_RIFE_SKIP_DETAIL)
        return frames, fps, StepResult("interpolate", "skipped", False, _RIFE_SKIP_DETAIL)
    try:
        interpolated = _rife_interpolate(frames)
    except (TypeError, RuntimeError, ValueError, OSError, ImportError) as exc:
        # An IMPORTABLE-but-unusable RIFE is a real state, not a hypothetical: the
        # PyPI sdist builds cleanly on this box (once swig is present) yet its SWIG
        # binding rejects its own documented ctor — ``Rife(gpuid=0)`` raises
        # ``TypeError: in method 'new_RifeWrapped', argument 4 of type 'bool'``
        # (2026-07-15, rife-ncnn-vulkan-python 1.2.1 + SWIG 4.3.1). rife_available()
        # is a find_spec probe, so it says True and the chain would CRASH here —
        # taking the whole (already-paid-for) post-process down over an optional
        # nicety. Degrade to the same flagged skip an absent runtime gets: the clip
        # survives, and `detail` names the real cause rather than claiming
        # "not installed".
        detail = f"RIFE runtime present but unusable ({type(exc).__name__}: {exc}); skipped"
        _log.warning(detail)
        return frames, fps, StepResult("interpolate", "skipped", False, detail)
    return interpolated, fps * 2, StepResult("interpolate", "rife", True, "2x frame interpolation")


def _rife_interpolate(
    frames: list[Any],
) -> list[Any]:  # pragma: no cover - needs the GPU/vulkan wheel
    """2x-interpolate ``frames`` via ``rife-ncnn-vulkan-python``.

    Inserts one synthesized mid-frame between every consecutive pair, doubling
    the effective fps (the caller doubles ``fps`` to match).
    """
    import numpy as np
    import rife_ncnn_vulkan_python  # type: ignore[import-not-found] # pyright: ignore[reportMissingImports]

    rife = rife_ncnn_vulkan_python.Rife(gpuid=0)
    out: list[Any] = []
    for i in range(len(frames) - 1):
        out.append(frames[i])
        mid = rife.process(np.array(frames[i]), np.array(frames[i + 1]))
        out.append(_to_pil(mid))
    if frames:
        out.append(frames[-1])
    return out


def _run_upscale(frames: list[Any], upscaler: str, factor: int) -> tuple[list[Any], StepResult]:
    if upscaler == "seedvr2":
        if not seedvr2_available():
            _log.info(_SEEDVR2_SKIP_DETAIL)
            return frames, StepResult("upscale", "skipped", False, _SEEDVR2_SKIP_DETAIL)
        return _seedvr2_upscale(frames, factor), StepResult(
            "upscale", "seedvr2", True, f"seedvr2 x{factor}"
        )
    if not realesrgan_video_available():
        _log.info(_REALESRGAN_SKIP_DETAIL)
        return frames, StepResult("upscale", "skipped", False, _REALESRGAN_SKIP_DETAIL)
    return _realesrgan_upscale_frames(frames, factor), StepResult(
        "upscale", "realesrgan", True, f"realesrgan x{factor}"
    )


def _realesrgan_upscale_frames(
    frames: list[Any], factor: int
) -> list[Any]:  # pragma: no cover - needs the GPU wheel
    """Upscale every frame x``factor`` via RealESRGAN (per-frame, same model
    resident across the clip — mirrors ``pipelines/upscale.py::_realesrgan``)."""
    import numpy as np
    from basicsr.archs.rrdbnet_arch import RRDBNet  # pyright: ignore[reportMissingImports]
    from lab.diffusion.hf_env import pin_hf_cache
    from realesrgan import RealESRGANer  # pyright: ignore[reportMissingImports]

    from lab.core.gpu_lease import gpu_lease
    from lab.platform.gpu_probe import wait_for_gpu_free

    pin_hf_cache()
    model = RRDBNet(
        num_in_ch=3, num_out_ch=3, num_feat=64, num_block=23, num_grow_ch=32, scale=factor
    )
    with gpu_lease(owner="diffusion:video_post:realesrgan", wait_sec=600.0):
        wait_for_gpu_free(timeout_sec=600.0, respect_lease=False)
        upsampler = RealESRGANer(scale=factor, model_path=None, model=model, half=True)
        out = []
        for frame in frames:
            enhanced, _ = upsampler.enhance(np.array(frame), outscale=factor)
            out.append(_to_pil(enhanced))
    return out


def _seedvr2_upscale(
    frames: list[Any], factor: int
) -> list[Any]:  # pragma: no cover - no PyPI wheel today
    """Upscale every frame x``factor`` via SeedVR2 (one-step DiT restorer).

    Reached only once a SeedVR2 runtime is vendored into ``.venv-diffusion``
    (see :func:`seedvr2_available`'s no-PyPI-wheel note); the import is deferred
    to that point so this module never fails to import on this box today.
    """
    import numpy as np
    import seedvr2  # type: ignore[import-not-found] # pyright: ignore[reportMissingImports]

    from lab.core.gpu_lease import gpu_lease
    from lab.platform.gpu_probe import wait_for_gpu_free

    with gpu_lease(owner="diffusion:video_post:seedvr2", wait_sec=600.0):
        wait_for_gpu_free(timeout_sec=600.0, respect_lease=False)
        restorer = seedvr2.Restorer(scale=factor)
        out = [_to_pil(restorer.restore(np.array(frame))) for frame in frames]
    return out


def _to_pil(array: Any) -> Any:  # pragma: no cover - trivial glue, needs numpy/PIL
    from PIL import Image

    return Image.fromarray(array)
