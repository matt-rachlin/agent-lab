"""Unit tests for hash-chain serialization + verification (control + trust).

The DB-touching paths are exercised with an in-memory cursor double so no real
Postgres is needed; we assert (a) the advisory lock is taken before the
read-modify-write, (b) the chain hash links to the prior tip, (c)
``verify_chain`` walks the chain and reports the first break, and (d) breaks and
forks are split into historical (pre-serialization-epoch) vs genuine post-epoch
integrity failures.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from lab.platform import control, trust
from lab.platform._audit_epoch import AUDIT_SERIALIZATION_EPOCH
from lab.platform.control import _action_row_hash

_PRE = AUDIT_SERIALIZATION_EPOCH - timedelta(days=1)
_POST = AUDIT_SERIALIZATION_EPOCH + timedelta(days=1)


# --------------------------------------------------------------------------
# hash helpers
# --------------------------------------------------------------------------
def test_action_row_hash_deterministic_and_chains() -> None:
    h1 = _action_row_hash(None, "actor", "act", {"a": 1}, None, "ok")
    h1b = _action_row_hash(None, "actor", "act", {"a": 1}, None, "ok")
    h2 = _action_row_hash(h1, "actor", "act", {"a": 1}, None, "ok")
    assert h1 == h1b
    assert h1 != h2
    assert len(h1) == 64


# --------------------------------------------------------------------------
# in-memory cursor double
# --------------------------------------------------------------------------
class _Cursor:
    def __init__(
        self,
        tip_hash: str | None,
        walk_rows: list[tuple[Any, ...]],
        forks: tuple[int, int] = (0, 0),
    ):
        """`forks` is (historical_groups, post_epoch_groups)."""
        self._tip = tip_hash
        self._walk = walk_rows
        self._historical, self._post = forks
        self._next: Any = None
        self.executed: list[tuple[str, tuple[Any, ...]]] = []
        self._last_fetchall: list[tuple[Any, ...]] = []

    def execute(self, sql: Any, params: tuple[Any, ...] = ()) -> None:
        self.executed.append((sql, params))
        s = str(sql).strip()
        if "pg_advisory_xact_lock" in s:
            self._next = None
        elif s.startswith("SELECT row_hash FROM agent_action_log ORDER BY id DESC"):
            self._next = (self._tip,) if self._tip is not None else None
        elif "GROUP BY prev_hash" in s:
            # classify_fork_groups: returns (total_groups, post_epoch_groups)
            self._next = (self._historical + self._post, self._post)
        elif s.startswith("SELECT id"):
            self._last_fetchall = self._walk
        elif s.startswith("INSERT"):
            self._next = None

    def fetchone(self) -> Any:
        return self._next

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self._last_fetchall

    def __enter__(self) -> _Cursor:
        return self

    def __exit__(self, *_: Any) -> None:
        pass


class _Conn:
    def __init__(self, cur: _Cursor):
        self._cur = cur
        self.committed = False

    def cursor(self) -> _Cursor:
        return self._cur

    def commit(self) -> None:
        self.committed = True

    def __enter__(self) -> _Conn:
        return self

    def __exit__(self, *_: Any) -> None:
        pass


def _patch(monkeypatch: pytest.MonkeyPatch, module: Any, cur: _Cursor) -> _Conn:
    conn = _Conn(cur)
    monkeypatch.setattr(module, "pg_connection", lambda: conn)
    return conn


# --------------------------------------------------------------------------
# record_action: advisory lock + chaining
# --------------------------------------------------------------------------
def test_record_action_takes_advisory_lock_before_select(monkeypatch: pytest.MonkeyPatch) -> None:
    cur = _Cursor(tip_hash="TIP", walk_rows=[])
    conn = _patch(monkeypatch, control, cur)

    rh = control.record_action("actor", "act", args={"x": 1}, outcome="ok")

    sqls = [s.strip() for s, _ in cur.executed]
    assert sqls[0].startswith("SELECT pg_advisory_xact_lock"), "lock must precede the RMW"
    assert any(s.startswith("SELECT row_hash FROM agent_action_log") for s in sqls)
    assert any(s.startswith("INSERT INTO agent_action_log") for s in sqls)
    # chained onto the observed tip
    assert rh == _action_row_hash("TIP", "actor", "act", {"x": 1}, None, "ok")
    # the INSERT carried prev_hash=TIP, row_hash=rh
    insert = next(p for s, p in cur.executed if s.strip().startswith("INSERT"))
    assert insert[-2] == "TIP"
    assert insert[-1] == rh
    assert conn.committed


def test_record_action_genesis_when_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    cur = _Cursor(tip_hash=None, walk_rows=[])
    _patch(monkeypatch, control, cur)
    rh = control.record_action("actor", "act")
    assert rh == _action_row_hash(None, "actor", "act", None, None, None)


# --------------------------------------------------------------------------
# action sink (ADR-063 amendment / loom-mission-bridge-design)
# --------------------------------------------------------------------------
def test_action_sink_unset_is_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    """Default (no sink) behaves exactly as before — covered here explicitly."""
    monkeypatch.setattr(control._SINK_STATE, "sink", None)
    cur = _Cursor(tip_hash="TIP", walk_rows=[])
    _patch(monkeypatch, control, cur)
    rh = control.record_action("actor", "act", args={"x": 1}, outcome="ok")
    assert rh == _action_row_hash("TIP", "actor", "act", {"x": 1}, None, "ok")


def test_action_sink_fires_after_commit_with_full_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cur = _Cursor(tip_hash="TIP", walk_rows=[])
    conn = _patch(monkeypatch, control, cur)
    seen: list[tuple[bool, dict[str, Any]]] = []
    monkeypatch.setattr(
        control._SINK_STATE, "sink", lambda p: seen.append((conn.committed, dict(p)))
    )

    rh = control.record_action(
        "coder", "tool:fs_read", args={"path": "x"}, approved_by=None, outcome="ok"
    )

    assert len(seen) == 1
    committed_at_fire, payload = seen[0]
    assert committed_at_fire, "sink must fire strictly AFTER the audit row commits"
    assert payload == {
        "actor": "coder",
        "action": "tool:fs_read",
        "args": {"path": "x"},
        "approved_by": None,
        "outcome": "ok",
        "row_hash": rh,
        "prev_hash": "TIP",
    }


def test_action_sink_error_never_breaks_audit(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cur = _Cursor(tip_hash="TIP", walk_rows=[])
    _patch(monkeypatch, control, cur)

    def _boom(_p: Any) -> None:
        raise RuntimeError("sink down")

    monkeypatch.setattr(control._SINK_STATE, "sink", _boom)
    monkeypatch.setattr(control._SINK_STATE, "error_noted", False)

    rh = control.record_action("actor", "act", outcome="ok")
    assert rh == _action_row_hash("TIP", "actor", "act", None, None, "ok")
    # noted once on stderr…
    assert "action sink failed" in capsys.readouterr().err
    # …then suppressed on subsequent failures.
    control.record_action("actor", "act2", outcome="ok")
    assert "action sink failed" not in capsys.readouterr().err


def test_set_action_sink_installs_and_clears() -> None:
    calls: list[dict[str, Any]] = []
    control.set_action_sink(lambda p: calls.append(dict(p)))
    try:
        control._fire_action_sink({"actor": "a"})
        assert calls == [{"actor": "a"}]
    finally:
        control.set_action_sink(None)
    control._fire_action_sink({"actor": "b"})
    assert calls == [{"actor": "a"}]


# --------------------------------------------------------------------------
# verify_chain: intact / broken / forked
# --------------------------------------------------------------------------
def _action_rows(created_at: Any = _PRE) -> list[tuple[Any, ...]]:
    """Two well-formed chained rows.

    Columns: (id, actor, action, args, approved_by, outcome, prev, row, created_at).
    """
    h1 = _action_row_hash(None, "a", "act1", None, None, None)
    h2 = _action_row_hash(h1, "a", "act2", None, None, None)
    return [
        (1, "a", "act1", None, None, None, None, h1, created_at),
        (2, "a", "act2", None, None, None, h1, h2, created_at),
    ]


def test_verify_chain_intact(monkeypatch: pytest.MonkeyPatch) -> None:
    cur = _Cursor(tip_hash=None, walk_rows=_action_rows())
    _patch(monkeypatch, control, cur)
    res = control.verify_chain()
    assert res.ok
    assert res.break_id is None
    assert res.rows_checked == 2
    assert res.fork_count == 0
    assert not res.post_epoch_failure


def test_verify_chain_detects_tampered_row(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = _action_rows()
    # Tamper the second row's stored row_hash.
    r = list(rows[1])
    r[7] = "0" * 64
    rows[1] = tuple(r)
    cur = _Cursor(tip_hash=None, walk_rows=rows)
    _patch(monkeypatch, control, cur)
    res = control.verify_chain()
    assert not res.ok
    assert res.break_id == 2


def test_verify_chain_reports_fork_count(monkeypatch: pytest.MonkeyPatch) -> None:
    cur = _Cursor(tip_hash=None, walk_rows=_action_rows(), forks=(3, 0))
    _patch(monkeypatch, control, cur)
    res = control.verify_chain()
    assert not res.ok  # forks present ⇒ not fully intact
    assert res.fork_count == 3


# --------------------------------------------------------------------------
# epoch classification: historical (pre-serialization) vs post-epoch
# --------------------------------------------------------------------------
def test_historical_forks_do_not_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    """66 pre-epoch fork groups: reported, but not a post-epoch failure."""
    cur = _Cursor(tip_hash=None, walk_rows=_action_rows(), forks=(66, 0))
    _patch(monkeypatch, control, cur)
    res = control.verify_chain()
    assert res.historical_fork_count == 66
    assert res.post_epoch_fork_count == 0
    assert not res.post_epoch_failure


def test_post_epoch_fork_is_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fork group with a forking row at/after the epoch is a genuine failure."""
    cur = _Cursor(tip_hash=None, walk_rows=_action_rows(), forks=(66, 2))
    _patch(monkeypatch, control, cur)
    res = control.verify_chain()
    assert res.historical_fork_count == 66
    assert res.post_epoch_fork_count == 2
    assert res.post_epoch_failure


