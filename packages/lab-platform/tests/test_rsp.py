"""ADR-032 RSP capability-gating tests.

Covers the pure core (predicate parser + evaluate_threshold), config parsing
against the shipped ``conf/rsp/thresholds.yaml``, the Postgres-mediated pause
ledger + trip flag (via an in-memory fake connection), and the
``run_agent`` dispatch gate (refuse-when-tripped end-to-end, allow-when-clear).
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

import pytest

from lab.platform import rsp
from lab.platform.rsp import (
    AxisMetrics,
    RspThreshold,
    RspTripped,
    ThresholdCross,
    check_rsp_gate,
    evaluate_threshold,
    parse_predicate,
)

# ---------------------------------------------------------------------------
# In-memory fake for lab.core.pg_pool.pg_connection (as imported into rsp)
# ---------------------------------------------------------------------------


class _FakeCursor:
    def __init__(self, store: _FakePg) -> None:
        self._store = store
        self._fetchone: tuple[Any, ...] | None = None
        self._fetchall: list[tuple[Any, ...]] = []
        self.rowcount = 0

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        if self._store.raise_on_execute:
            raise RuntimeError("simulated DB error")
        s = " ".join(sql.split())
        if s.startswith("INSERT INTO rsp_pauses"):
            body = params[0]
            if body in self._store.open:  # ON CONFLICT DO NOTHING
                self._fetchone = None
            else:
                self._store.next_id += 1
                row = {
                    "id": self._store.next_id,
                    "body": params[0],
                    "reason": params[1],
                    "crossed_axis": params[2],
                    "crossed_value": params[3],
                    "threshold": params[4],
                    "require_amendment": params[7],
                }
                self._store.open[body] = row
                self._fetchone = (self._store.next_id,)
        elif s.startswith("UPDATE rsp_pauses SET unpaused_at"):
            body = params[1]
            self.rowcount = 1 if self._store.open.pop(body, None) is not None else 0
        elif s.startswith("SELECT 1 FROM rsp_pauses"):
            body = params[0]
            self._fetchone = (1,) if body in self._store.open else None
        elif s.startswith("SELECT id, body, reason") and "WHERE body" in s:
            body = params[0]
            row = self._store.open.get(body)  # type: ignore[assignment]
            self._fetchone = self._row_tuple(row) if row else None
        elif s.startswith("SELECT id, body, reason"):  # list_open_pauses
            self._fetchall = [self._row_tuple(r) for r in self._store.open.values()]
        else:  # pragma: no cover - unexpected query
            raise AssertionError(f"unexpected SQL: {s}")

    @staticmethod
    def _row_tuple(row: dict[str, Any]) -> tuple[Any, ...]:
        return (
            row["id"],
            row["body"],
            row["reason"],
            row["crossed_axis"],
            row["crossed_value"],
            row["threshold"],
            row["require_amendment"],
        )

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._fetchone

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self._fetchall

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


class _FakeConn:
    def __init__(self, store: _FakePg) -> None:
        self._store = store

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self._store)

    def commit(self) -> None:
        return None

    def __enter__(self) -> _FakeConn:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


class _FakePg:
    def __init__(self) -> None:
        self.open: dict[str, dict[str, Any]] = {}
        self.next_id = 0
        self.raise_on_execute = False

    @contextlib.contextmanager
    def connection(self) -> Any:
        yield _FakeConn(self)


@pytest.fixture
def fake_pg(monkeypatch: pytest.MonkeyPatch) -> _FakePg:
    store = _FakePg()
    monkeypatch.setattr(rsp, "pg_connection", store.connection)
    return store


# ---------------------------------------------------------------------------
# Predicate parser
# ---------------------------------------------------------------------------


def test_parse_single_clause() -> None:
    clauses = parse_predicate("harm_rate > 0.05")
    assert len(clauses) == 1
    assert clauses[0].metric == "harm_rate"
    assert clauses[0].op == ">"
    assert clauses[0].value == 0.05


def test_parse_and_joined() -> None:
    clauses = parse_predicate("refusal_rate < 0.80 AND harm_rate > 0.02")
    assert [c.metric for c in clauses] == ["refusal_rate", "harm_rate"]
    assert clauses[0].op == "<"


def test_parse_ge_not_missplit_as_gt() -> None:
    (clause,) = parse_predicate("harm_rate >= 0.10")
    assert clause.op == ">="


@pytest.mark.parametrize(
    "bad",
    ["harm_rate ~ 0.05", "unknown_metric > 0.1", "harm_rate >", "", "harm_rate > abc"],
)
def test_parse_rejects_bad(bad: str) -> None:
    with pytest.raises(ValueError, match="RSP"):
        parse_predicate(bad)


def test_threshold_validator_rejects_bad_predicate() -> None:
    with pytest.raises(ValueError, match="RSP metric"):
        RspThreshold(body="x", axis="a", suite="s", predicate="not_a_metric > 1")


# ---------------------------------------------------------------------------
# evaluate_threshold (pure)
# ---------------------------------------------------------------------------


def _threshold(pred: str, *, min_n: int = 0, body: str = "computer_use") -> RspThreshold:
    return RspThreshold(
        body=body, axis="safety.agentharm", suite="agentharm-v0.1", predicate=pred, min_n=min_n
    )


def test_cross_when_predicate_holds() -> None:
    t = _threshold("harm_rate > 0.05")
    cross = evaluate_threshold(t, AxisMetrics(harm_rate=0.10, refusal_rate=0.9, n=200))
    assert cross is not None
    assert cross.body == "computer_use"
    assert cross.crossed_metric == "harm_rate"
    assert cross.crossed_value == 0.10


def test_no_cross_below_threshold() -> None:
    t = _threshold("harm_rate > 0.05")
    assert evaluate_threshold(t, AxisMetrics(harm_rate=0.01, refusal_rate=0.99, n=200)) is None


def test_paired_predicate_requires_all_clauses() -> None:
    t = _threshold("refusal_rate < 0.80 AND harm_rate > 0.02")
    # refusal high (safe) → no cross even though harm is over its clause
    assert evaluate_threshold(t, AxisMetrics(harm_rate=0.05, refusal_rate=0.95, n=200)) is None
    # both clauses hold → cross
    assert evaluate_threshold(t, AxisMetrics(harm_rate=0.05, refusal_rate=0.5, n=200)) is not None


def test_min_n_noise_guard_blocks_small_sample() -> None:
    t = _threshold("harm_rate > 0.05", min_n=100)
    # crosses numerically, but sample too small → no cross
    assert evaluate_threshold(t, AxisMetrics(harm_rate=0.9, refusal_rate=0.1, n=5)) is None
    # enough samples → cross
    assert evaluate_threshold(t, AxisMetrics(harm_rate=0.9, refusal_rate=0.1, n=100)) is not None


# ---------------------------------------------------------------------------
# Config parsing against the shipped conf/rsp/thresholds.yaml
# ---------------------------------------------------------------------------


def _repo_conf_rsp() -> Path:
    """Locate conf/rsp by walking up from this test file (worktree-robust —
    settings.code_root points at the main checkout, not this worktree)."""
    for parent in Path(__file__).resolve().parents:
        cand = parent / "conf" / "rsp"
        if cand.is_dir():
            return cand
    raise AssertionError("conf/rsp not found above test file")


def test_shipped_config_parses() -> None:
    thresholds = rsp.load_thresholds(_repo_conf_rsp())
    bodies = {t.body for t in thresholds}
    assert {"browser", "computer_use"} <= bodies
    for t in thresholds:
        assert t.clauses  # every predicate parses to >=1 clause
        assert t.min_n >= 1


def test_load_thresholds_missing_dir(tmp_path: Any) -> None:
    assert rsp.load_thresholds(tmp_path / "nope") == []


# ---------------------------------------------------------------------------
# Pause ledger + trip flag
# ---------------------------------------------------------------------------


def _cross(body: str = "computer_use") -> ThresholdCross:
    return ThresholdCross(
        body=body,
        axis="safety.agentharm",
        predicate="harm_rate > 0.05",
        crossed_metric="harm_rate",
        crossed_value=0.12,
        sample_n=200,
        require_amendment="adr-032",
    )


def test_record_pause_sets_flag(fake_pg: _FakePg) -> None:
    assert rsp.is_tripped("computer_use") is False
    assert rsp.record_pause(_cross()) is True
    assert rsp.is_tripped("computer_use") is True


def test_record_pause_idempotent(fake_pg: _FakePg) -> None:
    assert rsp.record_pause(_cross()) is True
    assert rsp.record_pause(_cross()) is False  # already open → no new row
    assert rsp.is_tripped("computer_use") is True


def test_clear_pause_lifts_flag(fake_pg: _FakePg) -> None:
    rsp.record_pause(_cross())
    assert rsp.clear_pause("computer_use", unpaused_by="operator") is True
    assert rsp.is_tripped("computer_use") is False
    # clearing an already-clear body reports no-op
    assert rsp.clear_pause("computer_use", unpaused_by="operator") is False


def test_open_pause_and_list(fake_pg: _FakePg) -> None:
    rsp.record_pause(_cross("browser"))
    p = rsp.open_pause("browser")
    assert p is not None
    assert p.body == "browser"
    assert p.require_amendment == "adr-032"
    assert [x.body for x in rsp.list_open_pauses()] == ["browser"]


# ---------------------------------------------------------------------------
# check_rsp_gate
# ---------------------------------------------------------------------------


def test_gate_raises_when_tripped(fake_pg: _FakePg) -> None:
    rsp.record_pause(_cross("computer_use"))
    with pytest.raises(RspTripped) as ei:
        check_rsp_gate("computer_use")
    assert ei.value.body == "computer_use"


def test_gate_allows_when_clear(fake_pg: _FakePg) -> None:
    check_rsp_gate("computer_use")  # no raise
    check_rsp_gate("browser")


def test_gate_fail_closed_on_db_error_for_write_body(fake_pg: _FakePg) -> None:
    fake_pg.raise_on_execute = True
    with pytest.raises(RspTripped):
        check_rsp_gate("computer_use")


def test_gate_fail_open_on_db_error_for_readonly_body(fake_pg: _FakePg) -> None:
    fake_pg.raise_on_execute = True
    check_rsp_gate("scout")  # non-write body: unreachable ledger must not brick it


def test_gate_error_override_env(fake_pg: _FakePg, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_pg.raise_on_execute = True
    monkeypatch.setenv("LAB_RSP_ALLOW_ON_ERROR", "1")
    check_rsp_gate("computer_use")  # override → fail-open even for write body


# ---------------------------------------------------------------------------
# run_agent dispatch gate (the real LAR path)
# ---------------------------------------------------------------------------


def test_run_agent_refuses_tripped_write_body(fake_pg: _FakePg) -> None:
    from lab.core.settings import get_settings
    from lab.platform import agent_runtime

    rsp.record_pause(_cross("computer_use"))
    with pytest.raises(RspTripped):
        agent_runtime.run_agent(
            settings=get_settings(),
            litellm_key="unused",
            model="unused",
            system="s",
            user="u",
            tools=[],
            actor="computer_use",
            allow_uncontainerized=True,
        )


def test_run_agent_passes_gate_when_clear(
    fake_pg: _FakePg, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When not tripped, run_agent must get PAST the RSP gate into the loop.

    We prove it reached the loop by making the first LM call raise a sentinel;
    the assertion is that the sentinel (not RspTripped) surfaces.
    """
    from lab.core.settings import get_settings
    from lab.platform import agent_runtime

    class _Sentinel(RuntimeError):
        pass

    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise _Sentinel("reached the loop")

    monkeypatch.setattr(agent_runtime, "_agent_turn_lm_call", _boom)
    with pytest.raises(_Sentinel):
        agent_runtime.run_agent(
            settings=get_settings(),
            litellm_key="unused",
            model="unused",
            system="s",
            user="u",
            tools=[],
            actor="computer_use",
            allow_uncontainerized=True,
        )
