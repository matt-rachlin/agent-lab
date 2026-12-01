"""Default local backend: pure ``diffusers`` on the shared 12 GB card (ADR-073).

This is the DEFAULT substrate of the diffusion domain. It implements the
:class:`~lab.diffusion.backends.base.Backend` protocol against a lazily-loaded,
single-model-resident diffusers pipeline, under the full ADR-076 GPU discipline:

* **Lease-and-wait on every load** — acquires ``lab.core.gpu_lease`` and calls
  ``lab.platform.gpu_probe.wait_for_gpu_free()`` before touching CUDA; diffusion
  is a *yielding* tenant that queues behind the incumbent EXP campaign + XTTS.
* **Single-model-resident** — at most one pipeline in VRAM; a request for a
  different model unloads the resident one (releasing CUDA cache) before loading.
* **Seed-deterministic** — a per-seed ``torch.Generator`` (CPU device for
  cross-offload reproducibility) so a fixed seed → byte-identical latents.
* **Provenance + safety wired end-to-end** — every persisted image is
  ``safety.check_output``-scanned and ``provenance.sign_asset``-stamped, and lands
  in the content-addressed :class:`~lab.diffusion.artifacts.ArtifactStore` with a
  ``gen_artifacts`` row; the job's lifecycle is tracked in ``gen_jobs``.

The heavy imports (torch, diffusers) live **inside methods**, never at module
scope, so ``import lab.diffusion.backends.diffusers_local`` is safe in the
torch-less gate venv (the mypy/pyright/pytest gate). The runtime path only fires
in ``.venv-diffusion`` via ``worker.py`` (process-per-job, ADR-076 rule 4).

The Backend protocol is submit/poll/fetch. For a local blocking generator,
``submit`` runs the job inline (this process *is* the per-job process) and stashes
the terminal :class:`GenerationResult`; ``poll`` and ``fetch`` read it back. That
maps the async job-handle contract onto a synchronous local generator without the
caller knowing the difference (base.py §"async job handle").
"""

from __future__ import annotations

# ruff: noqa: E402, I001  # HF cache pin intentionally splits the import block.

from lab.diffusion.hf_env import pin_hf_cache

# This must precede every diffusers/transformers import, including imports added
# to this module in the future.  It is intentionally a module-start side effect.
pin_hf_cache()

import hashlib
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, LiteralString

from lab.diffusion.artifacts import ArtifactStore
from lab.diffusion.backends.base import JobHandle
from lab.diffusion.registry import ModelEntry, Registry, load_registry
from lab.diffusion.request import (
    GenerationRequest,
    GenerationResult,
    Intent,
    JobState,
    LoraSpec,
)
from lab.diffusion.schedulers import DEFAULT_STEPS, SchedulerPolicy, scheduler_for

if TYPE_CHECKING:  # pragma: no cover - typing only; never imported in the gate
    from diffusers import DiffusionPipeline  # pyright: ignore[reportMissingImports]

__all__ = ["DiffusersLocalBackend", "LicenseError", "request_to_pipe_kwargs"]

_log = logging.getLogger("lab.diffusion.backends.diffusers_local")

BACKEND_NAME = "diffusers_local"

#: family → diffusers pipeline class name. Verified against the INSTALLED
#: diffusers (0.39) API surface, not from memory (all four resolve on 0.39).
#: Extending this is a one-line addition when a new family onboards.
PIPELINE_CLASS: dict[str, str] = {
    "sdxl": "StableDiffusionXLPipeline",
    "sd15": "StableDiffusionPipeline",
    "z-image": "ZImagePipeline",
    "sana": "SanaSprintPipeline",
    "flux": "FluxPipeline",
}

#: family → torch dtype name. SDXL is an fp16 UNet; the 2025-26 flow-matching DiT
#: models (Flux, Sana, Z-Image) are bf16-native and Ampere does bf16.
_DTYPE_BY_FAMILY: dict[str, str] = {
    "sdxl": "float16",
    "sd15": "float16",
    "z-image": "bfloat16",
    "sana": "bfloat16",
    "flux": "bfloat16",
}

