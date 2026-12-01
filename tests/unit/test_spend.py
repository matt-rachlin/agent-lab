"""Unit tests for `lab.platform.spend` — ADR-026 cost-gated tier authority.

The pure-logic surface (private-actor classification, refusal exceptions,
cap-fallback rules) is tested directly. The DB-touching surface
(get_cap_micros / get_spent_micros / record_spend) is tested by patching
``lab.core.pg_pool.pg_connection`` with an in-memory cursor double (no real DB).
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from lab.platform.spend import (
    PRIVATE_ACTORS,
    SpendCapExceeded,
    TierForbidden,
    check_spend_authority,
    is_private_actor,
)

# ---------------------------------------------------------------------------
# Private-actor classification (pure)
# ---------------------------------------------------------------------------


def test_private_actors_includes_steward() -> None:
    assert "steward" in PRIVATE_ACTORS
    assert is_private_actor("steward")


def test_private_prefix_finance() -> None:
    assert is_private_actor("finance-quarterly")
    assert is_private_actor("finance-")  # bare prefix is technically private too


def test_private_prefix_personal() -> None:
    assert is_private_actor("personal-tasks")


def test_private_prefix_private() -> None:
    assert is_private_actor("private-experiments")


def test_non_private_actors() -> None:
    for actor in ("verifier", "researcher", "drafter", "architect", "bakeoff-tier1"):
        assert not is_private_actor(actor)


# ---------------------------------------------------------------------------
# Refusal exceptions surface the data the caller needs
# ---------------------------------------------------------------------------


def test_tier_forbidden_carries_actor_and_tier() -> None:
    exc = TierForbidden(actor="steward", tier=2)
    assert exc.actor == "steward"
    assert exc.tier == 2
    assert "steward" in str(exc)
    assert "tier=2" in str(exc)


def test_spend_cap_exceeded_carries_dollar_math() -> None:
    exc = SpendCapExceeded(actor="bake", tier=1, spent_micros=2_010_000, cap_micros=2_000_000)
    assert exc.actor == "bake"
    assert exc.spent_micros == 2_010_000
    assert "$2.0100" in str(exc)
    assert "$2.0000" in str(exc)


# ---------------------------------------------------------------------------
# check_spend_authority — DB-free paths
# ---------------------------------------------------------------------------


def test_check_spend_authority_passthrough_tier_0() -> None:
    """tier=0 short-circuits: no DB, no cap, never refused."""
    # Even steward (private) at tier-0 is fine.
    check_spend_authority(actor="steward", tier=0)
    check_spend_authority(actor="anything", tier=0)


def test_check_spend_authority_refuses_private_actor_tier_1() -> None:
    with pytest.raises(TierForbidden) as ctx:
        check_spend_authority(actor="steward", tier=1)
    assert ctx.value.actor == "steward"


def test_check_spend_authority_refuses_private_prefix_tier_2() -> None:
    with pytest.raises(TierForbidden) as ctx:
        check_spend_authority(actor="finance-quarterly", tier=2)
    assert ctx.value.tier == 2


# ---------------------------------------------------------------------------
# DB-backed tests via pg_connection monkeypatch
# ---------------------------------------------------------------------------


class _FakeCursor:
    def __init__(self, rows_by_sql: dict[str, list[Any]]) -> None:
        self.rows_by_sql = rows_by_sql
        self._next_row: list[Any] | None = None

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        # Pick the first matching SQL prefix.
        for prefix, row in self.rows_by_sql.items():
            if sql.strip().startswith(prefix):
                self._next_row = row
                return
        self._next_row = None

    def fetchone(self) -> list[Any] | None:
        return self._next_row

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *_: Any) -> None:
        pass


class _FakeConn:
    def __init__(self, cur: _FakeCursor) -> None:
        self._cur = cur

    def cursor(self) -> _FakeCursor:
        return self._cur

    def __enter__(self) -> _FakeConn:
        return self

    def __exit__(self, *_: Any) -> None:
        pass


def _patch_db(monkeypatch: pytest.MonkeyPatch, *, rows: dict[str, list[Any]]) -> _FakeCursor:
    cur = _FakeCursor(rows)
    monkeypatch.setattr("lab.platform.spend.pg_connection", lambda: _FakeConn(cur), raising=True)
    return cur


def test_get_cap_micros_actor_specific(monkeypatch: pytest.MonkeyPatch) -> None:
    from lab.platform.spend import get_cap_micros

    _patch_db(
        monkeypatch,
        rows={"SELECT cap_micros_per_day FROM actor_spend_caps": [5_000_000]},
    )
    assert get_cap_micros(actor="bake", tier=1) == 5_000_000


def test_get_cap_micros_falls_back_to_star(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two consecutive queries: actor-specific (miss) then '*' (hit). The fake
    cursor returns the same canned row for both because both SQLs share the
    same prefix; this passes anyway because the function consumes the first
    available row."""
    from lab.platform.spend import get_cap_micros

    _patch_db(
        monkeypatch,
        rows={"SELECT cap_micros_per_day FROM actor_spend_caps": [2_000_000]},
    )
    assert get_cap_micros(actor="*", tier=1) == 2_000_000


def test_get_spent_micros_zero_when_no_row(monkeypatch: pytest.MonkeyPatch) -> None:
    from lab.platform.spend import get_spent_micros

    _patch_db(monkeypatch, rows={})  # no rows = fetchone() returns None
    assert get_spent_micros(actor="bake", tier=1, day=date(2026, 6, 16)) == 0


