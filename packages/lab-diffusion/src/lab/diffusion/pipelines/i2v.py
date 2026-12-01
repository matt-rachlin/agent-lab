"""Image-to-video recipe — Wan-2.2-TI2V-5B i2v mode (plan §1.2, §4 Phase 5; EXP-D7).

Wan-2.2-TI2V-5B is text+**image**-to-video (video-diffusion.md: "Wan 2.2
TI2V-5B — dense, 5B, text+image-to-video, ... best native 12 GB fit"), so it is
the one adopt-now local model that covers both :mod:`t2v` and this module. The
source still image is either an existing ``gen_artifacts`` SHA-256 (resolved
through the shared :class:`~lab.diffusion.artifacts.ArtifactStore`) or a plain
filesystem path; a resolved SHA gets an ``i2v`` :mod:`~lab.diffusion.pipelines.
t2v`-style lineage edge back to the source image, a bare path does not (there
is no ``gen_artifacts`` row to link).

Shares :mod:`lab.diffusion.pipelines.t2v`'s video-persist plumbing
(:func:`~lab.diffusion.pipelines.t2v.persist_video`,
:func:`~lab.diffusion.pipelines.t2v.frames_to_media`) rather than duplicating
it — one video-modality persist path for both recipes.

Heavy imports (torch, diffusers, PIL) live inside functions; importing this
module is safe in the torch-less gate venv.
"""

from __future__ import annotations

import inspect
import logging
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

from lab.diffusion.artifacts import ArtifactStore
from lab.diffusion.pipelines.t2v import (
    DEFAULT_DURATION_SEC,
    DEFAULT_FPS,
    FAMILY_TEMPORAL_DOWNSAMPLE,
    VIDEO_DEFAULT_DIMS,
    frames_for_duration,
    frames_to_media,
    persist_video,
)
from lab.diffusion.registry import ModelEntry, Registry, load_registry
from lab.diffusion.request import GenerationRequest, GenerationResult, Intent, JobState, Modality
from lab.diffusion.schedulers import DEFAULT_STEPS, SchedulerPolicy, scheduler_for

if TYPE_CHECKING:  # pragma: no cover - typing only; never imported in the gate
    from diffusers import DiffusionPipeline  # pyright: ignore[reportMissingImports]
    from PIL.Image import Image as PILImage

__all__ = [
    "I2V_MODEL_ID",
    "I2V_PIPELINE_CLASS",
    "IMAGE_STORE_EXTS",
    "image_to_video",
    "request_to_i2v_kwargs",
    "resolve_source_image",
]

_log = logging.getLogger("lab.diffusion.pipelines.i2v")

#: The single adopt-now local i2v model (plan §1.2). Kept as a module constant
#: (not a lookup table like t2v's, which spans three ids) since only one model
#: in the registry does image-to-video today.
I2V_MODEL_ID = "wan22-ti2v-5b"
I2V_PIPELINE_CLASS = "WanImageToVideoPipeline"

#: Candidate extensions tried when resolving a bare SHA-256 against the image
#: content-address tree (``pipelines._common.persist_image`` always writes
#: PNG; the wider list is defensive against a differently-persisted source).
IMAGE_STORE_EXTS: tuple[str, ...] = ("png", "jpg", "jpeg", "webp")


def resolve_source_image(source: str, *, store: ArtifactStore) -> tuple[PILImage, str | None]:
    """Resolve ``source`` — a filesystem path or a ``gen_artifacts`` SHA-256 —
    to a loaded RGB image + the SHA to lineage-link (``None`` for a bare path
    with no store row).

    Raises ``FileNotFoundError`` if ``source`` is neither an existing path nor
    a SHA-256 with a stored image under any of :data:`IMAGE_STORE_EXTS`.
    """
    from PIL import Image

    candidate = Path(source)
    if candidate.exists():
        return Image.open(candidate).convert("RGB"), None
    for ext in IMAGE_STORE_EXTS:
        path = store.path_for(source, "image", ext)
        if path.exists():
            return Image.open(path).convert("RGB"), source
    raise FileNotFoundError(f"i2v source not found as a path or a stored image sha256: {source!r}")


def request_to_i2v_kwargs(
    request: GenerationRequest,
    policy: SchedulerPolicy,
    *,
    width: int,
    height: int,
    num_frames: int,
) -> dict[str, Any]:
    """Map a :class:`GenerationRequest` + scheduler policy → i2v pipeline kwargs.

    Pure + torch-less (unit-testable), mirroring
    ``pipelines.t2v.request_to_video_kwargs``. The source ``image`` itself is
    not part of this mapping — it is passed directly by the caller, which
    resolves it once per job rather than per seed.
    """
    steps = request.steps or policy.default_steps or DEFAULT_STEPS
    kwargs: dict[str, Any] = {
        "prompt": request.prompt,
        "height": height,
        "width": width,
        "num_frames": num_frames,
        "num_inference_steps": steps,
        # Same policy-owned CFG + PIL-output reasoning as t2v.request_to_video_kwargs:
        # schedulers.py's `wan` entry carries the native guidance 5.0.
        "guidance_scale": policy.default_guidance,
        "output_type": "pil",
    }
    if request.negative_prompt:
        kwargs["negative_prompt"] = request.negative_prompt
    return kwargs


