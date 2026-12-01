"""Phase-5 audio-pipeline tests: song/sfx/foley/tts (plan §1.3, §4 Phase 5).

CPU-only, mocked models — no GPU, no weight downloads. Covers request mapping,
registry loadability gating (MMAudio fails with the registry's own reason, not
an ImportError), intent gating (F5-TTS refuses ``intent=commercial``), the
voice-clone consent-flag passthrough, and artifact modality/lineage wiring
(mirrors ``test_diffusion_backend.py``'s fake-torch + stubbed-GPU pattern).
"""

from __future__ import annotations

import contextlib
import sys
import types
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from lab.diffusion.artifacts import ArtifactStore
from lab.diffusion.pipelines import foley, sfx, song, tts
from lab.diffusion.registry import ModelEntry, ProvenanceSource, Registry, load_registry
from lab.diffusion.request import GenerationRequest, Intent, JobState, Modality


# ── shared test doubles / helpers ────────────────────────────────────────────
def _install_fake_torch(monkeypatch: pytest.MonkeyPatch) -> None:
    """Same fake as test_diffusion_backend.py: a CPU-only torch.Generator stand-in."""
    fake = types.ModuleType("torch")

    class _Generator:
        def __init__(self, device: str = "cpu") -> None:
            self.device = device

        def manual_seed(self, seed: int) -> _Generator:
            self.seed = seed
            return self

    fake.Generator = _Generator  # type: ignore[attr-defined]
    fake.bfloat16 = "bfloat16"  # type: ignore[attr-defined]
    fake.float16 = "float16"  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "torch", fake)


def _stub_gpu(monkeypatch: pytest.MonkeyPatch) -> None:
    import lab.core.gpu_lease as gl
    import lab.platform.gpu_probe as gp

    @contextlib.contextmanager
    def _fake_lease(*_a: Any, **_k: Any) -> Any:
        yield "test-tag"

    monkeypatch.setattr(gl, "gpu_lease", _fake_lease)
    monkeypatch.setattr(gp, "wait_for_gpu_free", lambda **_k: True)