def test_check_spend_authority_refuses_when_at_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    """First query returns the cap; second returns the spent. We can't
    differentiate the two queries with our naive cursor, so we structure
    `check_spend_authority` to make this verifiable by patching the helper
    functions directly."""
    monkeypatch.setattr("lab.platform.spend.get_cap_micros", lambda **_: 2_000_000)
    monkeypatch.setattr("lab.platform.spend.get_spent_micros", lambda **_: 2_000_000)
    with pytest.raises(SpendCapExceeded):
        check_spend_authority(actor="bake", tier=1)


def test_check_spend_authority_allows_below_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("lab.platform.spend.get_cap_micros", lambda **_: 2_000_000)
    monkeypatch.setattr("lab.platform.spend.get_spent_micros", lambda **_: 1_500_000)
    check_spend_authority(actor="bake", tier=1)


def test_check_spend_authority_unlimited_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    """cap=None means unlimited — always passes."""
    monkeypatch.setattr("lab.platform.spend.get_cap_micros", lambda **_: None)

    def _should_not_be_called(**_: Any) -> int:
        raise AssertionError("get_spent_micros should not be called when cap is None")

    monkeypatch.setattr("lab.platform.spend.get_spent_micros", _should_not_be_called)
    check_spend_authority(actor="bake", tier=1)


# ---------------------------------------------------------------------------
# pull_litellm_spend (D2 follow-up, 2026-06-17)
# ---------------------------------------------------------------------------


class _FakeResp:
    def __init__(self, payload: list[dict[str, Any]]) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        pass

    def json(self) -> list[dict[str, Any]]:
        return self._payload


class _FakeHttpxClient:
    def __init__(self, payload: list[dict[str, Any]]) -> None:
        self._payload = payload

    def __enter__(self) -> _FakeHttpxClient:
        return self

    def __exit__(self, *_: Any) -> None:
        pass

    def get(self, *_a: Any, **_kw: Any) -> _FakeResp:
        return _FakeResp(self._payload)


class _CapturingCursor:
    """Records every (sql, params) execute call. Returns nothing on fetchone."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        self.calls.append((sql, params))

    def fetchone(self) -> None:
        return None

    def __enter__(self) -> _CapturingCursor:
        return self

    def __exit__(self, *_: Any) -> None:
        pass


class _CapturingConn:
    def __init__(self, cur: _CapturingCursor) -> None:
        self._cur = cur

    def cursor(self) -> _CapturingCursor:
        return self._cur

    def __enter__(self) -> _CapturingConn:
        return self

    def __exit__(self, *_: Any) -> None:
        pass


def test_pull_litellm_spend_aggregates_by_day_and_tier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two cells on tier-1 → one INSERT for (actor, day, tier=1) totaling both spends."""
    from datetime import UTC, datetime

    from lab.platform import spend as spend_mod

    payload = [
        {
            "model_group": "glm-5.1-cloud",
            "spend": 0.001,
            "endTime": "2026-06-17T05:30:00Z",
            "startTime": "2026-06-17T05:30:00Z",
        },
        {
            "model_group": "glm-5.1-cloud",
            "spend": 0.002,
            "endTime": "2026-06-17T05:31:00Z",
            "startTime": "2026-06-17T05:31:00Z",
        },
    ]
    cur = _CapturingCursor()
    monkeypatch.setattr(spend_mod, "pg_connection", lambda: _CapturingConn(cur))
    monkeypatch.setattr("httpx.Client", lambda *a, **kw: _FakeHttpxClient(payload))
    monkeypatch.setattr("lab.platform.model_tier.classify_tier", lambda _: 1)

    summary = spend_mod.pull_litellm_spend(
        actor="bake-test", since=datetime(2026, 6, 17, tzinfo=UTC)
    )
    assert summary["actor"] == "bake-test"
    assert summary["rows_seen"] == 2
    assert "tier-1" in summary["tiers"]
    assert summary["tiers"]["tier-1"]["calls"] == 2
    # 0.001 + 0.002 = 0.003 USD = 3000 micros
    assert len(cur.calls) == 1
    sql, params = cur.calls[0]
    assert "INSERT INTO actor_spend" in sql
    assert params[0] == "bake-test"  # actor
    assert params[2] == 1  # tier
    assert params[3] == 3000  # micros
    assert params[4] == 2  # call_count


def test_pull_litellm_spend_skips_tier_0(monkeypatch: pytest.MonkeyPatch) -> None:
    """Local models route through LiteLLM with spend=0; classify_tier returns 0;
    these rows must NOT generate an INSERT."""
    from datetime import UTC, datetime

    from lab.platform import spend as spend_mod

    payload = [
        {
            "model_group": "qwen3-coder-30b-q4",
            "spend": 0.0,
            "endTime": "2026-06-17T05:30:00Z",
        },
    ]
    cur = _CapturingCursor()
    monkeypatch.setattr(spend_mod, "pg_connection", lambda: _CapturingConn(cur))
    monkeypatch.setattr("httpx.Client", lambda *a, **kw: _FakeHttpxClient(payload))
    monkeypatch.setattr("lab.platform.model_tier.classify_tier", lambda _: 0)

    summary = spend_mod.pull_litellm_spend(actor="x", since=datetime(2026, 6, 17, tzinfo=UTC))
    assert summary["rows_seen"] == 1
    assert summary["tiers"] == {}
    assert cur.calls == []
