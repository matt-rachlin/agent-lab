"""Text-to-video recipe — LTX-Video-2B fast tier / Wan-2.2-TI2V-5B quality tier /
Wan-2.1-1.3B safe baseline (plan §1.2, §4 Phase 5; EXP-D7 / EXP-085).

Three local ``diffusers`` model families cover the ADOPT-NOW t2v tier per the
video-diffusion survey note:

* ``ltx-video-2b`` — 8-step distilled, the fastest thing that fits on 12 GB
  (``LTXPipeline``).
* ``wan22-ti2v-5b`` — dense 5B, best native 480p fit on this card, the
  **default** quality tier (``WanPipeline`` — the same classic pipeline class
  covers both Wan 2.1 and the Wan 2.2 dense 5B checkpoint; only the MoE
  14B-class variants need the two-transformer/``boundary_ratio`` path, still
  handled transparently by ``WanPipeline.from_pretrained``).
* ``wan21-1.3b`` — dense, the safe baseline that "just runs" (``WanPipeline``).

This module also owns the shared video persist path (:func:`persist_video`) and
the mp4-vs-frames encode helper (:func:`frames_to_media`) that
:mod:`lab.diffusion.pipelines.i2v` and :mod:`lab.diffusion.pipelines.video_post`
import — the video-modality sibling of ``pipelines._common.persist_image``,
kept in this module rather than ``_common.py`` (owned by a concurrent build
lane in this worktree) per the safety→store→sign→row pattern those functions
already establish for images.

Heavy imports (torch, diffusers, imageio) live inside functions, never at
module scope, so ``import lab.diffusion.pipelines.t2v`` is safe in the
torch-less gate venv (mypy/pyright/pytest). The runtime path only fires in
``.venv-diffusion``.
"""

from __future__ import annotations

import hashlib
import io
import logging
import uuid
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from lab.diffusion.accel import accel_for
from lab.diffusion.artifacts import ArtifactStore
from lab.diffusion.registry import ModelEntry, Registry, load_registry
from lab.diffusion.request import GenerationRequest, GenerationResult, Intent, JobState, Modality
from lab.diffusion.schedulers import DEFAULT_STEPS, SchedulerPolicy, scheduler_for

if TYPE_CHECKING:  # pragma: no cover - typing only; never imported in the gate
    from diffusers import DiffusionPipeline  # pyright: ignore[reportMissingImports]
    from lab.diffusion.artifacts import ArtifactRecord

__all__ = [
    "DEFAULT_DURATION_SEC",
    "DEFAULT_FPS",
    "FAMILY_TEMPORAL_DOWNSAMPLE",
    "T2V_PIPELINE_CLASS",
    "VIDEO_DEFAULT_DIMS",
    "frames_for_duration",
    "frames_to_media",
    "mp4_export_available",
    "persist_video",
    "prompt_hash",
    "request_to_video_kwargs",
    "text_to_video",
]

_log = logging.getLogger("lab.diffusion.pipelines.t2v")

#: registry model id → diffusers pipeline class name. Keyed on the model id
#: (not ``family``) because the shared "wan" family spans three distinct
#: pipelines (t2v / i2v / VACE-control) — verified against the INSTALLED
#: diffusers (0.39) API surface, not from memory (all three resolve on 0.39).
T2V_PIPELINE_CLASS: dict[str, str] = {
    "ltx-video-2b": "LTXPipeline",
    "wan22-ti2v-5b": "WanPipeline",
    "wan21-1.3b": "WanPipeline",
}

#: temporal downsample factor of each model's video VAE. Wan/LTX both require
#: the pixel-space frame count to satisfy ``num_frames == k * downsample + 1``
#: for some integer k (the diffusers examples default to 81 = 4*20+1 for Wan,
#: 161 = 8*20+1 for LTX) — :func:`frames_for_duration` snaps to the nearest
#: valid count rather than passing an arbitrary ``duration * fps`` through.
FAMILY_TEMPORAL_DOWNSAMPLE: dict[str, int] = {
    "ltx-video-2b": 8,
    "wan22-ti2v-5b": 4,
    "wan21-1.3b": 4,
}