#: family → the diffusers *transformer* class used to load a single-file GGUF
#: quantization (ADR-074 rule 2 as amended 2026-07-15). A GGUF entry carries only
#: the quantized transformer; the rest of the pipeline (text encoders / VAE /
#: tokenizers / scheduler) comes from ``ModelEntry.base_repo``. Table-driven for
#: the same reason as :data:`PIPELINE_CLASS`: a new GGUF family is one line.
#: Verified against the installed diffusers 0.39 surface.
GGUF_TRANSFORMER_CLASS: dict[str, str] = {
    "flux": "FluxTransformer2DModel",
}

#: family → HF weights ``variant`` passed to ``from_pretrained``. SDXL ships an
#: fp16 variant (``*.fp16.safetensors``, ~7 GB vs the ~14 GB fp32 default), which
#: is what the diffusion cache holds — loading it requires ``variant="fp16"``
#: (``torch_dtype`` alone selects the *default* non-variant files). Families whose
#: repos have no variant are absent here and load the default weights (``None``).
_VARIANT_BY_FAMILY: dict[str, str] = {
    "sdxl": "fp16",
}

#: Cached-snapshot revision pins, keyed by HF repo path — mirrors
#: ``scripts/diffusion_download.py::PINNED_REVISIONS`` so a load without an
#: explicit ``ModelEntry.revision`` still pins to the verified snapshot rather
#: than floating (audit X-6). ``ModelEntry.revision`` wins when set.
PINNED_REVISIONS: dict[str, str] = {
    "Tongyi-MAI/Z-Image-Turbo": "f332072aa78be7aecdf3ee76d5c247082da564a6",
    "Efficient-Large-Model/Sana_Sprint_1.6B_1024px_diffusers": "b3c9ce6f29ad4161a00fa58a62e476b9c75ca934",
    "Efficient-Large-Model/Sana_Sprint_0.6B_1024px_diffusers": "a7d9fc31dd5c3f5e22dbfd78360777ceed56ae97",
    "stabilityai/stable-diffusion-xl-base-1.0": "462165984030d82259a11f4367a4eed129e94a7b",
    "city96/FLUX.1-dev-gguf": "3c60ac659f4b1f2ab3ca8bd4488272069b36a148",
    "black-forest-labs/FLUX.1-dev": "3de623fc3c33e44ffbe2bad470d0f45bccf2eb21",
}

#: Default VRAM reservation written to the lease companion key (MB). The image
#: core fits under ~10 GB with offload; this is the "spoken-for" hint a probe
#: reads before the model finishes loading.
DEFAULT_VRAM_RESERVATION_MB = 10_000

_PICKLE_WEIGHT_SUFFIXES = frozenset({".pt", ".pth", ".ckpt"})


class LicenseError(RuntimeError):
    """A requested model composition is forbidden for the declared intent."""


def request_to_pipe_kwargs(request: GenerationRequest, policy: SchedulerPolicy) -> dict[str, Any]:
    """Map a :class:`GenerationRequest` + scheduler policy → pipeline call kwargs.

    Pure + torch-less (unit-testable). Produces the *desired* kwargs; the backend
    filters them against the concrete pipeline's ``__call__`` signature at runtime
    so a guidance-distilled pipeline that does not accept ``negative_prompt`` /
    ``guidance_scale`` silently drops them rather than raising. Steps and guidance
    fall back to the family's policy defaults when the request pins none.
    """
    kwargs: dict[str, Any] = {
        "prompt": request.prompt,
        "num_inference_steps": request.steps or policy.default_steps or DEFAULT_STEPS,
        "guidance_scale": policy.default_guidance,
    }
    if request.negative_prompt:
        kwargs["negative_prompt"] = request.negative_prompt
    if request.width:
        kwargs["width"] = request.width
    if request.height:
        kwargs["height"] = request.height
    return kwargs


