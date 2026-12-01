"""Unit tests for `lab.platform.usage_trace` — per-call usage sink + rollup.

* :func:`aggregate_rows` correctness over synthetic rows (actor + stage
  grouping, percentiles, cost share, ``None`` bucketing) — no DB.
* :func:`record_usage` / :func:`profile_by_actor` / :func:`profile_by_stage`
  round-trip over a fake psycopg connection.
* Soft-degrade to ``False`` / ``[]`` when the DB is unreachable.
* :func:`record_completion` usage extraction + :func:`usage_context` threading.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
import pytest

from lab.platform.usage_trace import (
    LLMCallUsage,
    aggregate_rows,
    current_usage_context,
    profile_by_actor,
    profile_by_stage,
    record_completion,
    record_usage,
    usage_context,
    usage_trace_enabled,
)

_SELECT_COLS = (
    "actor",
    "stage",
    "elapsed_ms",
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "cost_usd_micros",
)


# --------------------------------------------------------------------------- #
# fake psycopg connection (INSERT append + scoped SELECT)
# --------------------------------------------------------------------------- #


class _FakeCursor:
    def __init__(self, conn: _FakeConn) -> None:
        self._conn = conn
        self._result: list[tuple[Any, ...]] = []

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        norm = re.sub(r"\s+", " ", sql).strip()
        if norm.startswith("INSERT INTO llm_call_trace"):
            cols = (
                "trace_id",
                "run_id",
                "actor",
                "stage",
                "model",
                "layer",
                "prompt_tokens",
                "completion_tokens",
                "total_tokens",
                "cost_usd_micros",
                "elapsed_ms",
                "purpose",
            )
            self._conn.rows.append(dict(zip(cols, params, strict=True)))
            return
        if norm.startswith("SELECT actor, stage, elapsed_ms"):
            # Apply the WHERE run_id/trace_id filter in param order.
            run_id = trace_id = None
            plist = list(params)
            if "run_id = %s" in norm:
                run_id = plist.pop(0)
            if "trace_id = %s" in norm:
                trace_id = plist.pop(0)
            self._result = [
                tuple(r.get(c) for c in _SELECT_COLS)
                for r in self._conn.rows
                if (run_id is None or r.get("run_id") == run_id)
                and (trace_id is None or r.get("trace_id") == trace_id)
            ]
            return
        raise AssertionError(f"unexpected SQL: {norm}")

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._result)


class _FakeConn:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []
        self.committed = False

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self)

    def commit(self) -> None:
        self.committed = True

    def __enter__(self) -> _FakeConn:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


@pytest.fixture
def fake_conn(monkeypatch: pytest.MonkeyPatch) -> _FakeConn:
    conn = _FakeConn()

    @contextmanager
    def _connect(*_a: Any, **_kw: Any) -> Iterator[_FakeConn]:
        yield conn

    monkeypatch.setattr("lab.platform.usage_trace.psycopg.connect", _connect)
    return conn


# --------------------------------------------------------------------------- #
# 1. usage_trace_enabled
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("value", ["1", "true", "YES", "on", " On "])
def test_usage_trace_enabled_truthy(value: str) -> None:
    assert usage_trace_enabled(value)


@pytest.mark.parametrize("value", ["", "0", "false", "no", "off", "maybe"])
def test_usage_trace_enabled_falsey(value: str) -> None:
    assert not usage_trace_enabled(value)


# --------------------------------------------------------------------------- #
# 2. cost conversion
# --------------------------------------------------------------------------- #


def test_cost_micros_conversion() -> None:
    assert (
        LLMCallUsage(actor="a", model="m", layer="cloud", cost_usd=0.0123).cost_usd_micros == 12300
    )
    # negative cost clamps to 0 (defensive)
    assert LLMCallUsage(actor="a", model="m", layer="cloud", cost_usd=-1.0).cost_usd_micros == 0


# --------------------------------------------------------------------------- #
# 3. aggregate_rows — pure, no DB
# --------------------------------------------------------------------------- #


def _row(actor: str, stage: str | None, ms: int, tot: int, cost_micros: int) -> dict[str, Any]:
    return {
        "actor": actor,
        "stage": stage,
        "elapsed_ms": ms,
        "prompt_tokens": tot // 2,
        "completion_tokens": tot - tot // 2,
        "total_tokens": tot,
        "cost_usd_micros": cost_micros,
    }


def test_aggregate_by_actor_groups_and_sums() -> None:
    rows = [
        _row("agent:critic", "critic", 100, 10, 1000),
        _row("agent:critic", "critic", 300, 20, 3000),
        _row("agent:planner", "planner", 50, 5, 500),
    ]
    rollups = aggregate_rows(rows, key="actor")
    by_key = {r.key: r for r in rollups}
    assert set(by_key) == {"agent:critic", "agent:planner"}
    critic = by_key["agent:critic"]
    assert critic.call_count == 2
    assert critic.total_tokens == 30
    assert critic.total_cost_usd == pytest.approx(0.004)  # (1000+3000) micros
    assert critic.avg_latency_ms == pytest.approx(200.0)
    assert critic.max_latency_ms == 300.0
    # cost share across the whole scope: critic 4000 / 4500 total
    assert critic.cost_share == pytest.approx(4000 / 4500)
    # sorted by descending total cost -> critic first
    assert rollups[0].key == "agent:critic"


def test_aggregate_by_stage_and_none_bucket() -> None:
    rows = [
        _row("agent:x", "retriever", 10, 1, 100),
        _row("agent:x", None, 20, 2, 200),  # call outside any stage
    ]
    rollups = aggregate_rows(rows, key="stage")
    keys = {r.key for r in rollups}
    assert keys == {"retriever", "(none)"}


def test_aggregate_p95_linear_interpolation() -> None:
    rows = [_row("a", "s", ms, 1, 0) for ms in range(1, 101)]  # 1..100
    (rollup,) = aggregate_rows(rows, key="actor")
    # numpy-style linear interpolation of the 95th percentile of 1..100
    assert rollup.p95_latency_ms == pytest.approx(95.05)


def test_aggregate_empty() -> None:
    assert aggregate_rows([], key="actor") == []


# --------------------------------------------------------------------------- #
# 4. record_usage + rollup round-trip over the fake conn
# --------------------------------------------------------------------------- #


def test_record_and_profile_by_actor_roundtrip(fake_conn: _FakeConn) -> None:
    assert record_usage(
        LLMCallUsage(
            actor="agent:critic",
            model="glm-5.2-cloud",
            layer="cloud",
            total_tokens=30,
            cost_usd=0.004,
            elapsed_ms=200,
            run_id="run-1",
            trace_id="trace-1",
            stage="critic",
        ),
        conn=fake_conn,
    )
    assert record_usage(
        LLMCallUsage(
            actor="agent:planner",
            model="glm-5.2-cloud",
            layer="cloud",
            total_tokens=5,
            cost_usd=0.0005,
            elapsed_ms=50,
            run_id="run-1",
            trace_id="trace-1",
            stage="planner",
        ),
        conn=fake_conn,
    )
    # a call from a DIFFERENT run must not leak into the run-1 rollup
    record_usage(
        LLMCallUsage(actor="agent:critic", model="m", layer="cloud", run_id="run-2"),
        conn=fake_conn,
    )

    actor_rollup = profile_by_actor(run_id="run-1", conn=fake_conn)
    keys = {r.key for r in actor_rollup}
    assert keys == {"agent:critic", "agent:planner"}
    critic = next(r for r in actor_rollup if r.key == "agent:critic")
    assert critic.call_count == 1
    assert critic.total_cost_usd == pytest.approx(0.004)

    stage_rollup = profile_by_stage(trace_id="trace-1", conn=fake_conn)
    assert {r.key for r in stage_rollup} == {"critic", "planner"}


# --------------------------------------------------------------------------- #
# 5. soft-degrade when DB absent
# --------------------------------------------------------------------------- #


def test_record_usage_soft_degrades(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*_a: Any, **_kw: Any) -> Any:
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr("lab.platform.usage_trace.psycopg.connect", _boom)
    assert record_usage(LLMCallUsage(actor="a", model="m", layer="local")) is False


def test_profile_soft_degrades(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*_a: Any, **_kw: Any) -> Any:
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr("lab.platform.usage_trace.psycopg.connect", _boom)
    assert profile_by_actor(run_id="x") == []
    assert profile_by_stage(trace_id="y") == []


# --------------------------------------------------------------------------- #
# 6. record_completion extraction + usage_context threading
# --------------------------------------------------------------------------- #


def test_record_completion_extracts_usage_and_context(fake_conn: _FakeConn) -> None:
    response = {
        "usage": {
            "prompt_tokens": 12,
            "completion_tokens": 8,
            "total_tokens": 20,
            "cost_usd": 0.002,
        }
    }
    with usage_context(stage="verifier", trace_id="t-9", run_id="r-9"):
        assert record_completion(
            actor="agent:verifier",
            model="qwen3-coder-480b-cloud",
            layer="cloud",
            response=response,
            elapsed_sec=1.5,
            purpose="verify",
            conn=fake_conn,
        )
    (row,) = fake_conn.rows
    assert row["actor"] == "agent:verifier"
    assert row["stage"] == "verifier"
    assert row["trace_id"] == "t-9"
    assert row["run_id"] == "r-9"
    assert row["total_tokens"] == 20
    assert row["elapsed_ms"] == 1500
    assert row["cost_usd_micros"] == 2000


def test_record_completion_missing_usage_defaults_zero(fake_conn: _FakeConn) -> None:
    assert record_completion(
        actor="a",
        model="m",
        layer="local",
        response={},  # no usage key
        elapsed_sec=0.25,
        conn=fake_conn,
    )
    (row,) = fake_conn.rows
    assert row["total_tokens"] == 0
    assert row["cost_usd_micros"] == 0
    assert row["elapsed_ms"] == 250
    assert row["stage"] is None  # no ambient context


def test_usage_context_nesting_and_reset() -> None:
    assert current_usage_context() == {"stage": None, "trace_id": None, "run_id": None}
    with usage_context(trace_id="t", run_id="r"):
        assert current_usage_context() == {"stage": None, "trace_id": "t", "run_id": "r"}
        with usage_context(stage="inner"):
            # inner inherits trace_id/run_id, adds stage
            assert current_usage_context() == {"stage": "inner", "trace_id": "t", "run_id": "r"}
        assert current_usage_context() == {"stage": None, "trace_id": "t", "run_id": "r"}
    assert current_usage_context() == {"stage": None, "trace_id": None, "run_id": None}