#: (width, height) 12GB-safe defaults per the survey ("Wan 2.2 TI2V-5B ... runs
#: cleanly at 480p on any 12 GB card"; "LTX-Video ... 12 GB sweet spot handles
#: 768x768 comfortably, 512x512 with headroom" — video-diffusion.md). Landscape
#: 480p-class framing for all three, close to each pipeline's own native default.
VIDEO_DEFAULT_DIMS: dict[str, tuple[int, int]] = {
    "ltx-video-2b": (704, 512),
    "wan22-ti2v-5b": (832, 480),
    "wan21-1.3b": (832, 480),
}

#: The distilled LTX 2B's own sampling schedule, read out of the checkpoint's
#: ``config`` metadata (``allowed_inference_steps``) rather than assumed: the
#: distill was trained against these 8 sigmas specifically, which is *why*
#: ``schedulers.py``'s ``ltx`` family policy pins 8 steps.
#:
#: **Documentation only — NOT wired into the call today.** ``LTXPipeline.__call__``
#: on the installed diffusers 0.39 unconditionally builds its own
#: ``sigmas = np.linspace(1.0, 1/steps, steps)`` and forwards it to
#: ``retrieve_timesteps(..., timesteps, sigmas=sigmas)``, while that helper raises
#: ``"Only one of timesteps or sigmas can be passed"`` when both are non-None. So
#: the pipeline's public ``timesteps=`` argument is unreachable on 0.39 — passing
#: it always raises — and there is no public seam for custom sigmas. LTX therefore
#: samples on the generic linear 8-sigma schedule (plus the pipeline's resolution-
#: dependent ``mu`` shift), which is close to, but not identical to, the distill's
#: trained schedule. Recorded here so the gap is visible rather than folklore; an
#: upstream fix or a scheduler-level sigma pin would close it.
LTX_DISTILLED_SIGMAS: tuple[float, ...] = (
    1.0,
    0.9937,
    0.9875,
    0.9812,
    0.975,
    0.9094,
    0.725,
    0.4219,
)


#: 12GB-safe clip length default per the survey ("Wan 2.2 TI2V-5B ... 121
#: frames (5 s)" at 24 fps native; this lab defaults to 16 fps to keep the
#: snapped frame count small and generation fast across all three tiers).
DEFAULT_DURATION_SEC: float = 5.0
DEFAULT_FPS: int = 16


def _normalize_frames(frames: Any) -> list[Any]:
    """Coerce a pipeline's frame output to a list of PIL RGB images.

    The video pipelines default to ``output_type="np"``, which yields a
    **float32 ndarray in [0, 1]** — not the PIL images the rest of this module's
    contract assumes. That mismatch is silent in the mp4 path (diffusers'
    ``export_to_video`` accepts both) but is a hard ``AttributeError`` in the
    PNG-zip fallback (``frame.save``) and makes ``video_post``'s
    ``getattr(frame, "width", ...)`` silently return the *caller's* fallback
    dimensions instead of the real ones.

    :func:`text_to_video` asks for ``output_type="pil"`` up front so this is a
    no-op on the happy path; this stays as the belt-and-braces coercion for any
    caller (notably :mod:`video_post`, which takes frames from anywhere).
    """
    out: list[Any] = []
    for frame in frames:
        if hasattr(frame, "save"):  # already a PIL image
            out.append(frame)
            continue
        import numpy as np
        from PIL import Image

        arr = np.asarray(frame)
        if arr.dtype != np.uint8:  # float [0,1] -> uint8 [0,255]
            arr = (np.clip(arr, 0.0, 1.0) * 255.0).round().astype(np.uint8)
        out.append(Image.fromarray(arr).convert("RGB"))
    return out


def prompt_hash(prompt: str) -> str:
    """SHA-256 of a prompt, recorded in the provenance manifest (mirrors
    ``pipelines._common.prompt_hash`` for the video modality)."""
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def frames_for_duration(duration_sec: float, fps: int, *, temporal_downsample: int) -> int:
    """Snap ``duration_sec * fps`` to the nearest valid ``k * downsample + 1`` count.

    Wan and LTX both encode video through a temporally-downsampling VAE, so the
    pixel-space frame count passed to the pipeline must be
    ``k * temporal_downsample + 1`` for some integer k ≥ 1. Rounds to the
    nearest valid count (never below one full downsample step).
    """
    raw = max(1, round(duration_sec * fps))
    k = max(1, round((raw - 1) / temporal_downsample))
    return k * temporal_downsample + 1