def test_pre_epoch_break_is_historical(monkeypatch: pytest.MonkeyPatch) -> None:
    """A linear break on a pre-epoch row classifies as historical, not a failure."""
    rows = _action_rows(created_at=_PRE)
    r = list(rows[1])
    r[6] = "deadbeef"  # corrupt prev_hash → prev_hash mismatch at id=2
    rows[1] = tuple(r)
    cur = _Cursor(tip_hash=None, walk_rows=rows)
    _patch(monkeypatch, control, cur)
    res = control.verify_chain()
    assert res.break_id == 2
    assert res.break_is_historical is True
    assert not res.post_epoch_failure


def test_post_epoch_break_is_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """A linear break on a post-epoch row is a genuine integrity failure."""
    rows = _action_rows(created_at=_POST)
    r = list(rows[1])
    r[6] = "deadbeef"
    rows[1] = tuple(r)
    cur = _Cursor(tip_hash=None, walk_rows=rows)
    _patch(monkeypatch, control, cur)
    res = control.verify_chain()
    assert res.break_id == 2
    assert res.break_is_historical is False
    assert res.post_epoch_failure


# --------------------------------------------------------------------------
# trust.record_transition takes the advisory lock too
# --------------------------------------------------------------------------
class _TrustCursor(_Cursor):
    def execute(self, sql: Any, params: tuple[Any, ...] = ()) -> None:
        self.executed.append((sql, params))
        s = str(sql).strip()
        if "pg_advisory_xact_lock" in s:
            self._next = None
        elif s.startswith("SELECT trust_level FROM experiment_runs"):
            self._next = ("raw",)
        elif s.startswith("SELECT row_hash FROM trust_transitions ORDER BY id DESC"):
            self._next = (self._tip,) if self._tip is not None else None
        elif "GROUP BY prev_hash" in s:
            self._next = (self._historical + self._post, self._post)
        elif s.startswith("SELECT id"):
            self._last_fetchall = self._walk
        else:
            self._next = None


