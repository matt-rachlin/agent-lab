"""Narration TTS: F5-TTS (flow-matching, research/internal) + Chatterbox (MIT,
the permissive default) — plan §1.3 ADOPT-NOW/ADOPT-LATER, §4 Phase 5.

The box already runs XTTS-v2 (via m-xtts) for daily voice notifications — this
module is a **lab-diffusion pipeline option**, not a replacement for that path.
F5-TTS is the diffusion/flow-matching complement audio-generation.md
recommends: no AR error accumulation, near-constant time-to-first-audio,
often better zero-shot clone fidelity from a very short reference. Its weights
are CC-BY-NC-4.0 (trained on Emilia) so ``models/f5-tts.yaml`` marks it
``internal_only`` — ADR-074 names it directly as one of the internal-only
entries requiring ``intent=internal``. Chatterbox (MIT) is the commercially
clean alternative when license cleanliness matters more than clone fidelity.

Neither F5-TTS nor Chatterbox is a diffusers pipeline (unlike ACE-Step / Stable
Audio Open Small elsewhere in this phase) — both ship their own Python
packages (``f5-tts``, ``chatterbox-tts`` on PyPI). Voice-clone-from-reference is
gated behind ``GenerationRequest.consent_real_person`` — reused rather than a
new schema field (this module cannot add fields to ``request.py``, which this
lane does not own): cloning an identifiable real person's voice from a
reference sample is the audio analogue of the photoreal real-person consent
gate ADR-075 already threads through every request.

Heavy imports (the vendor TTS packages) live inside functions only, so
importing this module is safe in the torch-less gate venv.
"""

from __future__ import annotations

import enum
import logging
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from lab.diffusion.artifacts import ArtifactStore
from lab.diffusion.registry import ModelEntry, Registry, load_registry
from lab.diffusion.request import GenerationRequest, GenerationResult, Intent, JobState, Modality

__all__ = [
    "MODEL_ID_BY_ENGINE",
    "SAMPLE_RATE_HZ",
    "NarrationParams",
    "TtsAdapter",
    "TtsEngine",
    "narrate",
]

_log = logging.getLogger("lab.diffusion.pipelines.tts")


class TtsEngine(enum.StrEnum):
    """Which narration engine to run."""

    F5_TTS = "f5-tts"
    CHATTERBOX = "chatterbox"


#: Engine → default registry id (``models/f5-tts.yaml`` / ``models/chatterbox.yaml``).
MODEL_ID_BY_ENGINE: dict[TtsEngine, str] = {
    TtsEngine.F5_TTS: "f5-tts",
    TtsEngine.CHATTERBOX: "chatterbox",
}

#: Both engines are 24 kHz per audio-generation.md §c (matches XTTS-v2's rate).
SAMPLE_RATE_HZ = 24_000


@dataclass(frozen=True, slots=True)
class NarrationParams:
    """Engine-agnostic narration knobs.

    Attributes:
        engine: which TTS engine to run.
        ref_audio_path: a voice-clone reference sample (F5-TTS: 5-15 s;
            Chatterbox: a few seconds). ``None`` uses the engine's default
            voice — no clone, no consent gate.
        num_inference_steps: F5-TTS's sway-sampling step count (``None`` uses
            the pipeline default); ignored by Chatterbox.
        emotion_exaggeration: Chatterbox's emotion-intensity knob (``None``
            uses the pipeline default); ignored by F5-TTS.
    """

    engine: TtsEngine = TtsEngine.CHATTERBOX
    ref_audio_path: Path | None = None
    num_inference_steps: int | None = None
    emotion_exaggeration: float | None = None


class TtsAdapter(Protocol):
    """The uniform surface :func:`narrate` calls, regardless of engine.

    Both vendor APIs are wrapped behind this shape so ``narrate`` never
    branches on engine after adapter construction.
    """

    def __call__(
        self,
        *,
        text: str,
        ref_audio_path: str | None,
        num_inference_steps: int | None,
        emotion_exaggeration: float | None,
    ) -> Any: ...


