"""Video-to-audio foley via MMAudio (plan §1.3, §4 Phase 5) — registry-gated stub.

MMAudio's official checkpoints are pickle-format (``*.pth``, Sony/HKUST have
not published a safetensors release) and CC-BY-NC-4.0 (non-commercial) — see
``docs/research/diffusion-domain-survey-2026-07-15/audio-generation.md`` §b and
the verification note in ``models/mmaudio.yaml``. So
``ModelEntry.is_loadable`` is ``False`` today: the pickle-class format is
refused by the registry's ADR-074 rule 2 gate (an RCE surface), independent of
and in addition to the CC-BY-NC/``internal_only`` license posture.

This module implements the **full** function signature + artifact/lineage
wiring against an injected model callable (``v2a_callable``) rather than a real
loader — there is no diffusers-native (or any other) MMAudio integration to
lazy-import yet. The registry gate always runs first and *always* fails with
the registry's own reason string for the real ``mmaudio`` entry — never an
``ImportError`` — so a caller can distinguish "this model is refused by
policy" from "the runtime isn't installed." When Sony/HKUST publish
safetensors weights (or the lab does its own verified conversion) and
``models/mmaudio.yaml`` is amended to ``format: safetensors`` +
``commercial_ok``/``internal_only`` reflecting the new weights' license, the
only change needed is swapping in a real adapter for ``v2a_callable`` — this
file's signature, safety wiring, and persistence path do not change.

Heavy imports (torch, any future MMAudio runtime) would live inside functions
only; today there are none at module scope, so importing this module is safe
in the torch-less gate venv.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from lab.diffusion.artifacts import ArtifactStore
from lab.diffusion.registry import ModelEntry, Registry, load_registry
from lab.diffusion.request import GenerationRequest, GenerationResult, Intent, JobState, Modality

__all__ = [
    "MAX_SECONDS",
    "MODEL_ID",
    "SAMPLE_RATE_HZ",
    "FoleyParams",
    "V2AAdapter",
    "generate_foley",
]

_log = logging.getLogger("lab.diffusion.pipelines.foley")

#: Registry id this recipe checks by default (``models/mmaudio.yaml``).
MODEL_ID = "mmaudio"

#: MMAudio's base clip length per audio-generation.md §b ("8 s (extendable)").
MAX_SECONDS = 8.0

#: audio-generation.md does not publish an explicit output sample rate for
#: MMAudio; 44.1 kHz stereo matches the rest of this phase's music/SFX models
#: and is the safe default until a real adapter reports its own rate.
SAMPLE_RATE_HZ = 44_100


@dataclass(frozen=True, slots=True)
class FoleyParams:
    """MMAudio-specific generation knobs.

    Attributes:
        seconds: target clip length; ``None`` asks the adapter to match the
            source video's length.
        num_inference_steps: denoising steps passed straight through.
    """

    seconds: float | None = None
    num_inference_steps: int = 25


class V2AAdapter(Protocol):
    """The narrow surface :func:`generate_foley` calls: video (+prompt) → waveform.

    No concrete implementation of this protocol exists in this phase (see the
    module docstring) — a real adapter lands as a one-function swap once
    ``models/mmaudio.yaml`` is promoted to a loadable, license-clean entry.
    Tests exercise the wiring against a fake.
    """

    def __call__(
        self,
        video_path: str,
        *,
        prompt: str,
        seconds: float | None,
        num_inference_steps: int,
    ) -> Any: ...


def _ensure_intent_allowed(entry: ModelEntry, intent: Intent) -> None:
    """ADR-074 rule 4 at direct-model-selection granularity (see song.py's twin).

    Defense in depth: MMAudio is refused by ``ensure_loadable()`` today (pickle
    format), so this never fires for the current entry — but it keeps the same
    guarantee live for the day the format gate alone is satisfied while the
    license posture (CC-BY-NC, ``internal_only``) has not changed.
    """
    if entry.internal_only and intent is not Intent.INTERNAL:
        raise RuntimeError(
            f"model {entry.id!r} is internal_only; request intent must be "
            "'internal' (ADR-074 rule 4)"
        )


def generate_foley(
    request: GenerationRequest,
    video_path: str | Path,
    params: FoleyParams | None = None,
    *,
    registry: Registry | None = None,
    store: ArtifactStore | None = None,
    run_ref: str | None = None,
    gpu_wait_sec: float = 600.0,
    cert_dir: str | None = None,
    v2a_callable: V2AAdapter | None = None,
    video_parent_sha: str | None = None,
) -> GenerationResult:
    """Generate foley audio synced to ``video_path`` via MMAudio.

    ``request.prompt`` is an optional textual hint for the sound design (MMAudio
    conditions on both video and text). The registry gate — ``ensure_loadable()``
    then the ``internal_only``/intent check — always runs first, before any
    adapter is touched, so an un-promoted registry entry fails with the
    registry's own reason (never an import error).

    ``v2a_callable`` stands in for the model's forward pass; with the real
    ``mmaudio`` entry this function always fails at the registry gate before
    ``v2a_callable`` is ever consulted (it is refused as pickle-format/RCE
    regardless of what is injected). Pass a custom ``registry`` carrying a
    loadable stand-in entry to exercise the persistence/lineage path (tests;
    or the eventual real adapter once the entry is promoted).

    ``video_parent_sha`` — the content-address of the source video artifact, if
    it is itself a stored ``gen_artifacts`` row — records a ``foley`` lineage
    edge from the video to the generated audio.

    Never raises: every failure mode comes back as a ``JobState.FAILED``
    :class:`GenerationResult` with a human-readable ``error``.
    """
    job_id = uuid.uuid4().hex
    params = params or FoleyParams()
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
        entry.ensure_loadable()  # the structural gate: pickle-format refusal today
        _ensure_intent_allowed(entry, request.intent)

        if v2a_callable is None:
            raise RuntimeError(
                f"model {entry.id!r} is registry-loadable but no v2a_callable "
                "adapter is wired (MMAudio has no runtime integration in this "
                "phase — see the module docstring's 'one adapter swap' note); "
                "pass an adapter to run generation"
            )

        art_store = store or ArtifactStore()

        from lab.core.gpu_lease import gpu_lease
        from lab.platform.gpu_probe import wait_for_gpu_free

        with gpu_lease(owner=f"diffusion:{entry.id}:foley", wait_sec=gpu_wait_sec):
            if not wait_for_gpu_free(timeout_sec=gpu_wait_sec, respect_lease=False):
                raise RuntimeError("GPU did not free within timeout; diffusion yields (ADR-076)")
            audio = v2a_callable(
                str(video_path),
                prompt=request.prompt,
                seconds=params.seconds,
                num_inference_steps=params.num_inference_steps,
            )
            sha = _persist_audio(
                audio,
                SAMPLE_RATE_HZ,
                store=art_store,
                generator_model=entry.id,
                prompt=request.prompt,
                run_ref=run_ref,
                cert_dir=cert_dir,
                edge_kind="foley",
                parent_sha=video_parent_sha,
            )
    except Exception as exc:
        _log.exception("foley generation %s failed", job_id)
        return GenerationResult(
            job_id=job_id, status=JobState.FAILED, error=f"{type(exc).__name__}: {exc}"
        )

    return GenerationResult(
        job_id=job_id,
        status=JobState.SUCCEEDED if sha is not None else JobState.FAILED,
        model_id=entry.id,
        backend="video-to-audio",
        artifact_shas=[sha] if sha is not None else [],
        error=None if sha is not None else "output refused by safety",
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