def image_to_video(
    request: GenerationRequest,
    source: str,
    *,
    duration_sec: float = DEFAULT_DURATION_SEC,
    fps: int = DEFAULT_FPS,
    registry: Registry | None = None,
    store: ArtifactStore | None = None,
    run_ref: str | None = None,
    gpu_wait_sec: float = 600.0,
    cert_dir: str | None = None,
) -> GenerationResult:
    """Animate ``source`` per ``request.prompt`` via Wan-2.2-TI2V-5B i2v mode.

    ``source`` is either an existing ``gen_artifacts`` SHA-256 or a filesystem
    path to a still image. ``duration_sec``/``fps``/``request.width``/
    ``request.height`` behave exactly as in ``pipelines.t2v.text_to_video``.
    Runs under the lab GPU lease (ADR-076); persists each seed's clip through
    ``pipelines.t2v.persist_video`` with an ``i2v`` lineage edge back to the
    source image when it resolved to a stored SHA.
    """
    if request.modality is not Modality.VIDEO:
        raise ValueError("image_to_video requires request.modality == Modality.VIDEO")

    reg = registry or load_registry()
    entry = reg.get(I2V_MODEL_ID)
    entry.ensure_loadable()
    if entry.internal_only and request.intent is not Intent.INTERNAL:
        raise RuntimeError(
            f"model {entry.id!r} is internal_only; request intent must be 'internal'"
        )
    art_store = store or ArtifactStore()
    policy = scheduler_for(entry.family)

    width, height = VIDEO_DEFAULT_DIMS[I2V_MODEL_ID]
    width = request.width or width
    height = request.height or height
    num_frames = frames_for_duration(
        duration_sec, fps, temporal_downsample=FAMILY_TEMPORAL_DOWNSAMPLE[I2V_MODEL_ID]
    )

    image, parent_sha = resolve_source_image(source, store=art_store)

    job_id = uuid.uuid4().hex
    seeds = request.seeds or [uuid.uuid4().int % (2**31)]

    from lab.core.gpu_lease import gpu_lease
    from lab.platform.gpu_probe import wait_for_gpu_free

    with gpu_lease(owner=f"diffusion:{entry.id}:i2v", wait_sec=gpu_wait_sec):
        if not wait_for_gpu_free(timeout_sec=gpu_wait_sec, respect_lease=False):
            raise RuntimeError("GPU did not free within timeout; diffusion yields (ADR-076)")
        pipe = _load_i2v_pipeline(entry, policy)
        shas = _run_i2v(
            pipe,
            entry,
            request,
            policy,
            seeds,
            image,
            width,
            height,
            num_frames,
            fps,
            store=art_store,
            run_ref=run_ref,
            cert_dir=cert_dir,
            parent_sha=parent_sha,
        )

    return GenerationResult(
        job_id=job_id,
        status=JobState.SUCCEEDED,
        model_id=entry.id,
        backend="diffusers_local",
        seeds=seeds,
        artifact_shas=shas,
    )


def _load_i2v_pipeline(entry: ModelEntry, policy: SchedulerPolicy) -> DiffusionPipeline:
    # pin_hf_cache() before `import diffusers` — see the identical note in
    # ``t2v._load_t2v_pipeline``: pinning after the import cannot move
    # huggingface_hub's already-frozen HF_HUB_CACHE, and silently routes loads at
    # the /data RAID0 symlink cache instead of the /home diffusion cache.
    from lab.diffusion.hf_env import pin_hf_cache

    pin_hf_cache()

    import diffusers  # pyright: ignore[reportMissingImports]
    import torch
    from lab.diffusion.accel import accel_for, apply_accel
    from lab.diffusion.schedulers import apply_scheduler

    pipe_cls = getattr(diffusers, I2V_PIPELINE_CLASS)
    dtype = torch.bfloat16  # pyright: ignore[reportPrivateImportUsage]
    _log.info("loading %s (%s, %s) rev=%s", entry.id, I2V_PIPELINE_CLASS, dtype, entry.revision)
    pipe = pipe_cls.from_pretrained(
        entry.path,
        torch_dtype=dtype,
        revision=entry.revision,
        use_safetensors=True,
    )
    # Wan's native UniPC (flow_shift=5.0) is kept by schedulers.py's `wan` policy
    # (scheduler_class=None sentinel), so this call is a deliberate no-op there.
    apply_scheduler(pipe, policy)
    applied = apply_accel(pipe, accel_for(entry.family))
    _log.info("accel applied to %s: %s", entry.id, applied)
    return pipe


def _run_i2v(
    pipe: DiffusionPipeline,
    entry: ModelEntry,
    request: GenerationRequest,
    policy: SchedulerPolicy,
    seeds: list[int],
    image: PILImage,
    width: int,
    height: int,
    num_frames: int,
    fps: int,
    *,
    store: ArtifactStore,
    run_ref: str | None,
    cert_dir: str | None,
    parent_sha: str | None,
) -> list[str]:
    import torch

    base_kwargs = request_to_i2v_kwargs(
        request, policy, width=width, height=height, num_frames=num_frames
    )
    accepted = set(inspect.signature(pipe.__call__).parameters)
    call_kwargs = {k: v for k, v in base_kwargs.items() if k in accepted}

    shas: list[str] = []
    for seed in seeds:
        generator = torch.Generator(device="cpu").manual_seed(int(seed))  # pyright: ignore[reportPrivateImportUsage]
        output = pipe(image=image, generator=generator, **call_kwargs)
        frames = output.frames[0]
        data, ext, method = frames_to_media(frames, fps)
        sha = persist_video(
            data,
            ext,
            store=store,
            generator_model=f"{entry.id}:i2v:{method}",
            prompt=request.prompt,
            width=width,
            height=height,
            duration_sec=num_frames / fps,
            run_ref=run_ref,
            cert_dir=cert_dir,
            edge_kind="i2v" if parent_sha else None,
            parent_sha=parent_sha,
        )
        if sha is not None:
            shas.append(sha)
    return shas