@dataclass(slots=True)
class _LoadedPipeline:
    """The single resident pipeline + the model id it was loaded for."""

    model_id: str
    pipe: Any  # a diffusers DiffusionPipeline (Any to stay torch-less at module scope)


@dataclass(slots=True)
class _SeedRun:
    """What one multi-seed generate loop produced, per seed + compacted.

    ``per_seed_shas`` / ``per_seed_seconds`` are index-aligned with the requested
    seeds; ``shas`` is the compacted artifact list the result contract has always
    carried (a safety-dropped image contributes to neither ``shas`` nor a non-None
    ``per_seed_shas`` entry).
    """

    shas: list[str] = field(default_factory=list)
    per_seed_shas: list[str | None] = field(default_factory=list)
    per_seed_seconds: list[float] = field(default_factory=list)


@dataclass(slots=True)
class _JobEntry:
    handle: JobHandle
    result: GenerationResult | None = None


@dataclass(slots=True)
class _JobLedger:
    """Best-effort ``gen_jobs`` row lifecycle (insert → running → terminal).

    Degrades gracefully: any DB failure (no Postgres, scoped-cred denial) is
    logged and swallowed so a generation still produces its image. The row id is
    ``None`` when the insert did not land, and later updates become no-ops.
    """

    row_id: int | None = None

    def insert(self, request: GenerationRequest, model_id: str | None, seed: int | None) -> None:
        import json

        try:
            from lab.core.pg_pool import pg_connection

            with pg_connection() as conn, conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO gen_jobs (request_json, backend, model_id, seed, status) "
                    "VALUES (%s, %s, %s, %s, 'queued') RETURNING id",
                    (
                        json.dumps(request.model_dump(mode="json")),
                        BACKEND_NAME,
                        model_id,
                        seed,
                    ),
                )
                row = cur.fetchone()
                conn.commit()
            self.row_id = int(row[0]) if row else None
        except Exception:  # DB optional — never block generation on the ledger
            _log.debug("gen_jobs insert skipped (DB unavailable)", exc_info=True)

    def mark_running(self) -> None:
        self._update("UPDATE gen_jobs SET status='running', started_at=now() WHERE id=%s", ())

    def mark_succeeded(self, gpu_lease_held_ms: int) -> None:
        self._update(
            "UPDATE gen_jobs SET status='succeeded', finished_at=now(), "
            "gpu_lease_held_ms=%s WHERE id=%s",
            (gpu_lease_held_ms,),
        )

    def mark_failed(self, error: str, gpu_lease_held_ms: int | None) -> None:
        self._update(
            "UPDATE gen_jobs SET status='failed', finished_at=now(), "
            "error=%s, gpu_lease_held_ms=%s WHERE id=%s",
            (error[:2000], gpu_lease_held_ms),
        )

    def _update(self, sql: LiteralString, args: tuple[Any, ...]) -> None:
        if self.row_id is None:
            return
        try:
            from lab.core.pg_pool import pg_connection

            with pg_connection() as conn, conn.cursor() as cur:
                cur.execute(sql, (*args, self.row_id))
                conn.commit()
        except Exception:
            _log.debug("gen_jobs update skipped (DB unavailable)", exc_info=True)


