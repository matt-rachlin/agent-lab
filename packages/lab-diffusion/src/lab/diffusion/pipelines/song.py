"""Full-song generation via ACE-Step v1.5 XL Turbo (plan §1.3 ADOPT-NOW, §4 Phase 5).

STATUS (2026-07-15): RUNNABLE — verified end-to-end on-box (a real 30 s stereo
instrumental on disk, not a mocked path).

This module was correct before it ever ran; the *checkpoint* was wrong. The
history is worth keeping because the failure mode is subtle: an earlier note
claimed v1.5 "ships as a first-class diffusers.AceStepPipeline ... verified via
a direct import probe". The probe only proved the *class* exists, which does not
imply the *pinned repo* loads into it — and it did not.
``ACE-Step/acestep-v15-sft`` declares ``library_name: transformers`` and ships
``config.json`` + ``auto_map`` custom code with **no** ``model_index.json``, so
``from_pretrained`` could never assemble a pipeline from it. The fix was a
registry/manifest change (a diffusers-format repo), not a code change.

The SFT checkpoint is **refused on policy**, not merely unused: loading it needs
transformers ``trust_remote_code=True``, which executes arbitrary code from the
repo at load — the same RCE class ADR-074 rule 2 refuses pickle weights for.
Refusing pickle while allowing remote code would make that gate theater.

Two consequences of the swap that this module encodes:

* the pinned repo is the **XL** build (4 B DiT / 5.54 B pipeline) — every
  diffusers-format v1.5 repo is — so ``models/ace-step-v1.5-xl-turbo.yaml``
  carries measured ``params``/``vram_class`` rather than the retired entry's
  inherited ``1.7B`` / ``fp16-4gb``, which described a model we do not run.
* it is a **turbo/distilled** checkpoint, so the 8-step default below is the
  tuned value (and matches ``AceStepPipeline.__call__``'s own default), not an
  arbitrary low number.

:func:`_load_ace_step_pipeline` still raises an explicit format diagnosis if a
non-diffusers repo is ever pointed at it again, rather than the misleading
"couldn't connect to huggingface.co" OSError diffusers surfaces by default.

Lyrics + a style prompt go in; a stereo waveform comes out. ``request.prompt``
carries the style/genre description (the existing ``GenerationRequest`` field);
:class:`SongParams` carries the ACE-Step-specific knobs (lyrics, duration,
vocal language) that have no home on the shared request type.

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
    "MAX_DURATION_S",
    "MIN_DURATION_S",
    "MODEL_ID",
    "SAMPLE_RATE_HZ",
    "AceStepAdapter",
    "SongParams",
    "generate_song",
]

_log = logging.getLogger("lab.diffusion.pipelines.song")

#: Registry id this recipe loads by default
#: (``models/ace-step-v1.5-xl-turbo.yaml``). The retired ``ace-step-v1.5`` entry
#: pointed at the transformers-format SFT checkpoint, which no diffusers
#: pipeline can load — see the module docstring.
MODEL_ID = "ace-step-v1.5-xl-turbo"

#: ACE-Step v1.5's full-song ceiling per audio-generation.md ("up to 4 min") —
#: validated/clamped here rather than letting the pipeline silently truncate or
#: OOM on an unbounded ask.
MAX_DURATION_S = 240.0
MIN_DURATION_S = 5.0

#: Fallback sample rate used only when the loaded pipeline's VAE config doesn't
#: expose one (e.g. a test double). The real pinned checkpoint reports 48 kHz via
#: ``vae.config.sampling_rate`` and :func:`_resolve_sample_rate` reads it, so this
#: constant is NOT what a real run uses. It is 48 kHz rather than
#: audio-generation.md §a's "44.1 kHz" so that a fallback can never silently
#: mislabel this model's output as 44.1 kHz — that would resample-shift the pitch
#: of a clip that is actually 48 kHz.
SAMPLE_RATE_HZ = 48_000


@dataclass(frozen=True, slots=True)
class SongParams:
    """ACE-Step-specific generation knobs not carried by ``GenerationRequest``.

    Attributes:
        lyrics: structured lyric text (the pipeline supports section tags like
            ``[verse]``/``[chorus]``); empty string requests an instrumental.
        duration_s: target song length in seconds, validated against
            ``[MIN_DURATION_S, MAX_DURATION_S]``.
        vocal_language: language code passed straight through to the pipeline.
        num_inference_steps: denoising steps; ``None`` uses the turbo default
            (8 — the pinned XL Turbo checkpoint is distilled, and 8 is also
            ``AceStepPipeline.__call__``'s own default for it).
    """

    lyrics: str = ""
    duration_s: float = 60.0
    vocal_language: str = "en"
    num_inference_steps: int | None = None

    def __post_init__(self) -> None:
        if not MIN_DURATION_S <= self.duration_s <= MAX_DURATION_S:
            raise ValueError(
                f"duration_s={self.duration_s} outside ACE-Step v1.5's supported "
                f"[{MIN_DURATION_S}, {MAX_DURATION_S}]s range (audio-generation.md §a)"
            )


class AceStepAdapter(Protocol):
    """The narrow surface :func:`generate_song` calls on a loaded pipeline.

    ``diffusers.AceStepPipeline.__call__`` satisfies this; a test (or a future
    alternate backend) can inject anything matching the shape via the
    ``pipeline=`` parameter.
    """

    def __call__(self, **kwargs: Any) -> Any: ...


def _load_ace_step_pipeline(
    path: str, *, revision: str | None = None, family: str = "ace-step"
) -> AceStepAdapter:
    """Lazy-load the diffusers-native ACE-Step v1.5 pipeline, GPU-placed.

    Raises a clear, install-message :class:`ImportError` when diffusers is
    absent or too old to expose ``AceStepPipeline`` — never a bare
    ``ModuleNotFoundError`` traceback.

    ``from_pretrained`` alone leaves every component on the CPU: diffusers does
    no implicit device placement. Without the :func:`_apply_accel_posture` call
    below, this pipeline silently ran a 4 B DiT on the CPU while holding a GPU
    lease — correct output, ~zero VRAM, and absurdly slow (observed on-box
    2026-07-15 before the fix: 765 MiB used, i.e. baseline). The lease + the
    ``wait_for_gpu_free`` gate in :func:`generate_song` only make sense if the
    weights actually land on the card.
    """
    import torch

    try:
        import diffusers  # pyright: ignore[reportMissingImports]
    except ImportError as exc:
        raise ImportError(
            "ACE-Step v1.5 requires diffusers>=0.39 (AceStepPipeline is not yet "
            "present in every diffusers release). Install the lab-diffusion "
            "[diffusion] extra into .venv-diffusion "
            "(scripts/diffusion_venv_bootstrap.sh); diffusers is not on the "
            "torch-less gate venv by design (ADR-073)."
        ) from exc
    pipe_cls = getattr(diffusers, "AceStepPipeline", None)
    if pipe_cls is None:
        raise ImportError(
            "the installed diffusers has no AceStepPipeline attribute; ACE-Step "
            "v1.5 needs diffusers>=0.39 — upgrade the .venv-diffusion diffusers "
            "wheel (verified present via direct import probe at 0.39.0 on this box)."
        )
    from lab.diffusion.hf_env import pin_hf_cache

    pin_hf_cache()
    bf16 = torch.bfloat16  # pyright: ignore[reportPrivateImportUsage]
    try:
        pipe = pipe_cls.from_pretrained(path, torch_dtype=bf16, revision=revision)
    except Exception as exc:
        # See sfx.py's twin: offline → OSError, online → huggingface_hub
        # RemoteEntryNotFoundError (not an OSError). Key on the message.
        if "model_index.json" not in str(exc):
            raise
        raise RuntimeError(_not_diffusers_format_msg(path, exc)) from exc
    _apply_accel_posture(pipe, family)
    return pipe  # type: ignore[no-any-return]


def _apply_accel_posture(pipe: Any, family: str) -> None:
    """Apply ``family``'s ADR-073 acceleration + offload posture in place.

    Delegates to the shared ladder in ``lab.diffusion.accel`` rather than a bare
    ``.to("cuda")``: ACE-Step XL is a 4 B DiT plus a Qwen3 text encoder, a
    condition encoder and a VAE (5.54 B / ~11.1 GB of bf16 weights), which does
    not fit a 12 GB card fully resident alongside anything else. An unknown
    family (``ace-step`` is not in ``accel.py``'s policy map — that file belongs
    to another lane) resolves to the conservative ``offload="model"`` rung,
    which is exactly right here: ``enable_model_cpu_offload`` keeps one
    component on-card at a time and streams the rest, so peak VRAM tracks the
    largest single component rather than the whole pipeline.
    """
    from lab.diffusion.accel import accel_for, apply_accel

    applied = apply_accel(pipe, accel_for(family))
    _log.info("accel posture for family %s: %s", family, applied or ["none"])


def _not_diffusers_format_msg(path: str, exc: Exception) -> str:
    """Explain a ``model_index.json``-shaped load failure in repo-format terms.

    Without this, diffusers reports "We couldn't connect to
    'https://huggingface.co'" (offline) or a bare 404 on model_index.json
    (online) — both blame the network for what is really a repo-layout
    mismatch: the weights are present and correct on disk.
    """
    return (
        f"repo {path!r} is not in diffusers format: no model_index.json, so "
        "AceStepPipeline.from_pretrained cannot construct a pipeline from it. "
        "The registry's ace-step-v1.5-xl-turbo entry IS diffusers-native "
        "(ACE-Step/acestep-v15-xl-turbo-diffusers, the repo diffusers' own "
        "AceStepPipeline example uses). The retired "
        "ACE-Step/acestep-v15-sft is a transformers custom-code checkpoint "
        "(library_name: transformers + auto_map); loading it would require "
        "transformers trust_remote_code=True, an RCE surface of the same class "
        "ADR-074 rule 2 refuses pickle weights for, so it is refused on policy. "
        "This is a registry/policy decision, not a code bug — see the module "
        f"docstring. Underlying: {exc}"
    )


def _ensure_intent_allowed(entry: ModelEntry, intent: Intent) -> None:
    """ADR-074 rule 4, applied at direct-model-selection granularity.

    ``Registry.agent_selectable`` only filters the auto-select pool; a request
    naming a registry id directly is "still license-gated at load" per
    ``GenerationRequest``'s docstring — this is that gate, mirroring
    ``DiffusersLocalBackend._resolve_entry``'s check exactly.
    """
    if entry.internal_only and intent is not Intent.INTERNAL:
        raise RuntimeError(
            f"model {entry.id!r} is internal_only; request intent must be "
            "'internal' (ADR-074 rule 4)"
        )


def _resolve_sample_rate(pipe: Any, default: int) -> int:
    """Read the pipeline's VAE sample rate if exposed, else ``default``."""
    try:
        return int(pipe.vae.config.sampling_rate)
    except AttributeError:
        return default


def generate_song(
    request: GenerationRequest,
    params: SongParams | None = None,
    *,
    registry: Registry | None = None,
    store: ArtifactStore | None = None,
    run_ref: str | None = None,
    gpu_wait_sec: float = 600.0,
    cert_dir: str | None = None,
    pipeline: AceStepAdapter | None = None,
) -> GenerationResult:
    """Generate a full song (lyrics + style prompt → stereo audio) via ACE-Step v1.5.

    ``request.prompt`` is the style/genre description; ``params.lyrics`` (or the
    default instrumental) carries the lyric text. Runs the shared
    safety → registry → GPU-lease → persist spine (plan §2.2).

    ``pipeline`` lets a caller — or a test — inject an already-loaded/mocked
    ACE-Step pipeline instead of loading the real weights; this is the seam a
    fake exercises to test the request-mapping and artifact/lineage wiring
    without touching the GPU or downloading anything.

    Never raises: every failure mode (safety refusal, registry gate, GPU
    timeout, generation error) comes back as a ``JobState.FAILED``
    :class:`GenerationResult` with a human-readable ``error``.
    """
    job_id = uuid.uuid4().hex
    params = params or SongParams()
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
        entry.ensure_loadable()  # safetensors-only + provenance gate (ADR-074 rules 2-3)
        _ensure_intent_allowed(entry, request.intent)

        art_store = store or ArtifactStore()
        seeds = request.seeds or [uuid.uuid4().int % (2**31)]

        from lab.core.gpu_lease import gpu_lease
        from lab.platform.gpu_probe import wait_for_gpu_free

        with gpu_lease(owner=f"diffusion:{entry.id}:song", wait_sec=gpu_wait_sec):
            if not wait_for_gpu_free(timeout_sec=gpu_wait_sec, respect_lease=False):
                raise RuntimeError("GPU did not free within timeout; diffusion yields (ADR-076)")
            pipe = pipeline or _load_ace_step_pipeline(
                entry.path, revision=entry.revision, family=entry.family
            )
            shas = _run_song(
                pipe,
                request,
                params,
                seeds,
                store=art_store,
                generator_model=entry.id,
                run_ref=run_ref,
                cert_dir=cert_dir,
            )
    except Exception as exc:  # every failure mode surfaces as a terminal result
        _log.exception("song generation %s failed", job_id)
        return GenerationResult(
            job_id=job_id, status=JobState.FAILED, error=f"{type(exc).__name__}: {exc}"
        )

    return GenerationResult(
        job_id=job_id,
        status=JobState.SUCCEEDED,
        model_id=entry.id,
        backend="diffusers-ace-step",
        seeds=seeds,
        artifact_shas=shas,
    )


def _run_song(
    pipe: AceStepAdapter,
    request: GenerationRequest,
    params: SongParams,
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
            lyrics=params.lyrics,
            audio_duration=params.duration_s,
            vocal_language=params.vocal_language,
            num_inference_steps=params.num_inference_steps or 8,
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
# Shared audio-persistence helper.
#
# Mirrors lab.diffusion.pipelines._common.persist_image for the audio modality:
# safety.check_output → content-address store → C2PA sign → gen_artifacts row.
# _common.py is a file this lane does not own (concurrent-agent file ownership,
# plan §4 Phase 5 team split), so the wav encoder + persistence wiring lives
# here (and is duplicated verbatim in sfx.py/foley.py/tts.py — the four audio
# pipelines are deliberately kept file-disjoint, matching the plan's "fully
# disjoint file sets, the good kind of parallelism" framing for the Phase-5
# lanes). The DB lineage insert is intentionally re-imported from _common.py
# (not duplicated) since that SQL is truly shared and read-only from here.
# ---------------------------------------------------------------------------
def _persist_audio(
    audio: Any,  # a numpy array, shape (channels, samples) or (samples, channels)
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
    """Safety-scan, content-address, C2PA-sign, and row-record one audio clip.

    Returns the artifact SHA-256, or ``None`` if the output-safety gate refused
    it. Encodes to 16-bit PCM WAV via the stdlib ``wave`` module — no extra
    runtime dependency for the write path (see the Phase-5 report for the
    FLAC/soundfile note).
    """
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
    except Exception:  # DB optional
        _log.debug("gen_artifacts/lineage row skipped (DB unavailable)", exc_info=True)
    return record.sha256


def _encode_wav(audio: Any, sample_rate: int) -> tuple[bytes, float]:
    """PCM16 WAV-encode a float waveform array. Returns ``(wav_bytes, duration_s)``.

    Accepts either ``(channels, samples)`` or ``(samples, channels)`` — the
    smaller axis is assumed to be the channel count, true for every model in
    this phase (mono or stereo, never >2 channels).
    """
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
