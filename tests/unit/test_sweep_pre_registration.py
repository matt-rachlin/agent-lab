"""Pre-registration enforcement is default-ON for `lab sweep run` (ADR-008).

The gate (`--enforce-pre-registration`) now defaults to True, so an
unregistered experiment slug is refused unless the operator either passes
`--exploratory` (which runs the sweep but stamps every run legacy) or
`--no-enforce-pre-registration` (which disables the gate outright).

These tests drive the Typer command with the DB-touching dependencies stubbed
so no psycopg connection or real sweep is needed.
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

import lab.cli.sweep as sweep_cli
from lab.cli.sweep import sweep_app
from lab.sweep.config import ExperimentRef, RunConfig, SweepConfig, TaskRef

runner = CliRunner()


def _make_spec() -> SweepConfig:
    return SweepConfig(
        experiment=ExperimentRef(slug="pre-reg-test"),
        tasks=TaskRef(suite="smoke", slugs=["arith-01"]),
        models=["qwen3-14b-q4"],
        configs=[RunConfig(name="default")],
        seeds=[0],
    )


@pytest.fixture
def stub_cli(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
    """Stub load_sweep / locked_high / run_sweep; capture run_sweep kwargs."""
    calls: dict[str, Any] = {"run_sweep_kwargs": None}

    monkeypatch.setattr(sweep_cli, "load_sweep", lambda _p: _make_spec())

    def _fake_run_sweep(spec: SweepConfig, **kwargs: Any) -> dict[str, Any]:
        calls["run_sweep_kwargs"] = kwargs
        return {"total": 0, "executed": 0, "errors": 0}

    monkeypatch.setattr(sweep_cli, "run_sweep", _fake_run_sweep)

    # locked_high is imported lazily inside sweep_run from lab.core.gpu_clock.
    import lab.core.gpu_clock as gpu_clock

    monkeypatch.setattr(gpu_clock, "locked_high", contextlib.nullcontext)

    key_file = tmp_path / "litellm-master-key"
    key_file.write_text("test-key\n")
    config = tmp_path / "sweep.yaml"
    config.write_text("experiment:\n  slug: pre-reg-test\n")
    calls["key_file"] = key_file
    calls["config"] = config
    return calls


def _set_pre_registered(monkeypatch: pytest.MonkeyPatch, value: bool) -> None:
    monkeypatch.setattr(sweep_cli, "is_pre_registered", lambda _slug: value)


def test_unregistered_refused_by_default(
    monkeypatch: pytest.MonkeyPatch, stub_cli: dict[str, Any]
) -> None:
    """Default enforcement ON: an unregistered slug exits non-zero and never
    calls run_sweep."""
    _set_pre_registered(monkeypatch, False)
    result = runner.invoke(
        sweep_app,
        ["run", str(stub_cli["config"]), "--key-file", str(stub_cli["key_file"])],
    )
    assert result.exit_code == 2
    assert "not pre-registered" in result.stdout
    assert stub_cli["run_sweep_kwargs"] is None


def test_registered_runs_by_default(
    monkeypatch: pytest.MonkeyPatch, stub_cli: dict[str, Any]
) -> None:
    """A pre-registered slug runs, not exploratory (legacy stamp off)."""
    _set_pre_registered(monkeypatch, True)
    result = runner.invoke(
        sweep_app,
        ["run", str(stub_cli["config"]), "--key-file", str(stub_cli["key_file"])],
    )
    assert result.exit_code == 0, result.stdout
    assert stub_cli["run_sweep_kwargs"]["exploratory"] is False


def test_exploratory_bypasses_gate_and_stamps_legacy(
    monkeypatch: pytest.MonkeyPatch, stub_cli: dict[str, Any]
) -> None:
    """--exploratory runs an unregistered sweep and threads exploratory=True
    (which the runner turns into a legacy stamp)."""
    _set_pre_registered(monkeypatch, False)
    result = runner.invoke(
        sweep_app,
        [
            "run",
            str(stub_cli["config"]),
            "--exploratory",
            "--key-file",
            str(stub_cli["key_file"]),
        ],
    )
    assert result.exit_code == 0, result.stdout
    assert "exploratory" in result.stdout.lower()
    assert stub_cli["run_sweep_kwargs"]["exploratory"] is True


def test_no_enforce_flag_disables_gate(
    monkeypatch: pytest.MonkeyPatch, stub_cli: dict[str, Any]
) -> None:
    """--no-enforce-pre-registration runs an unregistered sweep WITHOUT the
    legacy stamp (the gate is simply off; the run is not marked exploratory)."""
    _set_pre_registered(monkeypatch, False)
    result = runner.invoke(
        sweep_app,
        [
            "run",
            str(stub_cli["config"]),
            "--no-enforce-pre-registration",
            "--key-file",
            str(stub_cli["key_file"]),
        ],
    )
    assert result.exit_code == 0, result.stdout
    assert stub_cli["run_sweep_kwargs"]["exploratory"] is False