class DiffusersLocalBackend:
    """Default diffusers backend — single-model-resident, lease-disciplined."""

    def __init__(
        self,
        *,
        registry: Registry | None = None,
        store: ArtifactStore | None = None,
        cert_dir: str | None = None,
        gpu_wait_sec: float = 600.0,
        vram_threshold_mb: int = 2000,
        run_ref: str | None = None,
    ) -> None:
        self._registry = registry or load_registry()
        self._store = store or ArtifactStore()
        self._cert_dir = cert_dir
        self._gpu_wait_sec = gpu_wait_sec
        self._vram_threshold_mb = vram_threshold_mb
        self._run_ref = run_ref
        self._loaded: _LoadedPipeline | None = None
        self._jobs: dict[str, _JobEntry] = {}

    @property
    def name(self) -> str:
        return BACKEND_NAME

    # ── Backend protocol ─────────────────────────────────────────────────────
    def submit(
        self,
        request: GenerationRequest,
        *,
        progress: Callable[[int, int], None] | None = None,
    ) -> JobHandle:
        """Run ``request`` inline (this is the per-job process) and stash the result.

        Returns a terminal :class:`JobHandle`. The heavy work — model resolution,
        lease acquisition, load, generate, persist+sign — happens here; ``poll`` /
        ``fetch`` just read back what this call produced. ``progress(done, total)``
        is an optional callback fired after each seed is persisted, so a caller
        (worker.py) can drive a labjobs bar without splitting a multi-seed job.
        """
        job_id = uuid.uuid4().hex
        handle = JobHandle(job_id=job_id, backend=BACKEND_NAME, status=JobState.QUEUED)
        self._jobs[job_id] = _JobEntry(handle=handle)
        try:
            result = self._run(request, job_id, progress=progress)
            handle.status = result.status
        except Exception as exc:  # keep the handle terminal + carry the error
            _log.exception("diffusers_local job %s failed", job_id)
            result = GenerationResult(
                job_id=job_id,
                status=JobState.FAILED,
                backend=BACKEND_NAME,
                error=f"{type(exc).__name__}: {exc}",
            )
            handle.status = JobState.FAILED
        self._jobs[job_id].result = result
        return handle

    def poll(self, handle: JobHandle) -> JobHandle:
        entry = self._jobs.get(handle.job_id)
        if entry is None:
            return handle
        return entry.handle

    def fetch(self, handle: JobHandle) -> GenerationResult:
        entry = self._jobs.get(handle.job_id)
        if entry is None or entry.result is None:
            raise RuntimeError(f"job {handle.job_id!r} is not terminal / unknown to this backend")
        return entry.result

    # ── model resolution ─────────────────────────────────────────────────────
    def _resolve_entry(self, request: GenerationRequest) -> ModelEntry:
        """Pick + license-gate the registry entry for a request (ADR-074)."""
        modality = request.modality.value
        candidates = [
            entry
            for entry in self._registry.all()
            if entry.modality == modality and entry.base_model is None
        ]
        if request.model_id is not None:
            matching = [entry for entry in candidates if entry.id == request.model_id]
            if not matching:
                raise RuntimeError(f"No {modality} model available for this request")
            entry = matching[0]
        else:
            selectable_ids = {entry.id for entry in self._registry.agent_selectable(request.intent)}
            pool = [entry for entry in candidates if entry.id in selectable_ids]
            if not pool:
                raise RuntimeError(f"No {modality} model available for this request")
            entry = pool[0]
        self._ensure_entry_loadable(entry)  # safetensors-only + provenance gate
        # Intent gate: an internal-only model needs an explicit internal intent.
        if entry.internal_only and request.intent is not Intent.INTERNAL:
            raise RuntimeError(
                f"model {entry.id!r} is internal_only; request intent must be 'internal'"
            )
        return entry

    def _revision_for(self, entry: ModelEntry) -> str:
        revision = entry.revision or PINNED_REVISIONS.get(entry.path)
        if revision:
            return revision
        local_path = Path(entry.path)
        if local_path.is_file():
            return _sha256_file(local_path)
        raise RuntimeError(
            f"model {entry.id!r} has no pinned revision; refusing an unpinned weight load"
        )

    def _ensure_entry_loadable(self, entry: ModelEntry) -> None:
        """Apply registry gates after resolving the backend's immutable pin."""
        if entry.revision:
            entry.ensure_loadable()
            return
        revision = self._revision_for(entry)
        # Hub revisions are 40-character commit SHAs.  A local safetensors file
        # is instead pinned by its 64-character SHA-256; use its first 40 hex
        # characters only to exercise the shared registry's revision-shape gate.
        guarded_revision = revision if len(revision) == 40 else revision[:40]
        entry.model_copy(update={"revision": guarded_revision}).ensure_loadable()

    def _resolve_lora_entries(
        self, request: GenerationRequest, base: ModelEntry
    ) -> list[tuple[LoraSpec, ModelEntry]]:
        """Resolve, validate, and license-gate every requested LoRA."""
        resolved: list[tuple[LoraSpec, ModelEntry]] = []
        for spec in request.loras:
            entry = self._registry.get(spec.registry_id)
            if entry.base_model is None:
                raise RuntimeError(f"registry entry {entry.id!r} is not a LoRA derivative")
            if entry.base_model != base.id:
                raise RuntimeError(
                    f"LoRA {entry.id!r} targets base {entry.base_model!r}, not {base.id!r}"
                )
            if entry.modality != request.modality.value:
                raise RuntimeError(
                    f"LoRA {entry.id!r} has modality {entry.modality!r}, not "
                    f"{request.modality.value!r}"
                )
            effective = self._registry.resolve_effective_license(entry.id)
            if request.intent is Intent.COMMERCIAL and effective.commercial_ok is not True:
                raise LicenseError(
                    f"LoRA {entry.id!r} is non-commercial under its effective "
                    f"{effective.license_id!r} license and cannot be used for commercial intent"
                )
            self._ensure_entry_loadable(entry)
            _ensure_safetensors_lora(entry)
            resolved.append((spec, entry))
        return resolved

    # ── the run (heavy path; torch/diffusers imported here) ──────────────────
    def _run(
        self,
        request: GenerationRequest,
        job_id: str,
        *,
        progress: Callable[[int, int], None] | None = None,
    ) -> GenerationResult:
        from lab.diffusion import safety

        # Prompt-stage safety gate (illegal-content floor, ADR-075).
        verdict = safety.check_prompt(
            request.prompt, consent_real_person=request.consent_real_person
        )
        if verdict.refused:
            return GenerationResult(
                job_id=job_id,
                status=JobState.FAILED,
                backend=BACKEND_NAME,
                error=f"refused by safety: {verdict.category}",
            )

        entry = self._resolve_entry(request)
        seeds = request.seeds or [_default_seed()]
        ledger = _JobLedger()
        ledger.insert(request, entry.id, seeds[0] if seeds else None)

        from lab.core.gpu_lease import gpu_lease
        from lab.platform.gpu_probe import wait_for_gpu_free

        t_lease0 = time.monotonic()
        try:
            with gpu_lease(
                owner=f"diffusion:{entry.id}",
                vram_threshold_mb=DEFAULT_VRAM_RESERVATION_MB,
                wait_sec=self._gpu_wait_sec,
            ):
                if not wait_for_gpu_free(
                    threshold_mb=self._vram_threshold_mb,
                    timeout_sec=self._gpu_wait_sec,
                    # We already hold the authoritative lease here — respecting
                    # it would deadlock on ourselves (found 2026-07-15: smoke
                    # waited out its own lease). Only wait for VRAM to drain.
                    respect_lease=False,
                ):
                    raise RuntimeError(
                        "GPU did not free within timeout; diffusion yields (ADR-076)"
                    )
                ledger.mark_running()
                pipe, policy = self._ensure_pipeline(entry)
                adapter_names = self._load_loras(pipe, entry, request)
                try:
                    seed_run = self._generate_all(
                        pipe, entry, policy, request, seeds, safety, progress
                    )
                finally:
                    if adapter_names:
                        self._unload_loras(pipe)
            held_ms = int((time.monotonic() - t_lease0) * 1000)
            ledger.mark_succeeded(held_ms)
            return GenerationResult(
                job_id=job_id,
                status=JobState.SUCCEEDED,
                model_id=entry.id,
                backend=BACKEND_NAME,
                seeds=seeds,
                artifact_shas=seed_run.shas,
                per_seed_shas=seed_run.per_seed_shas,
                per_seed_seconds=seed_run.per_seed_seconds,
                gpu_lease_held_ms=held_ms,
            )
        except Exception as exc:
            held = int((time.monotonic() - t_lease0) * 1000)
            ledger.mark_failed(str(exc), held)
            raise

    def _ensure_pipeline(self, entry: ModelEntry) -> tuple[DiffusionPipeline, SchedulerPolicy]:
        """Return the resident pipeline for ``entry``, loading (+unloading) as needed.

        Single-model-resident (ADR-076 rule 2): a request for a different model
        unloads the resident pipeline and clears the CUDA cache before loading.
        """
        policy = scheduler_for(entry.family)
        if self._loaded is not None and self._loaded.model_id == entry.id:
            return self._loaded.pipe, policy
        self._unload()
        pipe = self._load_pipeline(entry, policy)
        self._loaded = _LoadedPipeline(model_id=entry.id, pipe=pipe)
        return pipe, policy

    def _load_pipeline(self, entry: ModelEntry, policy: SchedulerPolicy) -> DiffusionPipeline:
        _assert_capped_model_load(f"model {entry.id!r}")
        import diffusers  # pyright: ignore[reportMissingImports]
        import torch
        from lab.diffusion.accel import accel_for, apply_accel
        from lab.diffusion.schedulers import apply_scheduler

        cls_name = PIPELINE_CLASS.get(entry.family)
        if cls_name is None:
            raise RuntimeError(f"no diffusers pipeline mapping for family {entry.family!r}")
        if entry.family == "flux" and "int4" in entry.quant.lower():
            raise RuntimeError(
                f"model {entry.id!r}: FLUX nunchaku INT4 requires the nunchaku runtime, "
                "which has NO installable wheel for this box (sm_86 / py3.12 / torch 2.9 — "
                "nothing on PyPI, no release assets on nunchaku-tech/nunchaku or "
                "mit-han-lab/nunchaku; checked 2026-07-15). The weights are cached but "
                "unloadable. Use 'flux1-dev-gguf-q5' — the runnable FLUX arm (GGUF Q5_K_S, "
                "a DIFFERENT quantization, not a like-for-like INT4 substitute; see "
                "docs/exp/EXP-080-local-t2i-baseline.md §deviation)."
            )
        pipe_cls = getattr(diffusers, cls_name)
        dtype = getattr(torch, _DTYPE_BY_FAMILY.get(entry.family, "float16"))

        if entry.format == "gguf":
            pipe = self._load_gguf_pipeline(entry, pipe_cls, dtype)
        else:
            _log.info(
                "loading %s (%s, %s) rev=%s", entry.id, cls_name, dtype, self._revision_for(entry)
            )
            pipe = pipe_cls.from_pretrained(
                entry.path,
                torch_dtype=dtype,
                revision=self._revision_for(entry),
                use_safetensors=True,
                variant=_VARIANT_BY_FAMILY.get(entry.family),
            )
        apply_scheduler(pipe, policy)
        applied = apply_accel(pipe, accel_for(entry.family))
        _log.info("accel applied to %s: %s", entry.id, applied)
        return pipe

    def _load_loras(
        self, pipe: DiffusionPipeline, base: ModelEntry, request: GenerationRequest
    ) -> list[str]:
        """Load and activate request adapters, leaving cleanup to the caller."""
        resolved = self._resolve_lora_entries(request, base)
        if not resolved:
            return []
        _assert_capped_model_load("LoRA adapter")
        names: list[str] = []
        weights: list[float] = []
        try:
            for index, (spec, entry) in enumerate(resolved):
                revision = self._revision_for(entry)
                name = f"lab_lora_{index}"
                kwargs: dict[str, Any] = {
                    "adapter_name": name,
                    "revision": revision,
                    "use_safetensors": True,
                }
                if entry.single_file:
                    kwargs["weight_name"] = entry.single_file
                pipe.load_lora_weights(entry.path, **kwargs)
                names.append(name)
                weights.append(spec.weight)
            pipe.set_adapters(names, adapter_weights=weights)
            return names
        except Exception:
            if names:
                self._unload_loras(pipe)
            raise

    @staticmethod
    def _unload_loras(pipe: DiffusionPipeline) -> None:
        """Remove PEFT layers so the resident pipeline is a clean base again."""
        pipe.unload_lora_weights()

    def _load_gguf_pipeline(
        self, entry: ModelEntry, pipe_cls: Any, dtype: Any
    ) -> DiffusionPipeline:
        """Load a single-file GGUF transformer + its base pipeline (ADR-074 §amendment).

        Two-step, because a GGUF entry is only the *transformer*: dequantize-on-the-fly
        load the named ``.gguf`` via ``from_single_file`` + ``GGUFQuantizationConfig``,
        then build the family pipeline from ``base_repo`` with that transformer
        injected — the text encoders / VAE / tokenizers / scheduler come from the
        base repo, which passing ``transformer=`` tells diffusers not to fetch.

        Both repos are pinned independently (``revision`` / ``base_revision``), and
        the GGUF is resolved to a concrete cached file with ``hf_hub_download`` so the
        pin is explicit rather than a hub URL diffusers resolves on its own.

        The 12 GB fit is the caller's ``accel_for(family)`` posture, not a special
        case here: FLUX Q5 (~8.3 GB) + T5-XXL (~9.5 GB) cannot co-reside, so the flux
        policy's ``offload="group"`` (leaf-level + stream prefetch) streams layer
        groups and keeps peak VRAM to a few layers + activations.
        """
        import diffusers  # pyright: ignore[reportMissingImports]
        from huggingface_hub import hf_hub_download

        if not entry.gguf_file:  # unreachable: the registry validator requires it
            raise RuntimeError(f"model {entry.id!r}: format 'gguf' without gguf_file")
        if not entry.base_repo:
            raise RuntimeError(
                f"model {entry.id!r}: a GGUF transformer needs base_repo for its text "
                "encoders / VAE / tokenizers (the .gguf carries none of them)"
            )
        tf_cls_name = GGUF_TRANSFORMER_CLASS.get(entry.family)
        if tf_cls_name is None:
            raise RuntimeError(f"no GGUF transformer mapping for family {entry.family!r}")

        gguf_path = hf_hub_download(
            repo_id=entry.path,
            filename=entry.gguf_file,
            revision=self._revision_for(entry),
        )
        base_revision = entry.base_revision or PINNED_REVISIONS.get(entry.base_repo)
        if not base_revision:
            raise RuntimeError(
                f"model {entry.id!r} has no pinned base_revision for {entry.base_repo!r}"
            )
        _log.info(
            "loading %s GGUF %s (%s) rev=%s + base %s rev=%s",
            entry.id,
            entry.gguf_file,
            tf_cls_name,
            self._revision_for(entry),
            entry.base_repo,
            base_revision,
        )

        tf_cls = getattr(diffusers, tf_cls_name)
        transformer = tf_cls.from_single_file(
            gguf_path,
            quantization_config=diffusers.GGUFQuantizationConfig(compute_dtype=dtype),
            torch_dtype=dtype,
            config=entry.base_repo,
            subfolder="transformer",
            revision=base_revision,
        )
        return pipe_cls.from_pretrained(
            entry.base_repo,
            transformer=transformer,
            torch_dtype=dtype,
            revision=base_revision,
        )

    def _generate_all(
        self,
        pipe: DiffusionPipeline,
        entry: ModelEntry,
        policy: SchedulerPolicy,
        request: GenerationRequest,
        seeds: list[int],
        safety: Any,
        progress: Callable[[int, int], None] | None = None,
    ) -> _SeedRun:
        import inspect

        import torch

        base_kwargs = request_to_pipe_kwargs(request, policy)
        # Filter to what this pipeline's __call__ actually accepts.
        accepted = set(inspect.signature(pipe.__call__).parameters)
        call_kwargs = {k: v for k, v in base_kwargs.items() if k in accepted}

        run = _SeedRun()
        total = len(seeds)
        for i, seed in enumerate(seeds):
            # CPU generator for cross-offload reproducibility (fixed seed →
            # byte-identical latents), per the diffusers reproducibility guide.
            generator = torch.Generator(device="cpu").manual_seed(int(seed))  # pyright: ignore[reportPrivateImportUsage]
            # Per-seed wall-clock. The model is already resident by the time the
            # loop starts (``_ensure_pipeline`` ran under the lease), so this
            # measures generate+persist with the one-time load EXCLUDED — the
            # load-excluded per-image cost a batched caller reports alongside
            # the amortized wall/N.
            t_seed0 = time.monotonic()
            image = pipe(generator=generator, **call_kwargs).images[0]
            sha = self._persist_image(image, entry, request)
            run.per_seed_seconds.append(round(time.monotonic() - t_seed0, 3))
            # ``per_seed_shas`` stays index-aligned with ``seeds`` (None where the
            # safety gate dropped the image); ``shas`` is the compacted list.
            run.per_seed_shas.append(sha)
            if sha is not None:
                run.shas.append(sha)
            if progress is not None:
                progress(i + 1, total)
        return run

    def _persist_image(
        self,
        image: Any,  # a PIL.Image.Image
        entry: ModelEntry,
        request: GenerationRequest,
    ) -> str | None:
        """Safety-scan → content-address store → C2PA sign → gen_artifacts row.

        Delegates to the shared :func:`lab.diffusion.pipelines._common.persist_image`
        so the backend and every pipeline recipe use one persist path.
        """
        from lab.diffusion.pipelines._common import persist_image

        return persist_image(
            image,
            store=self._store,
            generator_model=entry.id,
            prompt=request.prompt,
            run_ref=self._run_ref,
            cert_dir=self._cert_dir,
        )

    # ── residency management ─────────────────────────────────────────────────
    def _unload(self) -> None:
        if self._loaded is None:
            return
        _log.info("unloading resident pipeline %s", self._loaded.model_id)
        self._loaded = None
        try:
            import gc

            import torch

            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:  # pragma: no cover - torch-less path never reaches here
            _log.debug("cuda cache clear skipped", exc_info=True)

    def close(self) -> None:
        """Release the resident pipeline (call at process exit / between jobs)."""
        self._unload()


