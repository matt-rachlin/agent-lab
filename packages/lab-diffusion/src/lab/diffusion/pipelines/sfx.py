"""Sound-effects generation via Stable Audio Open 1.0 (plan §1.3, §4 Phase 5).

STATUS (2026-07-15): code + registry entry + revision pin are READY; the model
is **not yet downloaded** because ``stabilityai/stable-audio-open-1.0`` is a
gated repo (``gated: auto``) whose Stability AI Community License has not been
accepted by the account holding this box's HF token (a real 403 GatedRepoError
at the pinned SHA). Accepting a license is a human legal act and is never
automated; once accepted, the manifest entry pulls and this path runs unchanged.

This module was correct before it ever ran; the *checkpoint* was wrong. An
earlier note here claimed "Open Small ... is a diffusers-native integration" —
an inference drawn from the pipeline *class* existing, and false.
``stabilityai/stable-audio-open-small`` ships only ``model_config.json`` +
``model.safetensors`` (the **stable-audio-tools** layout, no ``model_index.json``
and no ``vae/``/``text_encoder/``/``transformer/`` subfolders), so
``from_pretrained`` cannot construct the pipeline from it — confirmed by a real
load attempt, not by reading a file list. Open Small is retired from the
registry rather than left as a trap; the native ``stable-audio-tools`` runtime
that *does* load it declares ``requires_python <3.11`` / ``torch==2.7.1`` vs this
venv's 3.12 / 2.9.1, so that route is infeasible here, not merely unpreferred.

**Open 1.0 is a different model from Open Small, and this module's knobs track
it** (see :class:`SfxParams`): 1.0 is NOT distilled — its tuned step count is
~100, where Small was tuned for near-real-time at ~8 — and it generates up to
47 s, where Small capped at 11 s. Carrying Small's numbers over would have been
the same class of error as the retired registry entry describing a model we do
not run.

:func:`_load_stable_audio_pipeline` still raises an explicit format diagnosis if
a non-diffusers repo is pointed at it again, rather than the misleading
"couldn't connect to huggingface.co" OSError diffusers surfaces by default.

Open 1.0's license is the Stability AI Community License: free under $1M/yr
company revenue, Enterprise above (audio-generation.md §b;
``models/stable-audio-open-1.0.yaml`` records ``commercial_ok: conditional``).
That is *not* ``internal_only`` — the model stays selectable at direct
``model_id``, but the effective terms are surfaced via a log line so a caller
sees the revenue gate rather than assuming full commercial clearance.

Heavy imports (torch, diffusers) live inside functions only, so importing this
module is safe in the torch-less gate venv (mypy/pyright/pytest).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from lab.diffusion.artifacts import ArtifactStore
from lab.diffusion.registry import ModelEntry, Registry, load_registry
from lab.diffusion.request import GenerationRequest, GenerationResult, Intent, JobState, Modality

__all__ = [
    "MAX_SECONDS",
    "MIN_SECONDS",
    "MODEL_ID",
    "SAMPLE_RATE_HZ",
    "SfxParams",
    "StableAudioAdapter",
    "generate_sfx",
]

_log = logging.getLogger("lab.diffusion.pipelines.sfx")

#: Registry id this recipe loads by default (``models/stable-audio-open-1.0.yaml``).
#: The retired ``stable-audio-open-small`` entry pointed at the
#: stable-audio-tools-format repo, which no diffusers pipeline can load — see
#: the module docstring.
MODEL_ID = "stable-audio-open-1.0"

#: Stable Audio Open 1.0's clip ceiling: 47 s of 44.1 kHz stereo (Stability's
#: published figure for 1.0). This is NOT Open Small's 11 s ceiling
#: (audio-generation.md §b) — that bound belonged to the retired checkpoint.
#: Unverified on-box: the repo's license gate is unaccepted, so no load has run.
MAX_SECONDS = 47.0
MIN_SECONDS = 1.0

#: Fallback sample rate (44.1 kHz stereo) used when the loaded pipeline's VAE
#: config doesn't expose one (e.g. a test double).
SAMPLE_RATE_HZ = 44_100


@dataclass(frozen=True, slots=True)
class SfxParams:
    """Stable-Audio-Open-1.0-specific generation knobs.

    Attributes:
        seconds: clip length, validated against ``[MIN_SECONDS, MAX_SECONDS]``.
        num_inference_steps: denoising steps. 100 is the tuned value for Open
            1.0 and matches ``StableAudioPipeline.__call__``'s own default.
            **Not 8**: that was Open Small's near-real-time distilled setting,
            and Open 1.0 is not a distilled checkpoint — running it at 8 steps
            would return under-denoised noise. The step count is a property of
            the checkpoint, not of the pipeline class.
    """

    seconds: float = 10.0
    num_inference_steps: int = 100

    def __post_init__(self) -> None:
        if not MIN_SECONDS <= self.seconds <= MAX_SECONDS:
            raise ValueError(
                f"seconds={self.seconds} outside Stable Audio Open 1.0's "
                f"supported [{MIN_SECONDS}, {MAX_SECONDS}]s range"
            )


class StableAudioAdapter(Protocol):
    """The narrow surface :func:`generate_sfx` calls on a loaded pipeline.

    ``diffusers.StableAudioPipeline.__call__`` satisfies this.
    """

    def __call__(self, **kwargs: Any) -> Any: ...


def _load_stable_audio_pipeline(
    path: str, *, revision: str | None = None, family: str = "stable-audio"
) -> StableAudioAdapter:
    """Lazy-load ``diffusers.StableAudioPipeline``, GPU-placed.

    Raises a clear :class:`ImportError` when diffusers is absent or too old to
    expose ``StableAudioPipeline``, and a clear :class:`RuntimeError` when the
    repo is not in diffusers format. Without that second branch diffusers
    surfaces a "We couldn't connect to 'https://huggingface.co'" OSError, which
    blames the network for what is really a repo-layout mismatch and sent an
    earlier pass looking in entirely the wrong place.

    ``from_pretrained`` does no device placement, so the
    :func:`_apply_accel_posture` call is what puts the weights on the card —
    see song.py's twin, where its absence silently ran the model on the CPU
    under a held GPU lease.
    """
    import torch

    try:
        import diffusers  # pyright: ignore[reportMissingImports]
    except ImportError as exc:
        raise ImportError(
            "Stable Audio requires diffusers>=0.32 with StableAudioPipeline "
            "support (verified present at 0.39.0 via .venv-diffusion import "
            "probe). Install the lab-diffusion [diffusion] extra into "
            ".venv-diffusion."
        ) from exc
    pipe_cls = getattr(diffusers, "StableAudioPipeline", None)
    if pipe_cls is None:
        raise ImportError(
            "the installed diffusers has no StableAudioPipeline attribute; "
            "upgrade the .venv-diffusion diffusers wheel."
        )
    from lab.diffusion.hf_env import pin_hf_cache

    pin_hf_cache()
    fp16 = torch.float16  # pyright: ignore[reportPrivateImportUsage]
    try:
        pipe = pipe_cls.from_pretrained(path, torch_dtype=fp16, revision=revision)
    except Exception as exc:
        # A missing model_index.json surfaces as TWO different exception types
        # depending on connectivity (both observed on-box 2026-07-15): offline
        # → OSError; online → huggingface_hub RemoteEntryNotFoundError (an
        # HfHubHTTPError, NOT an OSError). Key on the signature in the message
        # rather than on a type that only covers the offline half.
        if "model_index.json" not in str(exc):
            raise
        raise RuntimeError(_not_diffusers_format_msg(path, exc)) from exc
    _apply_accel_posture(pipe, family)
    return pipe  # type: ignore[no-any-return]


def _apply_accel_posture(pipe: Any, family: str) -> None:
    """Apply ``family``'s ADR-073 acceleration + offload posture in place.

    Delegates to the shared ladder in ``lab.diffusion.accel`` rather than a bare
    ``.to("cuda")`` (see song.py's twin). ``stable-audio`` is not in accel.py's
    policy map — that file belongs to another lane — so it resolves to the
    conservative ``offload="model"`` rung. Open 1.0 is small enough (~2.4 GB
    fp16) to sit fully resident, so the cpu-offload rung costs it a little
    per-call transfer latency; that is the right trade until someone measures it
    on-box and adds a family policy. Correctness first, then a measured rung.
    """
    from lab.diffusion.accel import accel_for, apply_accel

    applied = apply_accel(pipe, accel_for(family))
    _log.info("accel posture for family %s: %s", family, applied or ["none"])


def _not_diffusers_format_msg(path: str, exc: Exception) -> str:
    """Explain a ``model_index.json``-shaped load failure in repo-format terms."""
    return (
        f"repo {path!r} is not in diffusers format: no model_index.json, so "
        "StableAudioPipeline.from_pretrained cannot construct a pipeline from "
        "it. The registry's stable-audio-open-1.0 entry IS diffusers-native; "
        "the retired stable-audio-open-small repo ships the stable-audio-tools "
        "layout (model_config.json + model.safetensors) and loads only via "
        "stable-audio-tools, which declares requires_python <3.11 / torch==2.7.1 "
        "and so does not install into this Python 3.12 / torch 2.9.1 venv. "
        "This is a registry/manifest decision, not a code bug — see the module "
        f"docstring. Underlying error: {exc}"
    )


def _ensure_intent_allowed(entry: ModelEntry, intent: Intent) -> None:
    """ADR-074 rule 4 at direct-model-selection granularity (see song.py's twin)."""
    if entry.internal_only and intent is not Intent.INTERNAL:
        raise RuntimeError(
            f"model {entry.id!r} is internal_only; request intent must be "
            "'internal' (ADR-074 rule 4)"
        )


def _log_conditional_license(entry: ModelEntry) -> None:
    """Surface the registry's license fields when a model is conditionally commercial.

    Stable Audio Open 1.0 is not ``internal_only`` (it stays selectable) but its
    Stability Community License gates full commercial use on company revenue —
    this makes that gate visible at generation time rather than silent.
    """
    if entry.commercial_ok == "conditional":
        _log.info(
            "sfx model %s is conditionally commercial (license_id=%s): %s",
            entry.id,
            entry.license_id,
            entry.revenue_or_mau_gate,
        )


def _resolve_sample_rate(pipe: Any, default: int) -> int:
    """Read the pipeline's VAE sample rate if exposed, else ``default``."""
    try:
        return int(pipe.vae.config.sampling_rate)
    except AttributeError:
        return default


def generate_sfx(
    request: GenerationRequest,
    params: SfxParams | None = None,
    *,
    registry: Registry | None = None,
    store: ArtifactStore | None = None,
    run_ref: str | None = None,
    gpu_wait_sec: float = 600.0,
    cert_dir: str | None = None,
    pipeline: StableAudioAdapter | None = None,
) -> GenerationResult:
    """Generate a short SFX/loop clip via Stable Audio Open Small.

    ``request.prompt`` is the text description of the sound effect. Runs the
    shared safety → registry → GPU-lease → persist spine (plan §2.2).

    ``pipeline`` lets a caller — or a test — inject an already-loaded/mocked
    pipeline instead of loading the real weights.

    Never raises: every failure mode comes back as a ``JobState.FAILED``
    :class:`GenerationResult` with a human-readable ``error``.
    """
    job_id = uuid.uuid4().hex
    params = params or SfxParams()
    if request.modality is not Modality.AUDIO:
        _log.debug("request.modality=%s on an audio pipeline; proceeding", request.modality)

    try:
        from lab.diffusion import safety

        verdict = safety.check_prompt(
            request.prompt, consent_real_person=request.consent_real_person
        )
        if verdict.refused:
            return GenerationResult(
                job_id=job_id,
                status=JobState.FAILED,
                error=f"refused by safety: {verdict.category}",
            )

        reg = registry or load_registry()
        entry = reg.get(request.model_id or MODEL_ID)
        entry.ensure_loadable()
        _ensure_intent_allowed(entry, request.intent)
        _log_conditional_license(entry)

        art_store = store or ArtifactStore()
        seeds = request.seeds or [uuid.uuid4().int % (2**31)]

        from lab.core.gpu_lease import gpu_lease
        from lab.platform.gpu_probe import wait_for_gpu_free

        with gpu_lease(owner=f"diffusion:{entry.id}:sfx", wait_sec=gpu_wait_sec):
            if not wait_for_gpu_free(timeout_sec=gpu_wait_sec, respect_lease=False):
                raise RuntimeError("GPU did not free within timeout; diffusion yields (ADR-076)")
            pipe = pipeline or _load_stable_audio_pipeline(
                entry.path, revision=entry.revision, family=entry.family
            )
            shas = _run_sfx(
                pipe,
                request,
                params,
                seeds,
                store=art_store,
                generator_model=entry.id,
                run_ref=run_ref,
                cert_dir=cert_dir,
            )
    except Exception as exc:
        _log.exception("sfx generation %s failed", job_id)
        return GenerationResult(
            job_id=job_id, status=JobState.FAILED, error=f"{type(exc).__name__}: {exc}"
        )

    return GenerationResult(
        job_id=job_id,
        status=JobState.SUCCEEDED,
        model_id=entry.id,
        backend="diffusers-stable-audio",
        seeds=seeds,
        artifact_shas=shas,
    )


def _run_sfx(
    pipe: StableAudioAdapter,
    request: GenerationRequest,
    params: SfxParams,
    seeds: list[int],
    *,
    store: ArtifactStore,
    generator_model: str,
    run_ref: str | None,
    cert_dir: str | None,
) -> list[str]:
    import torch

    sample_rate = _resolve_sample_rate(pipe, SAMPLE_RATE_HZ)
    shas: list[str] = []
    for seed in seeds:
        generator = torch.Generator(device="cpu").manual_seed(int(seed))  # pyright: ignore[reportPrivateImportUsage]
        out = pipe(
            prompt=request.prompt,
            negative_prompt=request.negative_prompt,
            audio_end_in_s=params.seconds,
            num_inference_steps=params.num_inference_steps,
            generator=generator,
            output_type="np",
        )
        audio = out.audios[0]
        sha = _persist_audio(
            audio,
            sample_rate,
            store=store,
            generator_model=generator_model,
            prompt=request.prompt,
            run_ref=run_ref,
            cert_dir=cert_dir,
        )
        if sha is not None:
            shas.append(sha)
    return shas


# ---------------------------------------------------------------------------
# Shared audio-persistence helper — see song.py's twin for the rationale
# (mirrors _common.persist_image for audio; duplicated across the four
# file-disjoint audio pipelines rather than editing the shared _common.py this
# lane does not own; the DB-lineage insert is re-imported, not duplicated).
# ---------------------------------------------------------------------------
def _persist_audio(
    audio: Any,
    sample_rate: int,
    *,
    store: ArtifactStore,
    generator_model: str,
    prompt: str,
    run_ref: str | None = None,
    cert_dir: str | None = None,
    edge_kind: str | None = None,
    parent_sha: str | None = None,
) -> str | None:
    """Safety-scan, content-address, C2PA-sign, and row-record one audio clip."""
    from lab.diffusion import provenance, safety
    from lab.diffusion.pipelines._common import prompt_hash

    out_verdict = safety.check_output({"modality": "audio", "generator_model": generator_model})
    if out_verdict.refused:
        _log.warning("output refused by safety: %s", out_verdict.category)
        return None

    data, duration_s = _encode_wav(audio, sample_rate)
    record = store.store_bytes(
        data,
        "audio",
        "wav",
        duration=duration_s,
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
            from lab.diffusion.pipelines._common import _insert_lineage

            _insert_lineage(artifact_id, parent_sha, edge_kind)
    except Exception:
        _log.debug("gen_artifacts/lineage row skipped (DB unavailable)", exc_info=True)
    return record.sha256


def _encode_wav(audio: Any, sample_rate: int) -> tuple[bytes, float]:
    """PCM16 WAV-encode a float waveform array. Returns ``(wav_bytes, duration_s)``."""
    import io
    import wave

    import numpy as np

    arr = np.asarray(audio)
    if arr.ndim == 1:
        arr = arr[np.newaxis, :]
    if arr.shape[0] > arr.shape[-1]:
        arr = arr.T
    channels, n_samples = arr.shape
    clipped = np.clip(arr, -1.0, 1.0)
    pcm16 = (clipped * 32767.0).astype(np.int16)
    interleaved = np.ascontiguousarray(pcm16.T).reshape(-1)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_file:
        wav_file.setnchannels(channels)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(interleaved.tobytes())
    duration_s = n_samples / float(sample_rate)
    return buf.getvalue(), duration_s