def _int_or_none(value: Any) -> int | None:
    """Coerce a vendor-reported sample rate to ``int``, or ``None`` if unusable."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class _F5TTSAdapter:
    """Wraps SWivid/F5-TTS's Python API behind :class:`TtsAdapter`.

    Best-effort against the published API (``f5_tts.api.F5TTS.infer(ref_file,
    ref_text, gen_text, nfe_step=...)`` returning ``(wav, sr, spec)``) — F5-TTS
    ships its own runtime, not a diffusers pipeline, and installing the
    ``f5-tts`` package into ``.venv-diffusion`` is out of scope for this
    file-ownership lane (no new pip installs; see the Phase-5 report). A
    signature drift on the real package is a one-function fix confined to this
    class; :func:`narrate`'s call site never changes.
    """

    def __init__(self, model: Any) -> None:
        self._model = model
        #: Set from ``infer``'s reported rate on each call (see :class:`_ChatterboxAdapter`).
        self.sample_rate: int | None = None

    def __call__(
        self,
        *,
        text: str,
        ref_audio_path: str | None,
        num_inference_steps: int | None,
        emotion_exaggeration: float | None,
    ) -> Any:
        del emotion_exaggeration  # F5-TTS has no emotion-exaggeration knob
        wav, sr, _spec = self._model.infer(
            ref_file=ref_audio_path,
            ref_text="",
            gen_text=text,
            nfe_step=num_inference_steps or 32,
        )
        self.sample_rate = _int_or_none(sr)
        return wav


def _load_f5_tts_pipeline(path: str, *, revision: str | None = None) -> TtsAdapter:
    """Lazy-load SWivid/F5-TTS's own runtime (not a diffusers pipeline).

    Uses a dynamic ``importlib.import_module`` (the same pattern
    ``provenance.py`` uses for optional deps) rather than a static
    ``from f5_tts.api import F5TTS`` — the package is never installed in the
    torch-less gate venv, and a dynamic import needs no per-line mypy/pyright
    missing-import suppression.
    """
    del revision  # F5-TTS's api.F5TTS resolves its own HF snapshot internally
    import importlib

    try:
        f5_tts_api = importlib.import_module("f5_tts.api")
    except ImportError as exc:
        raise ImportError(
            "F5-TTS requires the 'f5-tts' PyPI package (SWivid/F5-TTS ships its "
            "own runtime — it is not a diffusers pipeline). Install into "
            ".venv-diffusion: pip install f5-tts (+ soundfile for the reference "
            "clone I/O path); see the Phase-5 report's dependency list."
        ) from exc
    from lab.diffusion.hf_env import pin_hf_cache

    pin_hf_cache()
    return _F5TTSAdapter(f5_tts_api.F5TTS(model=path))


class _ChatterboxAdapter:
    """Wraps ResembleAI/chatterbox's Python API behind :class:`TtsAdapter`.

    Verified against the installed ``chatterbox-tts`` 0.1.7 (2026-07-15): the
    vendor loaders and ``.generate(text, audio_prompt_path=..., exaggeration=...)
    -> torch.Tensor`` match this wrapper's calls exactly, and the model instance
    carries its own output rate on ``.sr`` (24 kHz), surfaced here as
    :attr:`sample_rate` so the persist path never has to trust the module-level
    default.
    """

    def __init__(self, model: Any) -> None:
        self._model = model
        #: The vendor model's true output rate; read by :func:`_run_narration`.
        self.sample_rate: int | None = _int_or_none(getattr(model, "sr", None))

    def __call__(
        self,
        *,
        text: str,
        ref_audio_path: str | None,
        num_inference_steps: int | None,
        emotion_exaggeration: float | None,
    ) -> Any:
        del num_inference_steps  # Chatterbox has no user-facing step count
        kwargs: dict[str, Any] = {}
        if ref_audio_path is not None:
            kwargs["audio_prompt_path"] = ref_audio_path
        if emotion_exaggeration is not None:
            kwargs["exaggeration"] = emotion_exaggeration
        wav = self._model.generate(text, **kwargs)
        return wav.cpu().numpy() if hasattr(wav, "cpu") else wav


#: The weight files ``chatterbox.tts`` loads for one model, in the vendor's own
#: order. Mirrored here because the vendor's unpinned loader is replaced by a
#: pinned fetch of exactly these files (see :func:`_load_chatterbox_pipeline`);
#: verified against chatterbox-tts 0.1.7's own list (2026-07-15).
_CHATTERBOX_FILES: tuple[str, ...] = (
    "ve.safetensors",
    "t3_cfg.safetensors",
    "s3gen.safetensors",
    "tokenizer.json",
    "conds.pt",
)


def _load_chatterbox_pipeline(path: str, *, revision: str | None = None) -> TtsAdapter:
    """Lazy-load ResembleAI/chatterbox's own runtime (not a diffusers pipeline).

    Same dynamic-``importlib`` rationale as :func:`_load_f5_tts_pipeline`.

    **Pinned, despite the vendor's convenience loader not accepting a revision.**
    The vendor's ``ChatterboxTTS.from_pretrained`` classmethod takes only a
    ``device``: internally it fetches each weight file from ``REPO_ID`` with no
    revision argument and then calls ``from_local`` on the resulting snapshot
    directory — so it floats on ``main``. Rather than accept that (audit X-6, "no
    unpinned HF loads"), this reproduces the vendor's two steps with the registry's
    pinned ``revision`` threaded into every download, then hands the snapshot dir
    to that same public ``from_local``. Identical files, identical loader — pinned.

    ``pin_hf_cache()`` must still run first: the box's default HF cache is a
    symlink onto /data RAID0, and the downloads would otherwise resolve their
    snapshot there instead of the /home diffusion cache.
    """
    import importlib

    try:
        chatterbox_tts = importlib.import_module("chatterbox.tts")
    except ImportError as exc:
        raise ImportError(
            "Chatterbox requires the 'chatterbox-tts' PyPI package "
            "(ResembleAI/chatterbox ships its own runtime — it is not a "
            "diffusers pipeline). Install into .venv-diffusion: "
            "pip install chatterbox-tts."
        ) from exc
    from lab.diffusion.hf_env import pin_hf_cache

    pin_hf_cache()
    ckpt_dir = _chatterbox_checkpoint_dir(path, revision=revision)
    return _ChatterboxAdapter(chatterbox_tts.ChatterboxTTS.from_local(ckpt_dir, device="cuda"))


def _chatterbox_checkpoint_dir(
    path: str, *, revision: str | None
) -> str:  # pragma: no cover - needs the weights + network/cache
    """Fetch chatterbox's weight files at ``revision``; return the snapshot dir.

    Every file of one revision lands in the same ``snapshots/<sha>/`` directory, so
    the last download's parent is the checkpoint dir ``from_local`` wants — the
    same conclusion the vendor's own loader reaches, minus the unpinned float.
    """
    from huggingface_hub import hf_hub_download

    local_path = ""
    for filename in _CHATTERBOX_FILES:
        local_path = hf_hub_download(path, filename, revision=revision)
    return str(Path(local_path).parent)


def _load_pipeline_for_engine(entry: ModelEntry, engine: TtsEngine) -> TtsAdapter:
    if engine is TtsEngine.F5_TTS:
        return _load_f5_tts_pipeline(entry.path, revision=entry.revision)
    return _load_chatterbox_pipeline(entry.path, revision=entry.revision)


def _ensure_intent_allowed(entry: ModelEntry, intent: Intent) -> None:
    """ADR-074 rule 4 at direct-model-selection granularity (see song.py's twin).

    This is the gate F5-TTS actually exercises: ``f5-tts.yaml`` is
    ``internal_only``, so a request with ``intent=commercial`` naming
    ``model_id="f5-tts"`` (directly, or implicitly via ``engine=F5_TTS``)
    refuses here, before any adapter is loaded.
    """
    if entry.internal_only and intent is not Intent.INTERNAL:
        raise RuntimeError(
            f"model {entry.id!r} is internal_only; request intent must be "
            "'internal' (ADR-074 rule 4)"
        )


def _ensure_clone_consent(params: NarrationParams, request: GenerationRequest) -> None:
    """ADR-075 consent gate, reused for voice-clone consent.

    Cloning an identifiable person's voice from a reference sample without
    consent is the audio analogue of a non-consensual real-person deepfake;
    ``consent_real_person`` is the request-side flag safety.py already reads
    for the photoreal-image case, reused here rather than inventing a new
    field on ``GenerationRequest``.
    """
    if params.ref_audio_path is not None and not request.consent_real_person:
        raise ValueError(
            "voice-clone from a reference sample requires "
            "consent_real_person=True (ADR-075 consent gate)"
        )


def narrate(
    request: GenerationRequest,
    params: NarrationParams | None = None,
    *,
    registry: Registry | None = None,
    store: ArtifactStore | None = None,
    run_ref: str | None = None,
    gpu_wait_sec: float = 600.0,
    cert_dir: str | None = None,
    pipeline: TtsAdapter | None = None,
) -> GenerationResult:
    """Narrate ``request.prompt`` (the script text) via F5-TTS or Chatterbox.

    ``params.engine`` selects the model (default Chatterbox, the
    commercially-clean option); ``params.ref_audio_path`` requests a voice
    clone and requires ``request.consent_real_person=True``. Runs the shared
    safety → registry → consent → GPU-lease → persist spine (plan §2.2).

    ``pipeline`` lets a caller — or a test — inject an already-loaded/mocked
    adapter instead of loading the real weights.

    Never raises: every failure mode comes back as a ``JobState.FAILED``
    :class:`GenerationResult` with a human-readable ``error``.
    """
    job_id = uuid.uuid4().hex
    params = params or NarrationParams()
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

        _ensure_clone_consent(params, request)

        reg = registry or load_registry()
        entry = reg.get(request.model_id or MODEL_ID_BY_ENGINE[params.engine])
        entry.ensure_loadable()
        _ensure_intent_allowed(entry, request.intent)

        art_store = store or ArtifactStore()

        from lab.core.gpu_lease import gpu_lease
        from lab.platform.gpu_probe import wait_for_gpu_free

        with gpu_lease(owner=f"diffusion:{entry.id}:tts", wait_sec=gpu_wait_sec):
            if not wait_for_gpu_free(timeout_sec=gpu_wait_sec, respect_lease=False):
                raise RuntimeError("GPU did not free within timeout; diffusion yields (ADR-076)")
            pipe = pipeline or _load_pipeline_for_engine(entry, params.engine)
            sha = _run_narration(
                pipe,
                request,
                params,
                store=art_store,
                generator_model=entry.id,
                run_ref=run_ref,
                cert_dir=cert_dir,
            )
    except Exception as exc:
        _log.exception("narration %s failed", job_id)
        return GenerationResult(
            job_id=job_id, status=JobState.FAILED, error=f"{type(exc).__name__}: {exc}"
        )

    return GenerationResult(
        job_id=job_id,
        status=JobState.SUCCEEDED if sha is not None else JobState.FAILED,
        model_id=entry.id,
        backend=f"tts-{params.engine.value}",
        artifact_shas=[sha] if sha is not None else [],
        error=None if sha is not None else "output refused by safety",
    )


def _run_narration(
    pipe: TtsAdapter,
    request: GenerationRequest,
    params: NarrationParams,
    *,
    store: ArtifactStore,
    generator_model: str,
    run_ref: str | None,
    cert_dir: str | None,
) -> str | None:
    audio = pipe(
        text=request.prompt,
        ref_audio_path=str(params.ref_audio_path) if params.ref_audio_path else None,
        num_inference_steps=params.num_inference_steps,
        emotion_exaggeration=params.emotion_exaggeration,
    )
    # Prefer the rate the loaded model actually reports over the module default:
    # writing a WAV header with the wrong rate yields an audibly pitch/speed-
    # shifted clip that duration/peak/RMS checks would all happily pass.
    sample_rate = _int_or_none(getattr(pipe, "sample_rate", None)) or SAMPLE_RATE_HZ
    return _persist_audio(
        audio,
        sample_rate,
        store=store,
        generator_model=generator_model,
        prompt=request.prompt,
        run_ref=run_ref,
        cert_dir=cert_dir,
    )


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