def _default_seed() -> int:
    """A non-negative random seed when a request pins none."""
    return uuid.uuid4().int % (2**31)


def _ensure_safetensors_lora(entry: ModelEntry) -> None:
    """Refuse pickle checkpoints and any adapter not forced through safetensors."""
    candidate = entry.single_file or entry.path
    suffix = Path(candidate).suffix.lower()
    if suffix in _PICKLE_WEIGHT_SUFFIXES:
        raise RuntimeError(f"LoRA {entry.id!r} uses refused pickle checkpoint suffix {suffix!r}")
    if entry.format != "safetensors" or (suffix and suffix != ".safetensors"):
        raise RuntimeError(f"LoRA {entry.id!r} must load only .safetensors weights")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _assert_capped_model_load(role: str) -> None:
    """Refuse in-process loads outside the required systemd memory scope."""
    from lab.diffusion.launch import assert_memory_capped

    # ONE guard, ONE implementation. assert_memory_capped walks the cgroup chain
    # for a finite memory.max AND honours LAB_DIFFUSION_ALLOW_UNCAPPED, which the
    # root conftest sets so mocked unit tests can exercise the load path. An
    # inline re-check lived here (2026-07-15) that duplicated the walk WITHOUT
    # the escape hatch, so it refused every test regardless of the override —
    # and additionally required MemorySwapMax=0, which assert_memory_capped does
    # not, making the two guards disagree about what "capped" means.
    assert_memory_capped(role=role)
