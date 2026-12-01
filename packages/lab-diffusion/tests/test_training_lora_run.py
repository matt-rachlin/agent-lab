"""CPU-only tests for lab.diffusion.training.lora_run.

The module shells out to a third-party trainer on the GPU, so nothing here touches
either: the lease, the probe and the subprocess are all injected. The load-bearing
case is :func:`test_run_training_waits_on_a_used_vram_ceiling_not_a_free_floor` —
the polarity bug that made "diffusion yields" (ADR-076 rule 1) a no-op in practice.
"""

from __future__ import annotations

import contextlib
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from lab.diffusion.training.lora_config import BaseFamily, LoRAKind, LoRATrainConfig
from lab.diffusion.training.lora_run import (
    AI_TOOLKIT_ENTRYPOINT,
    _subprocess_env,
    plan_training,
    run_training,
)


def _config(tmp_path: Path, steps: int = 200) -> LoRATrainConfig:
    return LoRATrainConfig.preset(
        name="test-lora",
        base_family=BaseFamily.SDXL,
        kind=LoRAKind.CHARACTER,
        dataset_folder=str(tmp_path / "ds"),
        output_folder=str(tmp_path / "out"),
        trigger_word="zt0nk",
        steps=steps,
    )


# ---------------------------------------------------------------------------
# plan_training — no GPU, no process
# ---------------------------------------------------------------------------
def test_plan_training_writes_config_and_builds_capped_dispatch(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    spec = plan_training(cfg, config_path=tmp_path / "cfg.yaml")

    assert (tmp_path / "cfg.yaml").is_file()
    assert spec.argv[1] == AI_TOOLKIT_ENTRYPOINT
    assert spec.argv[2] == str(tmp_path / "cfg.yaml")
    # ADR-076 rule 3: the dispatch is detached AND memory-capped, never bare.
    sysd = spec.systemd_run_argv
    assert "MemoryMax=40G" in sysd
    assert "MemorySwapMax=0" in sysd
    assert spec.pueue_dispatch().startswith("pueue add -g gpu -- ")
    assert "MemoryMax=40G" in spec.pueue_dispatch()


def test_plan_training_write_false_touches_no_disk(tmp_path: Path) -> None:
    plan_training(_config(tmp_path), config_path=tmp_path / "cfg.yaml", write=False)
    assert not (tmp_path / "cfg.yaml").exists()


# ---------------------------------------------------------------------------
# The child env — HF cache pinning (ADR-074 rule 6)
# ---------------------------------------------------------------------------
def test_subprocess_env_pins_hf_cache_to_the_diffusion_cache_on_home() -> None:
    env = _subprocess_env()
    # The trainer must resolve bases out of the /home diffusion cache, not
    # huggingface_hub's default (~/.cache/huggingface), where they are not.
    assert "huggingface-diffusion" in env["HF_HOME"]
    assert env["HF_HUB_CACHE"].endswith("/hub")
    assert not env["HF_HOME"].startswith("/data")
    # Repointing HF_HOME must not orphan the login token (gated repos 401).
    assert env["HF_TOKEN_PATH"]


# ---------------------------------------------------------------------------
# run_training — the yielding-tenant contract
# ---------------------------------------------------------------------------
class _Recorder:
    """Captures the kwargs run_training hands the lease + the probe."""

    def __init__(self) -> None:
        self.lease_kwargs: dict[str, Any] = {}
        self.wait_kwargs: dict[str, Any] = {}


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch) -> _Recorder:
    import lab.diffusion.training.lora_run as mod

    import lab.core.gpu_lease as gpu_lease_mod
    import lab.platform.gpu_probe as gpu_probe_mod

    rec = _Recorder()

    @contextlib.contextmanager
    def fake_lease(**kwargs: Any) -> Iterator[None]:
        rec.lease_kwargs = kwargs
        yield

    def fake_wait(**kwargs: Any) -> bool:
        rec.wait_kwargs = kwargs
        return True

    monkeypatch.setattr(gpu_lease_mod, "gpu_lease", fake_lease)
    monkeypatch.setattr(gpu_probe_mod, "wait_for_gpu_free", fake_wait)
    monkeypatch.setattr(mod, "_require_ai_toolkit", lambda *_a, **_k: None)
    monkeypatch.setattr(mod, "_run_subprocess", lambda *_a, **_k: (0, 200, 200))
    # labjobs is DURABLE (ADR-077): an unstubbed _make_job submits a real card to
    # Postgres on every test run, which then persists until an issuer clears it.
    # A test suite must not write to the live job registry.
    monkeypatch.setattr(mod, "_make_job", lambda *_a, **_k: mod._StubJob("test"))
    return rec