def _boom_gpu_lease(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail loudly if gpu_lease is ever acquired (used for no-GPU-touched assertions)."""
    import lab.core.gpu_lease as gl

    def _boom(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("gpu_lease must not be acquired for a refused/gated request")

    monkeypatch.setattr(gl, "gpu_lease", _boom)


def _entry_kwargs(**overrides: Any) -> dict[str, Any]:
    """A complete, valid ModelEntry kwarg set; override per test (mirrors
    test_diffusion_registry.py's helper)."""
    base: dict[str, Any] = {
        "id": "test-audio-model",
        "family": "test-audio",
        "modality": "audio",
        "params": "150M",
        "quant": "fp16",
        "path": "org/test-audio-model",
        "vram_class": "fp16-3gb",
        "license_id": "MIT",
        "commercial_ok": True,
        "output_rights": "full-commercial",
        "provenance_source": ProvenanceSource.HF_CANONICAL,
        "format": "safetensors",
        "scanned": True,
        "provenance_reviewed": True,
    }
    base.update(overrides)
    return base


def _entry(**overrides: Any) -> ModelEntry:
    return ModelEntry.model_validate(_entry_kwargs(**overrides))


class _FakeAudioPipelineOutput:
    """Mimics diffusers' ``AudioPipelineOutput`` (an ``.audios`` array)."""

    def __init__(self, audios: Any) -> None:
        self.audios = audios


def _fake_stereo_batch(n_samples: int = 64) -> Any:
    """A (1, 2, n_samples) float32 array — batch-of-1 stereo, like a real pipeline."""
    return np.zeros((1, 2, n_samples), dtype=np.float32)


# ── song.py ───────────────────────────────────────────────────────────────────
def test_song_params_duration_out_of_range_raises() -> None:
    with pytest.raises(ValueError, match="duration_s"):
        song.SongParams(duration_s=1000.0)
    with pytest.raises(ValueError, match="duration_s"):
        song.SongParams(duration_s=1.0)


def test_song_refused_prompt_fails_without_touching_gpu(monkeypatch: pytest.MonkeyPatch) -> None:
    from lab.diffusion import safety

    def _always_refuse(prompt: str, *, consent_real_person: bool) -> safety.SafetyVerdict:
        return safety.SafetyVerdict(safety.Decision.REFUSE, safety.CATEGORY_CSAM, "prompt", "t")

    monkeypatch.setattr(safety, "check_prompt", _always_refuse)
    _boom_gpu_lease(monkeypatch)

    result = song.generate_song(GenerationRequest(modality=Modality.AUDIO, prompt="anything"))
    assert result.status is JobState.FAILED
    assert "safety" in (result.error or "")


def test_song_internal_only_model_requires_internal_intent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _boom_gpu_lease(monkeypatch)
    entry = _entry(id="secret-song", internal_only=True, commercial_ok=False)
    result = song.generate_song(
        GenerationRequest(
            modality=Modality.AUDIO,
            prompt="a folk ballad",
            model_id="secret-song",
            intent=Intent.COMMERCIAL,
        ),
        registry=Registry([entry]),
    )
    assert result.status is JobState.FAILED
    assert "internal_only" in (result.error or "")


def test_song_generate_happy_path_persists_audio_artifact(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_fake_torch(monkeypatch)
    _stub_gpu(monkeypatch)

    store = ArtifactStore(root=tmp_path / "store")
    entry = _entry(id="ace-step-fake", family="ace-step")
    fake_pipe = lambda **_kwargs: _FakeAudioPipelineOutput(_fake_stereo_batch())  # noqa: E731

    req = GenerationRequest(
        modality=Modality.AUDIO,
        prompt="an upbeat synthwave track",
        model_id="ace-step-fake",
        seeds=[1, 2],
    )
    result = song.generate_song(
        req,
        song.SongParams(lyrics="[verse]\nhello world", duration_s=30.0),
        registry=Registry([entry]),
        store=store,
        cert_dir=str(tmp_path / "cert"),
        pipeline=fake_pipe,
    )

    assert result.status is JobState.SUCCEEDED, result.error
    assert result.model_id == "ace-step-fake"
    assert len(result.artifact_shas) == 2  # one per seed
    for sha in result.artifact_shas:
        p = store.path_for(sha, "audio", "wav")
        assert p.exists()
        assert (p.parent / (p.name + ".c2pa.json")).exists()


# ── sfx.py ────────────────────────────────────────────────────────────────────
def test_sfx_params_seconds_out_of_range_raises() -> None:
    # 60 s > Stable Audio Open 1.0's 47 s ceiling. NB 30 s used to fail here
    # against the retired Open Small entry's 11 s bound; 1.0 generates up to
    # 47 s, so the bound moved with the checkpoint (see sfx.MAX_SECONDS).
    with pytest.raises(ValueError, match="seconds"):
        sfx.SfxParams(seconds=60.0)


def test_sfx_params_accepts_durations_open_small_could_not_do() -> None:
    """A 30 s ask is valid for Open 1.0 — it was not for the retired Open Small.

    Pins the bound to the checkpoint we actually run. Without this, silently
    re-inheriting Small's 11 s ceiling would reject two thirds of 1.0's range
    and nothing would notice.
    """
    assert sfx.SfxParams(seconds=30.0).seconds == 30.0
    assert sfx.MAX_SECONDS == 47.0


def test_sfx_generate_happy_path_persists_audio_artifact(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_fake_torch(monkeypatch)
    _stub_gpu(monkeypatch)

    store = ArtifactStore(root=tmp_path / "store")
    entry = _entry(id="sao-small-fake", family="stable-audio")
    fake_pipe = lambda **_kwargs: _FakeAudioPipelineOutput(_fake_stereo_batch())  # noqa: E731

    req = GenerationRequest(
        modality=Modality.AUDIO, prompt="footsteps on gravel", model_id="sao-small-fake"
    )
    result = sfx.generate_sfx(
        req,
        sfx.SfxParams(seconds=5.0),
        registry=Registry([entry]),
        store=store,
        cert_dir=str(tmp_path / "cert"),
        pipeline=fake_pipe,
    )

    assert result.status is JobState.SUCCEEDED, result.error
    assert len(result.artifact_shas) == 1
    p = store.path_for(result.artifact_shas[0], "audio", "wav")
    assert p.exists()


def test_sfx_conditional_license_is_surfaced_from_registry(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Stable Audio Open Small (real registry entry) is conditional-commercial."""
    _install_fake_torch(monkeypatch)
    _stub_gpu(monkeypatch)

    reg = load_registry()
    entry = reg.get(sfx.MODEL_ID)
    assert entry.commercial_ok == "conditional"
    assert entry.revenue_or_mau_gate is not None

    store = ArtifactStore(root=tmp_path / "store")
    fake_pipe = lambda **_kwargs: _FakeAudioPipelineOutput(_fake_stereo_batch())  # noqa: E731

    with caplog.at_level("INFO", logger="lab.diffusion.pipelines.sfx"):
        result = sfx.generate_sfx(
            GenerationRequest(modality=Modality.AUDIO, prompt="a wind gust"),
            registry=reg,
            store=store,
            cert_dir=str(tmp_path / "cert"),
            pipeline=fake_pipe,
        )
    assert result.status is JobState.SUCCEEDED, result.error
    assert any("conditionally commercial" in rec.message for rec in caplog.records)


# ── foley.py ──────────────────────────────────────────────────────────────────
def test_foley_real_mmaudio_entry_refused_with_registry_reason_not_import_error() -> None:
    """The real mmaudio.yaml entry is pickle-format -> registry-refused, no ImportError."""
    reg = load_registry()
    entry = reg.get(foley.MODEL_ID)
    assert entry.is_loadable is False  # pinned expectation: pickle-format + CC-BY-NC

    result = foley.generate_foley(
        GenerationRequest(modality=Modality.AUDIO, prompt="glass shattering"),
        video_path="/tmp/does-not-matter.mp4",
        registry=reg,
    )
    assert result.status is JobState.FAILED
    error = result.error or ""
    assert "RegistryError" in error
    assert "pickle" in error.lower()
    assert "ImportError" not in error
    assert "ModuleNotFoundError" not in error


def test_foley_no_v2a_callable_fails_clearly() -> None:
    """A loadable stand-in entry with no adapter fails on the adapter check, not weights."""
    entry = _entry(id="mmaudio-safetensors-stub", family="mmaudio")
    result = foley.generate_foley(
        GenerationRequest(modality=Modality.AUDIO, prompt="rain on a tin roof", model_id=entry.id),
        video_path="/tmp/clip.mp4",
        registry=Registry([entry]),
        v2a_callable=None,
    )
    assert result.status is JobState.FAILED
    assert "v2a_callable" in (result.error or "")


def test_foley_internal_only_gate_blocks_before_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    _boom_gpu_lease(monkeypatch)
    entry = _entry(id="mmaudio-internal-stub", internal_only=True, commercial_ok=False)
    called = {"hit": False}

    def _fake_v2a(video_path: str, *, prompt: str, seconds: Any, num_inference_steps: int) -> Any:
        called["hit"] = True
        return _fake_stereo_batch()[0]

    result = foley.generate_foley(
        GenerationRequest(
            modality=Modality.AUDIO,
            prompt="footsteps",
            model_id="mmaudio-internal-stub",
            intent=Intent.COMMERCIAL,
        ),
        video_path="/tmp/clip.mp4",
        registry=Registry([entry]),
        v2a_callable=_fake_v2a,
    )
    assert result.status is JobState.FAILED
    assert "internal_only" in (result.error or "")
    assert called["hit"] is False  # never reached the adapter


def test_foley_custom_loadable_entry_persists_and_links_lineage(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Simulates 'when safetensors weights land': a loadable stand-in entry +
    a fake v2a_callable exercises the full artifact + video->audio lineage wiring."""
    _stub_gpu(monkeypatch)

    store = ArtifactStore(root=tmp_path / "store")
    entry = _entry(id="mmaudio-safetensors-stub", family="mmaudio")

    def _fake_v2a(video_path: str, *, prompt: str, seconds: Any, num_inference_steps: int) -> Any:
        assert video_path == "/tmp/clip.mp4"
        assert prompt == "glass shattering on concrete"
        return _fake_stereo_batch(32)[0]

    # Bypass the real DB: fake an artifact-id-returning insert_row and spy on
    # the lineage insert (imported dynamically from _common inside _persist_audio).
    monkeypatch.setattr(ArtifactStore, "insert_row", lambda self, record: 42)
    lineage_calls: list[tuple[int, str, str]] = []
    import lab.diffusion.pipelines._common as common

    monkeypatch.setattr(
        common,
        "_insert_lineage",
        lambda aid, parent, kind: lineage_calls.append((aid, parent, kind)),
    )

    result = foley.generate_foley(
        GenerationRequest(
            modality=Modality.AUDIO,
            prompt="glass shattering on concrete",
            model_id=entry.id,
        ),
        video_path="/tmp/clip.mp4",
        registry=Registry([entry]),
        store=store,
        cert_dir=str(tmp_path / "cert"),
        v2a_callable=_fake_v2a,
        video_parent_sha="deadbeef" * 8,
    )

    assert result.status is JobState.SUCCEEDED, result.error
    assert len(result.artifact_shas) == 1
    p = store.path_for(result.artifact_shas[0], "audio", "wav")
    assert p.exists()
    assert lineage_calls == [(42, "deadbeef" * 8, "foley")]


# ── tts.py ────────────────────────────────────────────────────────────────────
def test_tts_f5_tts_refuses_commercial_intent_via_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    _boom_gpu_lease(monkeypatch)
    reg = load_registry()
    f5_entry = reg.get("f5-tts")
    assert f5_entry.internal_only is True  # pinned expectation

    result = tts.narrate(
        GenerationRequest(
            modality=Modality.AUDIO, prompt="Hello, this is a test.", intent=Intent.COMMERCIAL
        ),
        tts.NarrationParams(engine=tts.TtsEngine.F5_TTS),
        registry=reg,
    )
    assert result.status is JobState.FAILED
    assert "internal_only" in (result.error or "")


def test_tts_f5_tts_succeeds_with_internal_intent_and_fake_pipeline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _stub_gpu(monkeypatch)
    store = ArtifactStore(root=tmp_path / "store")
    entry = _entry(
        id="f5-tts-fake", commercial_ok=False, internal_only=True, license_id="CC-BY-NC-4.0"
    )
    fake_pipe = lambda **_kwargs: np.zeros((1, 96), dtype=np.float32)  # noqa: E731

    result = tts.narrate(
        GenerationRequest(
            modality=Modality.AUDIO,
            prompt="Hello, this is a test.",
            model_id="f5-tts-fake",
            intent=Intent.INTERNAL,
        ),
        tts.NarrationParams(engine=tts.TtsEngine.F5_TTS),
        registry=Registry([entry]),
        store=store,
        cert_dir=str(tmp_path / "cert"),
        pipeline=fake_pipe,
    )
    assert result.status is JobState.SUCCEEDED, result.error
    assert len(result.artifact_shas) == 1


def test_tts_voice_clone_requires_consent_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    _boom_gpu_lease(monkeypatch)
    entry = _entry(id="chatterbox-fake")
    result = tts.narrate(
        GenerationRequest(
            modality=Modality.AUDIO,
            prompt="Hello there.",
            model_id="chatterbox-fake",
            consent_real_person=False,
        ),
        tts.NarrationParams(ref_audio_path=Path("/tmp/ref.wav")),
        registry=Registry([entry]),
    )
    assert result.status is JobState.FAILED
    assert "consent" in (result.error or "").lower()


def test_tts_voice_clone_with_consent_passes_through_to_pipeline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _stub_gpu(monkeypatch)
    store = ArtifactStore(root=tmp_path / "store")
    entry = _entry(id="chatterbox-fake")
    seen: dict[str, Any] = {}

    def _fake_pipe(
        *,
        text: str,
        ref_audio_path: str | None,
        num_inference_steps: Any,
        emotion_exaggeration: Any,
    ) -> Any:
        seen["ref_audio_path"] = ref_audio_path
        return np.zeros((1, 96), dtype=np.float32)

    result = tts.narrate(
        GenerationRequest(
            modality=Modality.AUDIO,
            prompt="Hello there.",
            model_id="chatterbox-fake",
            consent_real_person=True,
        ),
        tts.NarrationParams(ref_audio_path=Path("/tmp/ref.wav")),
        registry=Registry([entry]),
        store=store,
        cert_dir=str(tmp_path / "cert"),
        pipeline=_fake_pipe,
    )
    assert result.status is JobState.SUCCEEDED, result.error
    assert seen["ref_audio_path"] == "/tmp/ref.wav"


def test_tts_chatterbox_is_commercial_ok_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pinned expectation: Chatterbox (MIT) is the license-clean commercial default."""
    reg = load_registry()
    entry = reg.get("chatterbox")
    assert entry.commercial_ok is True
    assert entry.internal_only is False


def test_tts_chatterbox_commercial_intent_allowed_with_fake_pipeline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _stub_gpu(monkeypatch)
    store = ArtifactStore(root=tmp_path / "store")
    entry = _entry(id="chatterbox-fake", commercial_ok=True, internal_only=False)
    fake_pipe = lambda **_kwargs: np.zeros((1, 96), dtype=np.float32)  # noqa: E731

    result = tts.narrate(
        GenerationRequest(
            modality=Modality.AUDIO,
            prompt="Hello there.",
            model_id="chatterbox-fake",
            intent=Intent.COMMERCIAL,
        ),
        tts.NarrationParams(engine=tts.TtsEngine.CHATTERBOX),
        registry=Registry([entry]),
        store=store,
        cert_dir=str(tmp_path / "cert"),
        pipeline=fake_pipe,
    )
    assert result.status is JobState.SUCCEEDED, result.error


class _FakeRateAdapter:
    """A TtsAdapter that reports its own output rate, as the real adapters do."""

    def __init__(self, sample_rate: int | None) -> None:
        self.sample_rate = sample_rate

    def __call__(self, **_kwargs: Any) -> Any:
        return np.zeros((1, 96), dtype=np.float32)


def _narrate_with(
    adapter: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[JobState, ArtifactStore, str | None]:
    _stub_gpu(monkeypatch)
    store = ArtifactStore(root=tmp_path / "store")
    entry = _entry(id="chatterbox-fake", commercial_ok=True, internal_only=False)
    result = tts.narrate(
        GenerationRequest(
            modality=Modality.AUDIO,
            prompt="Hello there.",
            model_id="chatterbox-fake",
            intent=Intent.COMMERCIAL,
        ),
        tts.NarrationParams(engine=tts.TtsEngine.CHATTERBOX),
        registry=Registry([entry]),
        store=store,
        cert_dir=str(tmp_path / "cert"),
        pipeline=adapter,
    )
    sha = result.artifact_shas[0] if result.artifact_shas else None
    return result.status, store, sha


def _wav_framerate(store: ArtifactStore, sha: str) -> int:
    import wave

    with wave.open(str(store.path_for(sha, "audio", "wav")), "rb") as wav_file:
        return wav_file.getframerate()


def test_tts_prefers_the_rate_the_loaded_model_reports(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A model reporting a non-default rate must win over ``SAMPLE_RATE_HZ``.

    Writing the WAV header with the module default when the model actually
    emitted another rate yields an audibly pitch/speed-shifted clip that every
    duration/peak/RMS check still passes — so it is asserted, not eyeballed.
    """
    status, store, sha = _narrate_with(_FakeRateAdapter(48_000), monkeypatch, tmp_path)
    assert status is JobState.SUCCEEDED
    assert sha is not None
    assert _wav_framerate(store, sha) == 48_000


@pytest.mark.parametrize("reported", [None, "not-a-number"])
def test_tts_falls_back_to_default_rate_when_model_reports_none(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, reported: Any
) -> None:
    """An absent/garbage vendor rate must fall back, never crash or write 0 Hz."""
    status, store, sha = _narrate_with(_FakeRateAdapter(reported), monkeypatch, tmp_path)
    assert status is JobState.SUCCEEDED
    assert sha is not None
    assert _wav_framerate(store, sha) == tts.SAMPLE_RATE_HZ


def test_tts_plain_callable_adapter_without_sample_rate_still_works(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The Protocol only requires ``__call__`` — a bare callable must still persist."""
    status, _store, sha = _narrate_with(
        lambda **_k: np.zeros((1, 96), dtype=np.float32), monkeypatch, tmp_path
    )
    assert status is JobState.SUCCEEDED
    assert sha is not None


# ── non-diffusers-format repo diagnosis (the live blocker; see module docstrings)
@pytest.mark.parametrize(
    ("module", "expected_hint"),
    [
        (song, "acestep-v15-xl-turbo-diffusers"),
        (sfx, "stable-audio-open-1.0"),
    ],
)
def test_missing_model_index_is_explained_as_a_format_problem(
    module: Any, expected_hint: str
) -> None:
    """A non-diffusers repo must be diagnosed as a FORMAT problem, naming the fix.

    This was the live blocker until 2026-07-15: the originally-pinned audio
    checkpoints (acestep-v15-sft, stable-audio-open-small) ship no
    model_index.json, and diffusers reports that as an OSError "couldn't connect
    to huggingface.co" (offline) or a bare 404 (online) — both blaming the
    network for a repo-layout mismatch, which sent an earlier pass looking in
    entirely the wrong place. Both entries are now retired in favour of
    diffusers-native repos, but the diagnosis stays: it is what catches the next
    wrong-format pin, and it must name the working repo, not just the failure.
    """
    msg = module._not_diffusers_format_msg(
        "org/some-repo", RuntimeError("Entry Not Found ... /resolve/main/model_index.json")
    )
    assert "not in diffusers format" in msg
    assert "model_index.json" in msg
    assert expected_hint in msg


@pytest.mark.parametrize(
    ("module", "loader", "family"),
    [
        (song, "_load_ace_step_pipeline", "ace-step"),
        (sfx, "_load_stable_audio_pipeline", "stable-audio"),
    ],
)
def test_loader_applies_gpu_offload_posture_and_does_not_leave_pipe_on_cpu(
    module: Any, loader: str, family: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A freshly-loaded pipeline MUST get the accel/offload posture applied.

    Regression test for a bug that produced correct audio and so hid in plain
    sight: ``from_pretrained`` does no device placement, and neither loader
    moved the pipeline to the GPU. The 4 B ACE-Step DiT therefore ran entirely
    on the CPU *while holding a GPU lease* — observed on-box 2026-07-15 at
    765 MiB VRAM (i.e. desktop baseline) before the fix. Nothing failed; it was
    just absurdly slow and the lease was a lie.

    Asserting on ``enable_model_cpu_offload`` (accel.py's rung for a family with
    no policy entry) rather than on a bare ``.to("cuda")`` pins the *contract* —
    the pipeline is placed via the shared ADR-073 ladder — without this test
    owning accel.py's rung choice.
    """
    calls: list[str] = []
    fake_diffusers = types.ModuleType("diffusers")

    class _Pipe:
        def enable_model_cpu_offload(self) -> None:
            calls.append("cpu_offload")

        @classmethod
        def from_pretrained(cls, *_a: Any, **_k: Any) -> _Pipe:
            return cls()

    for attr in ("AceStepPipeline", "StableAudioPipeline"):
        setattr(fake_diffusers, attr, _Pipe)

    _install_fake_torch(monkeypatch)
    monkeypatch.setitem(sys.modules, "diffusers", fake_diffusers)
    pipe = getattr(module, loader)("org/some-repo", family=family)

    assert calls == ["cpu_offload"], (
        f"{loader} left the pipeline unplaced — it would run on the CPU under a held GPU lease"
    )
    assert isinstance(pipe, _Pipe)


@pytest.mark.parametrize("module", [song, sfx])
def test_unrelated_load_errors_are_not_swallowed_as_format_problems(module: Any) -> None:
    """Only ``model_index.json`` failures get the format diagnosis; others re-raise.

    Guards the ``if "model_index.json" not in str(exc): raise`` branch — a CUDA
    OOM or a 401 must not be relabelled as a repo-format issue.
    """
    fake_diffusers = types.ModuleType("diffusers")

    class _Boom:
        @staticmethod
        def from_pretrained(*_a: Any, **_k: Any) -> Any:
            raise RuntimeError("CUDA out of memory")

    for attr in ("AceStepPipeline", "StableAudioPipeline"):
        setattr(fake_diffusers, attr, _Boom)
    loader = getattr(module, f"_load_{'ace_step' if module is song else 'stable_audio'}_pipeline")

    with pytest.MonkeyPatch.context() as mp:
        _install_fake_torch(mp)
        mp.setitem(sys.modules, "diffusers", fake_diffusers)
        with pytest.raises(RuntimeError, match="CUDA out of memory"):
            loader("org/some-repo")


# ── WAV encoding (pure, no fakes needed) ──────────────────────────────────────
@pytest.mark.parametrize("module", [song, sfx, foley, tts])
def test_encode_wav_roundtrip(module: Any) -> None:
    import wave

    audio = np.zeros((2, 4410), dtype=np.float32)  # 0.1s stereo silence @ 44100
    data, duration_s = module._encode_wav(audio, 44_100)
    assert duration_s == pytest.approx(0.1)
    with wave.open(__import__("io").BytesIO(data), "rb") as wav_file:
        assert wav_file.getnchannels() == 2
        assert wav_file.getframerate() == 44_100
        assert wav_file.getnframes() == 4410
        assert wav_file.getsampwidth() == 2
