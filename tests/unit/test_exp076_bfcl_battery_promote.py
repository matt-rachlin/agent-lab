"""GPU-free tests for the EXP-076 BFCL promotion driver."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from lab.platform.verifier import BatteryConfig, BatteryResult

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "exp076_bfcl_battery_promote.py"
_SPEC = importlib.util.spec_from_file_location("exp076_bfcl_battery_promote", _SCRIPT)
assert _SPEC is not None
assert _SPEC.loader is not None
driver = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = driver
_SPEC.loader.exec_module(driver)


def _result(**overrides: object) -> BatteryResult:
    values: dict[str, object] = {
        "n_seeds": 16,
        "seed_effect_holds": True,
        "n_prompt_variants": 5,
        "variant_effect_holds": True,
        "n_regrade_paths": 2,
        "regraders_agree": True,
        "anchors_per_class": {"tool_tuned": 2, "general": 2},
        "anchor_consistent": True,
    }
    values.update(overrides)
    return BatteryResult(**values)  # type: ignore[arg-type]


def test_run_id_resolution_uses_exp076_slug_and_subject() -> None:
    cursor = MagicMock()
    cursor.fetchall.return_value = [("run-b",), ("run-c",)]
    cursor.__enter__.return_value = cursor
    cursor.__exit__.return_value = False
    conn = MagicMock()
    conn.cursor.return_value = cursor

    assert driver.resolve_run_id(conn) == "run-b"
    query, params = cursor.execute.call_args.args
    assert "experiment_runs" in query
    assert "r.status='done'" in query
    assert params == ("EXP-076-BFCL-AST-LOCAL", "qwen3-8b")


def test_run_set_resolution_returns_full_arm() -> None:
    cursor = MagicMock()
    cursor.fetchall.return_value = [("run-a",), ("run-b",), ("run-c",)]
    cursor.__enter__.return_value = cursor
    cursor.__exit__.return_value = False
    conn = MagicMock()
    conn.cursor.return_value = cursor

    assert driver.resolve_run_set(conn) == ["run-a", "run-b", "run-c"]


def test_run_set_resolution_rejects_missing_candidate() -> None:
    cursor = MagicMock()
    cursor.fetchall.return_value = []
    cursor.__enter__.return_value = cursor
    cursor.__exit__.return_value = False
    conn = MagicMock()
    conn.cursor.return_value = cursor

    with pytest.raises(RuntimeError, match="no completed, non-verified run"):
        driver.resolve_run_set(conn)


def test_anchor_scheme_is_non_circular_and_meets_floor() -> None:
    cfg = BatteryConfig()
    driver.assert_battery_floor(cfg)

    anchors = [
        anchor for class_anchors in driver.ANCHORS_BY_CLASS.values() for anchor in class_anchors
    ]
    assert driver.SUBJECT == "qwen3-8b"
    assert driver.SUBJECT not in anchors
    assert len(driver.ANCHORS_BY_CLASS) >= 2
    assert all(len(class_anchors) >= 2 for class_anchors in driver.ANCHORS_BY_CLASS.values())
    assert driver.N_SEEDS >= 16
    assert driver.N_PROMPT_VARIANTS >= 5
    assert driver.N_REGRADE_PATHS >= 2


def test_dry_run_resolves_set_and_prints_without_gpu(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cursor = MagicMock()
    cursor.fetchall.return_value = [("run-a",), ("run-b",), ("run-c",)]
    cursor.__enter__.return_value = cursor
    cursor.__exit__.return_value = False
    conn = MagicMock()
    conn.cursor.return_value = cursor
    conn.__enter__.return_value = conn
    conn.__exit__.return_value = False
    monkeypatch.setattr(driver, "get_settings", lambda: SimpleNamespace(pg_dsn="unused"))
    monkeypatch.setattr(driver.psycopg, "connect", lambda _dsn: conn)

    def gpu_must_not_run(**_kwargs: object) -> BatteryResult:
        raise AssertionError("dry-run invoked the GPU battery")

    def transition_must_not_run(*_args: object, **_kwargs: object) -> str:
        raise AssertionError("dry-run recorded a trust transition")

    monkeypatch.setattr(driver, "run_bfcl_battery", gpu_must_not_run)
    monkeypatch.setattr(driver, "record_transition", transition_must_not_run)

    assert driver.main(["--dry-run"]) == 0
    output = capsys.readouterr().out
    assert "resolved_run_count=3" in output
    assert "floor_assertion=PASS" in output
    assert "subject_excluded_from_anchors=True" in output
    assert "gpu_battery=SKIPPED transition_recorded=NONE" in output
    assert "runs_in_scope=3" in output
    assert "validity_passed -> verification_attempted -> verified" in output
    conn.rollback.assert_called_once()
    conn.commit.assert_not_called()


def test_holds_records_two_hop_transition_in_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transitions: list[str] = []
    monkeypatch.setattr(driver, "run_bfcl_battery", lambda **_kwargs: _result())
    monkeypatch.setattr(
        driver,
        "record_transition",
        lambda _run_id, to_level, **_kwargs: transitions.append(to_level),
    )

    result = driver.promote(["run-holds"], conn=MagicMock())

    assert result.outcome == "holds"
    assert driver.recorded_transition(result) == "verified"
    # Two hops, in ladder order: validity_passed -> verification_attempted -> verified.
    assert transitions == ["verification_attempted", "verified"]


def test_non_holds_stops_at_verification_attempted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transitions: list[str] = []
    monkeypatch.setattr(driver, "run_bfcl_battery", lambda **_kwargs: _result(n_seeds=15))
    monkeypatch.setattr(
        driver,
        "record_transition",
        lambda _run_id, to_level, **_kwargs: transitions.append(to_level),
    )

    result = driver.promote(["run-inconclusive"], conn=MagicMock())

    assert result.outcome == "inconclusive"
    assert driver.recorded_transition(result) == "verification_attempted"
    assert transitions == ["verification_attempted"]


def test_promotion_scope_covers_full_run_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(driver, "run_bfcl_battery", lambda **_kwargs: _result())
    monkeypatch.setattr(
        driver,
        "record_transition",
        lambda run_id, to_level, **_kwargs: calls.append((run_id, to_level)),
    )

    runs = ["r1", "r2", "r3"]
    result = driver.promote(runs, conn=MagicMock())

    assert result.outcome == "holds"
    # Every run gets the two-hop ladder — the scoreboard aggregates over the full set.
    assert calls == [
        ("r1", "verification_attempted"),
        ("r1", "verified"),
        ("r2", "verification_attempted"),
        ("r2", "verified"),
        ("r3", "verification_attempted"),
        ("r3", "verified"),
    ]
    assert len(calls) == 2 * len(runs)


def test_battery_runs_once_regardless_of_run_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    battery_calls: list[int] = []

    def counting_battery(**_kwargs: object) -> BatteryResult:
        battery_calls.append(1)
        return _result()

    monkeypatch.setattr(driver, "run_bfcl_battery", counting_battery)
    monkeypatch.setattr(driver, "record_transition", lambda *_args, **_kwargs: None)

    driver.promote(["r1", "r2", "r3"], conn=MagicMock())

    # The battery is per-arm; it must not re-run once per cell.
    assert len(battery_calls) == 1


def test_promote_uses_exp076_actor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    actors: list[str] = []
    monkeypatch.setattr(driver, "run_bfcl_battery", lambda **_kwargs: _result())
    monkeypatch.setattr(
        driver,
        "record_transition",
        lambda _run_id, _to_level, *, actor, **_kwargs: actors.append(actor),
    )

    driver.promote(["run-holds"], conn=MagicMock())

    assert set(actors) == {"system:verifier:battery:exp076"}