def test_run_training_waits_on_a_used_vram_ceiling_not_a_free_floor(
    tmp_path: Path, harness: _Recorder
) -> None:
    """REGRESSION: gpu_probe compares USED memory (``used <= threshold_mb``).

    Passing a free-VRAM floor (11000 on a 12 GB card) makes the wait vacuously
    true — ``used <= 11000`` holds even while a foreign tenant pins 7 GB — so the
    trainer starts on a busy card and OOMs. Observed live: with 7022 MB used,
    wait_for_gpu_free(threshold_mb=11000) returned True in 0.02s. The wait must be
    handed an idle-card ceiling, and it must NOT be the lease's reservation size.
    """
    run_training(_config(tmp_path), config_path=tmp_path / "cfg.yaml")

    threshold = harness.wait_kwargs["threshold_mb"]
    assert threshold == 2000
    # The card is 12288 MB: any ceiling near/above capacity can never gate.
    assert threshold < 12288 // 2, "a used-ceiling this high can never block a busy card"
    # The lease reservation and the probe ceiling are different quantities and
    # must not be wired from the same value.
    assert harness.lease_kwargs["vram_threshold_mb"] == 11000
    assert harness.wait_kwargs["threshold_mb"] != harness.lease_kwargs["vram_threshold_mb"]


def test_run_training_declares_reservation_and_holds_lease(
    tmp_path: Path, harness: _Recorder
) -> None:
    run_training(_config(tmp_path), config_path=tmp_path / "cfg.yaml", vram_reserve_mb=9000)
    assert harness.lease_kwargs["vram_threshold_mb"] == 9000
    assert harness.lease_kwargs["owner"] == "diffusion-train:test-lora"
    # We hold the authoritative lease, so the probe must not re-wait on it.
    assert harness.wait_kwargs["respect_lease"] is False


def test_run_training_raises_when_card_never_frees(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, harness: _Recorder
) -> None:
    """A card that never frees is a refusal, never a load onto a busy GPU."""
    import lab.platform.gpu_probe as gpu_probe_mod

    monkeypatch.setattr(gpu_probe_mod, "wait_for_gpu_free", lambda **_k: False)
    with pytest.raises(RuntimeError, match="did not free"):
        run_training(_config(tmp_path), config_path=tmp_path / "cfg.yaml")


def test_run_training_reports_log_path_for_diagnosis(tmp_path: Path, harness: _Recorder) -> None:
    res = run_training(_config(tmp_path), config_path=tmp_path / "cfg.yaml")
    assert res.succeeded
    assert res.log_path == tmp_path / "out" / "train.log"


def test_run_subprocess_captures_trainer_output_and_advances_bar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The trainer's stdout is the only diagnosis for a third-party crash."""
    import lab.diffusion.training.lora_run as mod

    log = tmp_path / "train.log"
    spec = plan_training(_config(tmp_path), config_path=tmp_path / "cfg.yaml")

    class _Bar:
        def __init__(self) -> None:
            self.seen: list[int] = []

        def update(self, step: int, message: str = "") -> None:
            self.seen.append(step)

    class _Proc:
        """A stand-in trainer: one progress line, then a traceback."""

        returncode = 1
        stdout = iter(["step 3/200 loss=0.1\n", "torch.OutOfMemoryError: CUDA out of memory\n"])

        def wait(self) -> int:
            return 1

    # lora_run does `import subprocess` and calls subprocess.Popen, so patching the
    # attribute on the shared module object is what it resolves at call time.
    monkeypatch.setattr(subprocess, "Popen", lambda *_a, **_k: _Proc())

    bar = _Bar()
    rc, last, total = mod._run_subprocess(spec, bar, log_path=log)

    assert rc == 1
    assert (last, total) == (3, 200)
    assert bar.seen == [3]
    # The failure reason survives on disk rather than being parsed and dropped.
    assert "OutOfMemoryError" in log.read_text()