def request_to_video_kwargs(
    request: GenerationRequest,
    policy: SchedulerPolicy,
    *,
    width: int,
    height: int,
    num_frames: int,
    model_id: str,
) -> dict[str, Any]:
    """Map a :class:`GenerationRequest` + scheduler policy → video pipeline kwargs.

    Pure + torch-less (unit-testable). ``request.steps`` wins; else the family
    scheduler policy's default (``schedulers.py`` owns the per-family decode
    surface — LTX's CFG-free 8-step distill recipe, Wan's 20-step / guidance-5.0
    native settings). ``model_id`` is retained for logging/diagnostics and to keep
    the signature stable for per-model divergence, but the *policy* is the source
    of truth: a per-model override table here would silently shadow it. The caller
    filters the result against the concrete pipeline's ``__call__`` signature
    at runtime, exactly like ``backends/diffusers_local.py::request_to_pipe_kwargs``.
    """
    del model_id  # policy (keyed on family) owns steps/guidance — see docstring
    steps = request.steps or policy.default_steps or DEFAULT_STEPS
    kwargs: dict[str, Any] = {
        "prompt": request.prompt,
        "height": height,
        "width": width,
        "num_frames": num_frames,
        "num_inference_steps": steps,
        "guidance_scale": policy.default_guidance,
        # Ask for PIL up front: the pipelines default to float32 ndarray in [0,1]
        # (see _normalize_frames), which breaks the PNG-zip fallback and hides the
        # real frame dims from video_post.
        "output_type": "pil",
    }
    if request.negative_prompt:
        kwargs["negative_prompt"] = request.negative_prompt
    return kwargs


def mp4_export_available() -> bool:
    """True iff ``imageio`` + ``imageio-ffmpeg`` are importable (the mp4 encode path).

    diffusers' own ``export_to_video`` degrades to a legacy OpenCV backend
    without these, but that path is not vendored in ``.venv-diffusion`` today —
    the honest, flagged behaviour here is the PNG-frame zip fallback (below),
    never a silent format switch.
    """
    import importlib.util

    return (
        importlib.util.find_spec("imageio") is not None
        and importlib.util.find_spec("imageio_ffmpeg") is not None
    )


def frames_to_media(frames: list[Any], fps: int) -> tuple[bytes, str, str]:
    """Encode ``frames`` (PIL images) to mp4 when available, else a flagged zip.

    Returns ``(data, ext, method)``: ``method`` is ``"mp4"`` when
    :func:`mp4_export_available` and diffusers' ``export_to_video`` succeed, or
    ``"png-frames-zip"`` — a deterministic zip of per-frame PNGs — when the mp4
    runtime is absent. The caller always gets one persistable artifact; which
    path ran is never silent (``method`` is threaded into ``generator_model``
    by every caller).
    """
    if mp4_export_available():
        return _export_mp4(frames, fps)
    _log.info("imageio/imageio-ffmpeg unavailable; PNG-frame zip fallback (flagged)")
    return _zip_png_frames(_normalize_frames(frames)), "zip", "png-frames-zip"


def _export_mp4(
    frames: list[Any], fps: int
) -> tuple[bytes, str, str]:  # pragma: no cover - needs imageio-ffmpeg
    import tempfile

    from diffusers.utils import export_to_video  # pyright: ignore[reportMissingImports]

    with tempfile.TemporaryDirectory() as td:
        out_path = str(Path(td) / "clip.mp4")
        export_to_video(frames, out_path, fps=fps)
        return Path(out_path).read_bytes(), "mp4", "mp4"


