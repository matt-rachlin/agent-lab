"""Controllable text-to-image via SDXL ControlNet-Union (plan §1.1, §2.2).

One ControlNet-Union-Promax model covers 12 conditions (canny, depth, pose, …).
This recipe loads ``StableDiffusionXLControlNetUnionPipeline`` + ``ControlNetUnionModel``
under the ADR-076 GPU discipline (lease + wait-for-free), runs the conditioned
generation, and persists through the shared safety→store→provenance path.

Heavy imports live inside :func:`controlled_text_to_image`; the module imports
clean in the torch-less gate. The control-union index mapping
(:data:`CONTROL_UNION_INDEX`) is pure data and unit-testable.
"""

from __future__ import annotations

import logging
from typing import Any

from lab.diffusion.artifacts import ArtifactStore
from lab.diffusion.registry import Registry, load_registry
from lab.diffusion.request import GenerationRequest, GenerationResult, JobState
from lab.diffusion.schedulers import DEFAULT_STEPS, scheduler_for

__all__ = [
    "CONTROL_UNION_INDEX",
    "control_union_index",
    "controlled_text_to_image",
    "preprocess_control_images",
]

_log = logging.getLogger("lab.diffusion.pipelines.controlled_t2i")

#: ControlNet-Union-Promax condition → control-type index (the union model's
#: ``control_type`` one-hot). From the promax model card's condition ordering.
CONTROL_UNION_INDEX: dict[str, int] = {
    "openpose": 0,
    "pose": 0,
    "depth": 1,
    "hed": 2,
    "pidi": 2,
    "scribble": 2,
    "canny": 3,
    "lineart": 3,
    "anime": 3,
    "normal": 4,
    "segment": 5,
    "seg": 5,
    "tile": 6,
    "repaint": 7,
    "inpaint": 7,
}

#: Registry id of the ControlNet-Union model (the loaded control weights).
CONTROLNET_UNION_MODEL = "brad-twinkl/controlnet-union-sdxl-1.0-promax"
CONTROLNET_UNION_REVISION = "811781bc9f43d0471d806551de923eeecdf14068"

_PREPROCESS_KIND: dict[str, str] = {
    "pose": "openpose",
    "seg": "segment",
    "inpaint": "repaint",
}


def control_union_index(kind: str) -> int:
    """Map a control-signal ``kind`` to the union model's control-type index.

    Raises ``KeyError`` for an unknown condition — a caller must use one of the
    supported ControlNet-Union conditions.
    """
    return CONTROL_UNION_INDEX[kind.strip().lower()]


