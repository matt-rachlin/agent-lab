"""Real-DB tests for the atomic spend reservation protocol (EXEC-07).

These exercise the REAL Postgres boundary (migration 028 ``spend_reservations``
+ advisory locks), not a mock — the SHIPPED-bar proof that a call which WOULD
cross the daily cap is refused BEFORE HTTP, and that concurrent reservations at
the boundary cannot both cross. The whole module is skipped when Postgres is
unreachable (CI), matching the lab's other real-boundary integration tests.

Each test uses a unique throwaway actor and cleans up its own rows.
"""

from __future__ import annotations

import concurrent.futures
import uuid
from collections.abc import Iterator

import pytest

from lab.core.pg_pool import pg_connection
from lab.platform.spend import (
    SpendCapExceeded,
    TierForbidden,
    finalize_spend,
    get_spent_micros,
    reserve_spend,
)


def _pg_reachable() -> bool:
    try:
        with pg_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _pg_reachable(), reason="Postgres not reachable")


@pytest.fixture
def actor() -> Iterator[str]:
    """A unique test actor with a $0.01/day tier-1 cap; cleaned up after."""
    name = f"exec-fabric-test-{uuid.uuid4().hex[:12]}"
    cap_micros = 10_000  # $0.01
    with pg_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO actor_spend_caps (actor, tier, cap_micros_per_day) VALUES (%s, 1, %s)",
            (name, cap_micros),
        )
        conn.commit()
    try:
        yield name
    finally:
        with pg_connection() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM spend_reservations WHERE actor = %s", (name,))
            cur.execute("DELETE FROM actor_spend WHERE actor = %s", (name,))
            cur.execute("DELETE FROM spend_idempotency WHERE actor = %s", (name,))
            cur.execute("DELETE FROM actor_spend_caps WHERE actor = %s", (name,))
            conn.commit()


def test_reserve_within_cap_succeeds(actor: str) -> None:
    r = reserve_spend(actor=actor, tier=1, max_cost_usd=0.005)  # half the cap
    assert r.persisted is True
    assert r.reserved_micros == 5_000
    r.release()


def test_next_call_crossing_cap_refused_before_http(actor: str) -> None:
    """The headline EXEC-07 proof: a call whose reservation WOULD cross the cap
    is refused (SpendCapExceeded) — before any HTTP request is made."""
    r1 = reserve_spend(actor=actor, tier=1, max_cost_usd=0.008)  # 0.008 of 0.01
    assert r1.persisted
    # Outstanding 0.008 + next 0.005 = 0.013 > 0.01 cap -> must refuse.
    with pytest.raises(SpendCapExceeded) as ei:
        reserve_spend(actor=actor, tier=1, max_cost_usd=0.005)
    assert ei.value.actor == actor
    assert ei.value.tier == 1
    r1.release()
    # After releasing the hold, the same call now fits.
    r2 = reserve_spend(actor=actor, tier=1, max_cost_usd=0.005)
    assert r2.persisted
    r2.release()


def test_finalize_records_actual_and_clears_hold(actor: str) -> None:
    r = reserve_spend(actor=actor, tier=1, max_cost_usd=0.008)
    finalize_spend(reservation=r, actual_usd=0.002)  # actual < reserved max
    assert get_spent_micros(actor=actor, tier=1) == 2_000
    # Hold cleared: a fresh call for the remaining budget fits (0.002 spent).
    r2 = reserve_spend(actor=actor, tier=1, max_cost_usd=0.007)
    assert r2.persisted
    r2.release()


def test_finalize_is_idempotent(actor: str) -> None:
    r = reserve_spend(actor=actor, tier=1, max_cost_usd=0.005)
    finalize_spend(reservation=r, actual_usd=0.003)
    finalize_spend(reservation=r, actual_usd=0.003)  # retry — must not double-count
    assert get_spent_micros(actor=actor, tier=1) == 3_000


def test_concurrent_reservations_cannot_both_cross(actor: str) -> None:
    """Two concurrent max-cost reservations, each just over half the cap, must
    NOT both succeed — the advisory-lock serialisation closes the race."""

    def attempt() -> str:
        try:
            r = reserve_spend(actor=actor, tier=1, max_cost_usd=0.006)  # 0.006 each
            return f"ok:{r.reservation_id}"
        except SpendCapExceeded:
            return "refused"

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        results = list(ex.map(lambda _: attempt(), range(2)))
    # 0.006 + 0.006 = 0.012 > 0.01 cap: exactly one succeeds, one refused.
    assert sorted(r.split(":")[0] for r in results) == ["ok", "refused"], results


def test_private_actor_reservation_refused() -> None:
    with pytest.raises(TierForbidden):
        reserve_spend(actor="steward", tier=1, max_cost_usd=0.001)


def test_tier0_reservation_is_noop_sentinel() -> None:
    r = reserve_spend(actor="anyone", tier=0, max_cost_usd=999.0)
    assert r.persisted is False
    assert r.reserved_micros == 0
    r.finalize(actual_usd=0.0)  # no-op
    r.release()  # no-op