def _zip_png_frames(frames: list[Any]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for i, frame in enumerate(frames):
            frame_buf = io.BytesIO()
            frame.save(frame_buf, format="PNG")
            zf.writestr(f"frame_{i:05d}.png", frame_buf.getvalue())
    return buf.getvalue()


def persist_video(
    data: bytes,
    ext: str,
    *,
    store: ArtifactStore,
    generator_model: str,
    prompt: str,
    width: int,
    height: int,
    duration_sec: float,
    run_ref: str | None = None,
    cert_dir: str | None = None,
    edge_kind: str | None = None,
    parent_sha: str | None = None,
) -> str | None:
    """Safety-scan, content-address, C2PA-sign, and row-record one video artifact.

    The video-modality sibling of ``pipelines._common.persist_image`` (safety →
    store → provenance → ``gen_artifacts`` row, with a best-effort
    ``gen_lineage`` edge when ``edge_kind``/``parent_sha`` are both given —
    ``i2v`` from :mod:`i2v`, ``video_post`` from :mod:`video_post`). Returns the
    artifact SHA-256, or ``None`` if the output-safety gate refused it.
    """
    from lab.diffusion import provenance, safety

    out_verdict = safety.check_output(
        {"modality": "video", "generator_model": generator_model, "prompt": prompt}
    )
    if out_verdict.refused:
        _log.warning("output refused by safety: %s", out_verdict.category)
        return None

    record: ArtifactRecord = store.store_bytes(
        data,
        "video",
        ext,
        width=width,
        height=height,
        duration=duration_sec,
        run_ref=run_ref,
    )
    provenance.sign_asset(
        record.path,
        generator_model=generator_model,
        prompt_hash=prompt_hash(prompt),
        cert_dir=cert_dir,
    )
    try:
        artifact_id = store.insert_row(record)
        if edge_kind and parent_sha:
            _insert_video_lineage(artifact_id, parent_sha, edge_kind)
    except Exception:  # DB optional
        _log.debug("gen_artifacts/lineage row skipped (DB unavailable)", exc_info=True)
    return record.sha256


def _insert_video_lineage(artifact_id: int, parent_sha: str, edge_kind: str) -> None:
    from lab.core.pg_pool import pg_connection

    with pg_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM gen_artifacts WHERE sha256 = %s", (parent_sha,))
        parent = cur.fetchone()
        if parent is None:
            return
        cur.execute(
            "INSERT INTO gen_lineage (artifact_id, parent_artifact_id, edge_kind) "
            "VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
            (artifact_id, int(parent[0]), edge_kind),
        )
        conn.commit()


def text_to_video(
    request: GenerationRequest,
    *,
    duration_sec: float = DEFAULT_DURATION_SEC,
    fps: int = DEFAULT_FPS,
    registry: Registry | None = None,
    store: ArtifactStore | None = None,
    run_ref: str | None = None,
    gpu_wait_sec: float = 600.0,
    cert_dir: str | None = None,
) -> GenerationResult:
    """Generate video(s) for ``request`` via the local Wan/LTX diffusers pipelines.

    ``request.model_id`` selects the tier: ``ltx-video-2b`` (fast, 8-step),
    ``wan22-ti2v-5b`` (quality — the default, best native 12 GB fit), or
    ``wan21-1.3b`` (safe baseline). ``request.width``/``request.height``
    override the model's 12GB-safe 480p-class default; ``duration_sec``/``fps``
    set the clip length (default ~5 s @16 fps). Runs under the lab GPU lease
    (ADR-076); persists each seed's clip through :func:`persist_video`.
    """
    if request.modality is not Modality.VIDEO:
        raise ValueError("text_to_video requires request.modality == Modality.VIDEO")

    reg = registry or load_registry()
    model_id = request.model_id or "wan22-ti2v-5b"
    if model_id not in T2V_PIPELINE_CLASS:
        raise ValueError(
            f"{model_id!r} is not a text_to_video model; choose one of {sorted(T2V_PIPELINE_CLASS)}"
        )
    entry = reg.get(model_id)
    entry.ensure_loadable()
    if entry.internal_only and request.intent is not Intent.INTERNAL:
        raise RuntimeError(
            f"model {entry.id!r} is internal_only; request intent must be 'internal'"
        )
    art_store = store or ArtifactStore()
    policy = scheduler_for(entry.family)

    width, height = VIDEO_DEFAULT_DIMS[model_id]
    width = request.width or width
    height = request.height or height
    downsample = FAMILY_TEMPORAL_DOWNSAMPLE[model_id]
    num_frames = frames_for_duration(duration_sec, fps, temporal_downsample=downsample)

    job_id = uuid.uuid4().hex
    seeds = request.seeds or [uuid.uuid4().int % (2**31)]

    from lab.core.gpu_lease import gpu_lease
    from lab.platform.gpu_probe import wait_for_gpu_free

    with gpu_lease(owner=f"diffusion:{entry.id}:t2v", wait_sec=gpu_wait_sec):
        if not wait_for_gpu_free(timeout_sec=gpu_wait_sec, respect_lease=False):
            raise RuntimeError("GPU did not free within timeout; diffusion yields (ADR-076)")
        pipe = _load_t2v_pipeline(entry, policy)
        shas = _run_t2v(
            pipe,
            entry,
            request,
            policy,
            seeds,
            width,
            height,
            num_frames,
            fps,
            store=art_store,
            run_ref=run_ref,
            cert_dir=cert_dir,
        )

    return GenerationResult(
        job_id=job_id,
        status=JobState.SUCCEEDED,
        model_id=entry.id,
        backend="diffusers_local",
        seeds=seeds,
        artifact_shas=shas,
    )


def _load_t2v_pipeline(entry: ModelEntry, policy: SchedulerPolicy) -> DiffusionPipeline:
    # pin_hf_cache() MUST run before `import diffusers`: huggingface_hub freezes
    # `constants.HF_HUB_CACHE` at ITS import (which `import diffusers` triggers),
    # and pinning afterwards sets the env vars but cannot move the already-frozen
    # constant — precisely the failure hf_env.py's docstring warns about. Importing
    # diffusers first silently resolved every load against the box-default cache
    # ~/.cache/huggingface, which is a **symlink onto /data RAID0** — the exact
    # routing ADR-074 rule 6 forbids. It went unnoticed because a duplicate copy of
    # both Wan repos happens to sit in that /data cache, so Wan "worked" while
    # loading the wrong copy; LTX (present only in the /home diffusion cache)
    # failed with LocalEntryNotFoundError, which is what surfaced this.
    from lab.diffusion.hf_env import pin_hf_cache

    pin_hf_cache()

    import diffusers  # pyright: ignore[reportMissingImports]
    import torch
    from lab.diffusion.accel import apply_accel
    from lab.diffusion.schedulers import apply_scheduler

    cls_name = T2V_PIPELINE_CLASS[entry.id]
    pipe_cls = getattr(diffusers, cls_name)
    dtype = torch.bfloat16  # pyright: ignore[reportPrivateImportUsage] - Wan/LTX are bf16-native flow DiT
    _log.info("loading %s (%s, %s) rev=%s", entry.id, cls_name, dtype, entry.revision)
    # `single_file` (registry) marks an entry whose weights are ONE checkpoint in a
    # repo that ships many, so it needs component-wise assembly instead of
    # from_pretrained — driven by the registry rather than a hardcoded model id.
    if entry.single_file:
        pipe = _load_ltx_from_single_file(entry, pipe_cls, dtype)
    else:
        pipe = pipe_cls.from_pretrained(
            entry.path,
            torch_dtype=dtype,
            revision=entry.revision,
            use_safetensors=True,
        )
    # schedulers.py owns the swap/no-swap call: the wan + ltx policies carry the
    # `scheduler_class=None` sentinel, so this keeps their pipeline-native
    # scheduler (Wan's UniPC at flow_shift=5.0) without a family check here.
    apply_scheduler(pipe, policy)
    applied = apply_accel(pipe, accel_for(entry.family))
    _log.info(
        "accel applied to %s (scheduler %s): %s", entry.id, type(pipe.scheduler).__name__, applied
    )
    return pipe


def _load_ltx_from_single_file(
    entry: ModelEntry, pipe_cls: Any, dtype: Any
) -> DiffusionPipeline:  # pragma: no cover - needs diffusers + the weights
    """Assemble :class:`LTXPipeline` from the distilled **single-file** checkpoint.

    Unlike the Wan repos (full diffusers layouts with a bundled umt5-xxl encoder),
    the lab's LTX asset is one file — named by the registry entry's ``single_file``
    — holding only the transformer (``model.*``) and the VAE (``vae.*``), with **no
    text encoder**. So ``from_pretrained`` cannot work; the pipeline is built
    component-wise: transformer + VAE via ``from_single_file`` (which keeps the
    *distilled* weights the registry entry actually names), and the text
    encoder / tokenizer / scheduler from the same repo's diffusers layout at the
    **same pinned revision** — same repo, same SHA, same license, so no
    provenance or licensing drift (ADR-074).
    """
    from diffusers import (  # pyright: ignore[reportMissingImports]
        AutoencoderKLLTXVideo,
        FlowMatchEulerDiscreteScheduler,
        LTXVideoTransformer3DModel,
    )
    from transformers import T5EncoderModel, T5TokenizerFast

    single_file = _ltx_single_file_path(entry)
    if not entry.revision:
        # Fail loud rather than fall back to "main": the entry is pinned in its YAML
        # (audit X-6, "no unpinned HF loads") and an unpinned offline load cannot
        # work anyway — the snapshot is cached under its SHA with no refs/main.
        raise RuntimeError(
            f"model {entry.id!r}: single-file assembly requires a pinned `revision:` "
            "in its registry YAML (an unpinned load needs network and cannot resolve "
            "offline)"
        )
    revision = entry.revision
    _log.info("ltx: assembling from single file %s", single_file)
    transformer = LTXVideoTransformer3DModel.from_single_file(single_file, torch_dtype=dtype)
    vae = AutoencoderKLLTXVideo.from_single_file(single_file, torch_dtype=dtype)
    text_encoder = T5EncoderModel.from_pretrained(
        entry.path, subfolder="text_encoder", revision=revision, torch_dtype=dtype
    )
    tokenizer = T5TokenizerFast.from_pretrained(
        entry.path, subfolder="tokenizer", revision=revision
    )
    scheduler = FlowMatchEulerDiscreteScheduler.from_pretrained(
        entry.path, subfolder="scheduler", revision=revision
    )
    return pipe_cls(
        transformer=transformer,
        vae=vae,
        text_encoder=text_encoder,
        tokenizer=tokenizer,
        scheduler=scheduler,
    )


def _ltx_single_file_path(entry: ModelEntry) -> str:  # pragma: no cover - needs the weights
    """Resolve the entry's ``single_file`` checkpoint inside the pinned HF snapshot.

    The filename comes from the registry (``single_file``, the safetensors twin of
    ``gguf_file``) rather than a module constant: ``Lightricks/LTX-Video`` ships
    every LTX release side by side, so the repo id alone does not identify the
    weight, and which checkpoint we load is registry-visible provenance.
    """
    from huggingface_hub import hf_hub_download

    if not entry.single_file:  # unreachable: the caller only routes here when set
        raise RuntimeError(f"model {entry.id!r}: single-file assembly without `single_file`")
    return hf_hub_download(
        entry.path,
        entry.single_file,
        revision=entry.revision,
        local_files_only=True,
    )


def _run_t2v(
    pipe: DiffusionPipeline,
    entry: ModelEntry,
    request: GenerationRequest,
    policy: SchedulerPolicy,
    seeds: list[int],
    width: int,
    height: int,
    num_frames: int,
    fps: int,
    *,
    store: ArtifactStore,
    run_ref: str | None,
    cert_dir: str | None,
) -> list[str]:
    import inspect

    import torch

    base_kwargs = request_to_video_kwargs(
        request, policy, width=width, height=height, num_frames=num_frames, model_id=entry.id
    )
    accepted = set(inspect.signature(pipe.__call__).parameters)
    call_kwargs = {k: v for k, v in base_kwargs.items() if k in accepted}

    shas: list[str] = []
    for seed in seeds:
        # CPU generator for cross-offload reproducibility (fixed seed → byte-
        # identical latents), matching backends/diffusers_local.py's convention.
        generator = torch.Generator(device="cpu").manual_seed(int(seed))  # pyright: ignore[reportPrivateImportUsage]
        output = pipe(generator=generator, **call_kwargs)
        frames = output.frames[0]
        data, ext, method = frames_to_media(frames, fps)
        sha = persist_video(
            data,
            ext,
            store=store,
            generator_model=f"{entry.id}:{method}",
            prompt=request.prompt,
            width=width,
            height=height,
            duration_sec=num_frames / fps,
            run_ref=run_ref,
            cert_dir=cert_dir,
        )
        if sha is not None:
            shas.append(sha)
    return shas