def controlled_text_to_image(
    request: GenerationRequest,
    *,
    base_model_id: str = "sdxl-base",
    controlnet_repo: str = CONTROLNET_UNION_MODEL,
    controlnet_revision: str = CONTROLNET_UNION_REVISION,
    registry: Registry | None = None,
    store: ArtifactStore | None = None,
    run_ref: str | None = None,
    gpu_wait_sec: float = 600.0,
    cert_dir: str | None = None,
) -> GenerationResult:
    """Generate an SDXL image conditioned on ``request.control_signals``.

    Each :class:`ControlSignal` in the request supplies a control image + kind
    (mapped to the union control-type index) + weight. Runs under the lab GPU
    lease; persists through the shared safety/store/provenance path.
    """
    if not request.control_signals:
        raise ValueError("controlled_text_to_image requires at least one control_signal")

    reg = registry or load_registry()
    entry = reg.get(base_model_id)
    entry.ensure_loadable()
    art_store = store or ArtifactStore()
    policy = scheduler_for(entry.family)

    import uuid

    from lab.core.gpu_lease import gpu_lease
    from lab.platform.gpu_probe import wait_for_gpu_free

    job_id = uuid.uuid4().hex
    seeds = request.seeds or [uuid.uuid4().int % (2**31)]

    with gpu_lease(owner=f"diffusion:{entry.id}:control", wait_sec=gpu_wait_sec):
        # respect_lease=False: we already hold the authoritative lease here, so
        # respecting it would wait out our own lease (self-deadlock, 2026-07-15).
        if not wait_for_gpu_free(
            threshold_mb=3000,
            timeout_sec=gpu_wait_sec,
            respect_lease=False,
        ):
            raise RuntimeError("GPU did not free within timeout; diffusion yields (ADR-076)")
        pipe, control_images, control_modes, control_scales = _build_controlnet_pipeline(
            entry.path,
            controlnet_repo,
            request,
            policy,
            controlnet_revision=controlnet_revision,
        )
        shas = _run_controlled(
            pipe,
            request,
            policy,
            seeds,
            control_images,
            control_modes,
            control_scales,
            store=art_store,
            generator_model=entry.id,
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


def _build_controlnet_pipeline(
    base_path: str,
    controlnet_repo: str,
    request: GenerationRequest,
    policy: Any,
    *,
    controlnet_revision: str = CONTROLNET_UNION_REVISION,
) -> tuple[Any, list[Any], list[int], list[float]]:
    from lab.diffusion.hf_env import pin_hf_cache
    from lab.diffusion.launch import assert_memory_capped

    assert_memory_capped(role="lab.diffusion.pipelines.controlled_t2i")
    pin_hf_cache()
    control_images = preprocess_control_images(request)

    import diffusers  # pyright: ignore[reportMissingImports]
    import torch
    from lab.diffusion.accel import accel_for, apply_accel
    from lab.diffusion.backends.diffusers_local import PINNED_REVISIONS
    from lab.diffusion.schedulers import apply_scheduler

    base_revision = PINNED_REVISIONS.get(str(base_path))
    if not base_revision:
        raise ValueError(f"no immutable revision pin registered for base model {base_path!r}")
    if not controlnet_revision:
        raise ValueError(f"no immutable revision pin supplied for ControlNet {controlnet_repo!r}")
    fp16 = torch.float16  # pyright: ignore[reportPrivateImportUsage]
    controlnet = diffusers.ControlNetUnionModel.from_pretrained(
        controlnet_repo,
        torch_dtype=fp16,
        revision=controlnet_revision,
        use_safetensors=True,
    )
    pipe = diffusers.StableDiffusionXLControlNetUnionPipeline.from_pretrained(
        base_path,
        controlnet=controlnet,
        torch_dtype=fp16,
        use_safetensors=True,
        variant="fp16",
        revision=base_revision,
    )
    apply_scheduler(pipe, policy)
    apply_accel(pipe, accel_for("sdxl"))

    control_modes = [control_union_index(cs.kind) for cs in request.control_signals]
    control_scales = [cs.weight for cs in request.control_signals]
    return pipe, control_images, control_modes, control_scales


def preprocess_control_images(request: GenerationRequest) -> list[Any]:
    """Open and preprocess all request controls in-band for ControlNet-Union."""
    from lab.vision.control import preprocess
    from PIL import Image

    images: list[Any] = []
    for signal in request.control_signals:
        with Image.open(signal.path) as opened:
            # Copy before the context closes the backing file.
            source = opened.copy()
        kind = signal.kind.strip().lower()
        images.append(preprocess(source, _PREPROCESS_KIND.get(kind, kind)))
    return images


def _run_controlled(
    pipe: Any,
    request: GenerationRequest,
    policy: Any,
    seeds: list[int],
    control_images: list[Any],
    control_modes: list[int],
    control_scales: list[float],
    *,
    store: ArtifactStore,
    generator_model: str,
    run_ref: str | None,
    cert_dir: str | None,
) -> list[str]:
    import torch
    from lab.diffusion.pipelines._common import persist_image

    shas: list[str] = []
    for seed in seeds:
        generator = torch.Generator(device="cpu").manual_seed(int(seed))  # pyright: ignore[reportPrivateImportUsage]
        image = pipe(
            prompt=request.prompt,
            negative_prompt=request.negative_prompt,
            control_image=control_images,
            control_mode=control_modes,
            controlnet_conditioning_scale=control_scales,
            num_inference_steps=request.steps or policy.default_steps or DEFAULT_STEPS,
            guidance_scale=policy.default_guidance,
            width=request.width,
            height=request.height,
            generator=generator,
        ).images[0]
        sha = persist_image(
            image,
            store=store,
            generator_model=generator_model,
            prompt=request.prompt,
            run_ref=run_ref,
            cert_dir=cert_dir,
        )
        if sha is not None:
            shas.append(sha)
    return shas
