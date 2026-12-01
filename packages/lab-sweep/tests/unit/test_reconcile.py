"""Tests for sweep partial-run reconciliation (Codex EXPANSIONS sweep.py:163).

The DB walk is mocked with a fake cursor; the logic under test is the
expected-matrix vs present-rows diff, the done-wins-over-error dedup, and the
trace-drift classification (NULL pointer is drift; ``s3://`` URIs are assumed
present; local paths are stat'd).
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from lab.sweep.config import ExperimentRef, RunConfig, SweepConfig, TaskRef
from lab.sweep.runner.reconcile import _trace_present, reconcile_sweep


def _config(models: list[str], seeds: list[int]) -> SweepConfig:
    return SweepConfig(
        experiment=ExperimentRef(slug="EXP-TST", plan_path="docs/exp/EXP-TST.md"),
        tasks=TaskRef(suite="smoke"),
        models=models,
        configs=[RunConfig(name="base")],
        seeds=seeds,
    )


class _FakeCursor:
    def __init__(self, exp_row: tuple[Any, ...] | None, run_rows: list[tuple[Any, ...]]) -> None:
        self._exp_row = exp_row
        self._run_rows = run_rows
        self._last = ""

    def execute(self, sql: str, *_a: Any) -> None:
        self._last = sql

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._exp_row

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self._run_rows

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *_a: Any) -> None:
        return None


class _FakeConn:
    def __init__(self, cur: _FakeCursor) -> None:
        self._cur = cur

    def cursor(self) -> _FakeCursor:
        return self._cur

    def __enter__(self) -> _FakeConn:
        return self

    def __exit__(self, *_a: Any) -> None:
        return None


def _run(config: SweepConfig, exp_row, run_rows):  # type: ignore[no-untyped-def]
    conn = _FakeConn(_FakeCursor(exp_row, run_rows))
    with patch("lab.sweep.runner.reconcile.psycopg.connect", return_value=conn):
        return reconcile_sweep(config)


def test_trace_present_classification() -> None:
    assert _trace_present("s3://lab/runs/x/trace.jsonl") is True
    assert _trace_present(None) is False
    assert _trace_present("") is False
    assert _trace_present("/nonexistent/local/trace.jsonl") is False


def test_reconcile_unknown_experiment() -> None:
    rec = _run(_config(["m1"], [1, 2]), None, [])
    assert rec.experiment_found is False
    assert rec.expected == 2


def test_reconcile_counts_done_failed_missing() -> None:
    cfg = _config(["m1", "m2"], [1, 2])  # 4 expected cells
    rows = [
        ("m1", 1, "default", "done", "s3://lab/t1"),  # done + remote trace
        ("m1", 2, "default", "error", None),  # failed
        ("m2", 1, "default", "done", None),  # done but NO trace -> drift
        # (m2, 2) absent -> missing
    ]
    rec = _run(cfg, (7,), rows)
    assert rec.experiment_found is True
    assert rec.expected == 4
    assert rec.done == 2
    assert rec.failed == 1
    assert rec.missing == 1
    assert rec.trace_drift == 1
    assert not rec.clean
    incomplete = {(c.model, c.seed) for c in rec.incomplete}
    assert incomplete == {("m1", 2), ("m2", 2)}


def test_reconcile_done_wins_over_error() -> None:
    cfg = _config(["m1"], [1])
    rows = [
        ("m1", 1, "default", "error", None),
        ("m1", 1, "default", "done", "s3://lab/t"),  # retry succeeded
    ]
    rec = _run(cfg, (7,), rows)
    assert rec.done == 1
    assert rec.failed == 0
    assert rec.clean