def test_record_transition_takes_advisory_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    cur = _TrustCursor(tip_hash="TTIP", walk_rows=[])
    conn = _Conn(cur)
    monkeypatch.setattr(trust, "pg_connection", lambda: conn)

    trust.record_transition("run-1", "validity_passed", actor="system")

    sqls = [s.strip() for s, _ in cur.executed]
    assert sqls[0].startswith("SELECT pg_advisory_xact_lock"), "lock must precede the RMW"
    assert any(s.startswith("INSERT INTO trust_transitions") for s in sqls)
    assert conn.committed


def _trust_rows(created_at: Any = _PRE) -> list[tuple[Any, ...]]:
    """Two chained trust rows; columns match trust.verify_chain's SELECT."""
    h1 = trust._row_hash(None, "r1", None, "validity_passed", "sys", False, None, None)
    h2 = trust._row_hash(h1, "r1", "validity_passed", "verified", "sys", True, None, None)
    return [
        (1, "r1", None, "validity_passed", "sys", False, None, None, None, h1, created_at, None),
        (2, "r1", "validity_passed", "verified", "sys", True, None, None, h1, h2, created_at, None),
    ]


def test_trust_verify_intact(monkeypatch: pytest.MonkeyPatch) -> None:
    cur = _TrustCursor(tip_hash=None, walk_rows=_trust_rows())
    monkeypatch.setattr(trust, "pg_connection", lambda: _Conn(cur))
    res = trust.verify_chain()
    assert res.ok
    assert res.post_epoch_fork_count == 0


def test_trust_historical_forks_do_not_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    cur = _TrustCursor(tip_hash=None, walk_rows=_trust_rows(), forks=(218, 0))
    monkeypatch.setattr(trust, "pg_connection", lambda: _Conn(cur))
    res = trust.verify_chain()
    assert res.historical_fork_count == 218
    assert res.post_epoch_fork_count == 0
    assert not res.post_epoch_failure


def test_trust_post_epoch_fork_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    cur = _TrustCursor(tip_hash=None, walk_rows=_trust_rows(), forks=(218, 1))
    monkeypatch.setattr(trust, "pg_connection", lambda: _Conn(cur))
    res = trust.verify_chain()
    assert res.post_epoch_fork_count == 1
    assert res.post_epoch_failure
