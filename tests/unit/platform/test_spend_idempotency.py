"""Unit tests for the idempotent ``record_spend`` (migration 017).

Mocks ``lab.platform.spend.pg_connection`` with an in-memory cursor double
that models ``INSERT ... ON CONFLICT (idempotency_key) DO NOTHING`` semantics
(``rowcount`` = 0 on a duplicate key), so no real DB is required. Validates
that a retried record with the same key does NOT increment the aggregate.
"""

from __future__ import annotations

from typing import Any

import pytest

from lab.platform import spend as spend_mod
from lab.platform.spend import record_spend


class _FakeCursor:
    def __init__(self, claimed_keys: set[str], aggregate_inserts: list[tuple[Any, ...]]) -> None:
        self._claimed = claimed_keys
        self._aggregate = aggregate_inserts
        self.rowcount = 0

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        s = sql.strip()
        if s.startswith("INSERT INTO spend_idempotency"):
            key = params[0]
            if key in self._claimed:
                self.rowcount = 0  # ON CONFLICT DO NOTHING -> no row inserted
            else:
                self._claimed.add(key)
                self.rowcount = 1
        elif s.startswith("INSERT INTO actor_spend"):
            self._aggregate.append(params)
            self.rowcount = 1

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *_: Any) -> None:
        pass


class _FakeConn:
    def __init__(self, cur: _FakeCursor) -> None:
        self._cur = cur
        self.commits = 0

    def cursor(self) -> _FakeCursor:
        return self._cur

    def commit(self) -> None:
        self.commits += 1

    def __enter__(self) -> _FakeConn:
        return self

    def __exit__(self, *_: Any) -> None:
        pass


@pytest.fixture
def ledger(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    claimed: set[str] = set()
    aggregate: list[tuple[Any, ...]] = []
    cur = _FakeCursor(claimed, aggregate)
    conn = _FakeConn(cur)

    class _CM:
        def __enter__(self) -> _FakeConn:
            return conn

        def __exit__(self, *_: Any) -> None:
            pass

    monkeypatch.setattr(spend_mod, "pg_connection", _CM)
    return {"claimed": claimed, "aggregate": aggregate, "conn": conn}


def test_first_record_increments_aggregate(ledger: dict[str, Any]) -> None:
    record_spend(actor="bake", tier=1, usd_spent=0.01, idempotency_key="run-1")
    assert len(ledger["aggregate"]) == 1
    assert "run-1" in ledger["claimed"]


def test_retry_with_same_key_is_noop(ledger: dict[str, Any]) -> None:
    record_spend(actor="bake", tier=1, usd_spent=0.01, idempotency_key="run-1")
    # Retry of the SAME logical dispatch — must not double-count.
    record_spend(actor="bake", tier=1, usd_spent=0.01, idempotency_key="run-1")
    assert len(ledger["aggregate"]) == 1  # exactly one increment


def test_distinct_keys_each_increment(ledger: dict[str, Any]) -> None:
    record_spend(actor="bake", tier=1, usd_spent=0.01, idempotency_key="run-1")
    record_spend(actor="bake", tier=1, usd_spent=0.02, idempotency_key="run-2")
    assert len(ledger["aggregate"]) == 2


def test_no_key_always_increments_legacy(ledger: dict[str, Any]) -> None:
    """idempotency_key=None keeps the legacy every-call-increments behavior."""
    record_spend(actor="bake", tier=1, usd_spent=0.01)
    record_spend(actor="bake", tier=1, usd_spent=0.01)
    assert len(ledger["aggregate"]) == 2
    assert ledger["claimed"] == set()  # never touched the idempotency table


def test_zero_spend_is_noop(ledger: dict[str, Any]) -> None:
    record_spend(actor="bake", tier=1, usd_spent=0.0, idempotency_key="run-z")
    assert ledger["aggregate"] == []
    assert ledger["claimed"] == set()
