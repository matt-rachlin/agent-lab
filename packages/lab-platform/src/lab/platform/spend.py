"""ADR-026 cost-gated tier authority — runtime spend ledger + refusal hook.

Lives next to `lab.platform.authz` because ADR-013 (side-effect tiers) and
ADR-026 (cost tiers) are conceptually the same idea applied to two different
axes: ADR-013 is "what side effect is this call?", ADR-026 is "what tier is
this model, what's the actor's cap, and what would this call spend?"

The runtime calls :func:`check_spend_authority` BEFORE firing a LiteLLM
request. Refusal short-circuits the call; on a successful call, the runtime
calls :func:`record_spend` with the response's `usage.cost_usd`.

Both functions are pure psycopg over the ``actor_spend`` /
``actor_spend_caps`` tables from migration 010. No network. Errors fall
through to refuse (fail-closed): if we can't reach the ledger, we don't
spend money.
"""

from __future__ import annotations

import uuid
import zlib
from datetime import UTC, date, datetime
from typing import Literal

from lab.core.pg_pool import pg_connection

Tier = Literal[0, 1, 2]

#: Actors whose work NEVER routes cloud per ADR-026 §what-stays-local.
#: The runtime refuses tier > 0 for any of these regardless of caps.
PRIVATE_ACTORS: frozenset[str] = frozenset(
    {
        "steward",  # daily lab housekeeping — operator-private state
    }
)

#: Actor-name prefixes treated as private (same semantics as PRIVATE_ACTORS).
#: Avoid having to list every personal-* / finance-* / scratch-* one by one.
_PRIVATE_PREFIXES: tuple[str, ...] = (
    "personal-",
    "finance-",
    "private-",
)


class SpendCapExceeded(RuntimeError):
    """Refusal raised when an actor's per-day spend cap would be crossed."""

    def __init__(self, *, actor: str, tier: int, spent_micros: int, cap_micros: int) -> None:
        super().__init__(
            f"actor {actor!r} tier-{tier} spend cap reached: "
            f"${spent_micros / 1_000_000:.4f} ≥ ${cap_micros / 1_000_000:.4f}"
        )
        self.actor = actor
        self.tier = tier
        self.spent_micros = spent_micros
        self.cap_micros = cap_micros


class TierForbidden(RuntimeError):
    """Refusal raised when a private actor tries to route cloud (tier > 0)."""

    def __init__(self, *, actor: str, tier: int) -> None:
        super().__init__(
            f"actor {actor!r} is in PRIVATE_ACTORS / private-prefix; "
            f"cloud routing (tier={tier}) is forbidden per ADR-026 "
            "§what-stays-local"
        )
        self.actor = actor
        self.tier = tier


def is_private_actor(actor: str) -> bool:
    """True if `actor` is in PRIVATE_ACTORS or matches a private prefix."""
    if actor in PRIVATE_ACTORS:
        return True
    return any(actor.startswith(p) for p in _PRIVATE_PREFIXES)


def _today_utc() -> date:
    return datetime.now(UTC).date()


def get_cap_micros(*, actor: str, tier: Tier) -> int | None:
    """Cap lookup with `*` fallback. None = unlimited."""
    with (
        pg_connection() as conn,
        conn.cursor() as cur,
    ):
        cur.execute(
            "SELECT cap_micros_per_day FROM actor_spend_caps WHERE actor = %s AND tier = %s",
            (actor, tier),
        )
        row = cur.fetchone()
        if row is not None:
            return None if row[0] is None else int(row[0])
        cur.execute(
            "SELECT cap_micros_per_day FROM actor_spend_caps WHERE actor = '*' AND tier = %s",
            (tier,),
        )
        row = cur.fetchone()
        if row is None:
            return None
        return None if row[0] is None else int(row[0])


def get_spent_micros(*, actor: str, tier: Tier, day: date | None = None) -> int:
    """Spent so far today by `actor` at `tier`. Missing row = 0."""
    day = day or _today_utc()
    with (
        pg_connection() as conn,
        conn.cursor() as cur,
    ):
        cur.execute(
            "SELECT usd_spent_micros FROM actor_spend WHERE actor = %s AND day = %s AND tier = %s",
            (actor, day, tier),
        )
        row = cur.fetchone()
        return int(row[0]) if row else 0


def check_spend_authority(*, actor: str, tier: Tier) -> None:
    """Pre-call check (ADR-026 control 1+3).

    Raises:
        :class:`TierForbidden` if `actor` is private and `tier > 0`.
        :class:`SpendCapExceeded` if today's spend at `tier` is at or
        above the cap.

    A missing cap row falls back to the `*` default. A missing `*` row =
    unlimited (intentional — local tier-0 default).
    """
    if tier > 0 and is_private_actor(actor):
        raise TierForbidden(actor=actor, tier=tier)
    if tier == 0:
        return
    cap = get_cap_micros(actor=actor, tier=tier)
    if cap is None:
        return  # unlimited
    spent = get_spent_micros(actor=actor, tier=tier)
    if spent >= cap:
        raise SpendCapExceeded(actor=actor, tier=tier, spent_micros=spent, cap_micros=cap)


class SpendReservation:
    """Handle to an outstanding atomic spend reservation (ADR-026, EXEC-07).

    ``reservation_id`` is the durable key; ``reserved_micros`` is the amount
    held against the daily ceiling until the caller :meth:`finalize` (records
    actual cost + clears the hold) or :meth:`release` (clears an unused hold).
    A tier-0 reservation is a no-op sentinel (``reserved_micros == 0``,
    ``persisted is False``) so local calls pay no DB round-trip.
    """

    def __init__(
        self, *, reservation_id: str, actor: str, tier: Tier, reserved_micros: int, persisted: bool
    ) -> None:
        self.reservation_id = reservation_id
        self.actor = actor
        self.tier = tier
        self.reserved_micros = reserved_micros
        self.persisted = persisted

    def finalize(self, *, actual_usd: float) -> None:
        finalize_spend(reservation=self, actual_usd=actual_usd)

    def release(self) -> None:
        release_spend(reservation=self)


def _reservation_lock_key(actor: str, tier: Tier, day: date) -> int:
    """Stable 63-bit advisory-lock key for one (actor, tier, day) ceiling.

    ``pg_advisory_xact_lock(bigint)`` serialises concurrent reservations for the
    same ceiling without needing a pre-existing row to lock. crc32 keeps it in
    signed-bigint range.
    """
    raw = f"spend-reserve:{actor}:{tier}:{day.isoformat()}".encode()
    return zlib.crc32(raw)


def _outstanding_reserved_micros(cur: object, *, actor: str, tier: Tier, day: date) -> int:
    cur.execute(  # type: ignore[attr-defined]
        """
        SELECT COALESCE(SUM(reserved_micros), 0)
          FROM spend_reservations
         WHERE actor = %s AND tier = %s AND day = %s AND status = 'reserved'
        """,
        (actor, tier, day),
    )
    row = cur.fetchone()  # type: ignore[attr-defined]
    return int(row[0]) if row and row[0] is not None else 0


def reserve_spend(
    *, actor: str, tier: Tier, max_cost_usd: float, reservation_id: str | None = None
) -> SpendReservation:
    """Atomically reserve a call's MAXIMUM cost against the daily cap.

    ADR-026 §82-101 / EXEC-07. Refuses BEFORE HTTP when recorded spend PLUS all
    outstanding reservations PLUS this call's maximum cost would cross the cap.
    A per-(actor, tier, day) advisory lock serialises concurrent reservations so
    two calls cannot each read spend < cap and both fire — the classic
    read-then-call-then-write race is closed.

    tier 0 short-circuits with a no-op sentinel (no DB touch). A private actor at
    tier > 0 raises :class:`TierForbidden`. A cap that would be crossed raises
    :class:`SpendCapExceeded`. Fail-closed: an unreachable ledger on a tier > 0
    reservation propagates (we never spend money we can't account for).

    The returned :class:`SpendReservation` MUST be finalised (with the real
    cost) or released; the LLM chokepoint does this in a ``try/finally``.
    """
    rid = reservation_id or f"resv-{uuid.uuid4()}"
    if tier > 0 and is_private_actor(actor):
        raise TierForbidden(actor=actor, tier=tier)
    if tier == 0:
        return SpendReservation(
            reservation_id=rid, actor=actor, tier=tier, reserved_micros=0, persisted=False
        )
    # Floor of 1 micro for any tier>0 call: even an unpriced paid call must hold
    # a non-zero amount so the boundary refuses when spend is already AT the cap
    # (matching the legacy check_spend_authority spent>=cap semantics).
    reserve_micros = max(1, round(max_cost_usd * 1_000_000))
    day = _today_utc()
    with (
        pg_connection() as conn,
        conn.cursor() as cur,
    ):
        # Serialise this ceiling across sessions/threads for the txn's lifetime.
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (_reservation_lock_key(actor, tier, day),))
        cur.execute(
            "SELECT cap_micros_per_day FROM actor_spend_caps WHERE actor = %s AND tier = %s",
            (actor, tier),
        )
        row = cur.fetchone()
        if row is None:
            cur.execute(
                "SELECT cap_micros_per_day FROM actor_spend_caps WHERE actor = '*' AND tier = %s",
                (tier,),
            )
            row = cur.fetchone()
        cap = None if (row is None or row[0] is None) else int(row[0])
        if cap is not None:
            cur.execute(
                "SELECT usd_spent_micros FROM actor_spend WHERE actor = %s AND day = %s AND tier = %s",
                (actor, day, tier),
            )
            srow = cur.fetchone()
            spent = int(srow[0]) if srow else 0
            outstanding = _outstanding_reserved_micros(cur, actor=actor, tier=tier, day=day)
            if spent + outstanding + reserve_micros > cap:
                conn.rollback()
                raise SpendCapExceeded(
                    actor=actor,
                    tier=tier,
                    spent_micros=spent + outstanding,
                    cap_micros=cap,
                )
        cur.execute(
            """
            INSERT INTO spend_reservations (reservation_id, actor, day, tier, reserved_micros)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (rid, actor, day, tier, reserve_micros),
        )
        conn.commit()  # releases the advisory lock
    return SpendReservation(
        reservation_id=rid, actor=actor, tier=tier, reserved_micros=reserve_micros, persisted=True
    )


def finalize_spend(*, reservation: SpendReservation, actual_usd: float) -> None:
    """Convert a reservation to recorded spend and clear the hold.

    Records the ACTUAL cost (idempotent on the reservation id via
    :func:`record_spend`) and marks the reservation ``finalized`` in the SAME
    transaction, so a retried finalize adds nothing. A tier-0/non-persisted
    reservation is a no-op.
    """
    if not reservation.persisted or reservation.tier == 0:
        return
    micros = max(0, round(actual_usd * 1_000_000))
    day = _today_utc()
    with (
        pg_connection() as conn,
        conn.cursor() as cur,
    ):
        cur.execute(
            "UPDATE spend_reservations SET status = 'finalized', settled_at = NOW() "
            "WHERE reservation_id = %s AND status = 'reserved'",
            (reservation.reservation_id,),
        )
        if cur.rowcount == 0:
            # Already settled (finalized/released) — don't double-count.
            conn.rollback()
            return
        if micros > 0:
            cur.execute(
                """
                INSERT INTO spend_idempotency
                    (idempotency_key, actor, day, tier, usd_spent_micros)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (idempotency_key) DO NOTHING
                """,
                (reservation.reservation_id, reservation.actor, day, reservation.tier, micros),
            )
            if cur.rowcount != 0:
                cur.execute(
                    """
                    INSERT INTO actor_spend
                        (actor, day, tier, usd_spent_micros, call_count, last_call_at)
                    VALUES (%s, %s, %s, %s, 1, NOW())
                    ON CONFLICT (actor, day, tier) DO UPDATE
                      SET usd_spent_micros = actor_spend.usd_spent_micros + EXCLUDED.usd_spent_micros,
                          call_count = actor_spend.call_count + 1,
                          last_call_at = NOW()
                    """,
                    (reservation.actor, day, reservation.tier, micros),
                )
        conn.commit()


def release_spend(*, reservation: SpendReservation) -> None:
    """Release an unused reservation (call refused/failed before spending).

    Clears the hold so it stops counting against the ceiling. No spend is
    recorded. Idempotent; a tier-0/non-persisted reservation is a no-op.
    """
    if not reservation.persisted or reservation.tier == 0:
        return
    with (
        pg_connection() as conn,
        conn.cursor() as cur,
    ):
        cur.execute(
            "UPDATE spend_reservations SET status = 'released', settled_at = NOW() "
            "WHERE reservation_id = %s AND status = 'reserved'",
            (reservation.reservation_id,),
        )
        conn.commit()


def record_spend(
    *, actor: str, tier: Tier, usd_spent: float, idempotency_key: str | None = None
) -> None:
    """Increment `actor`'s `tier` spend by `usd_spent` (in dollars) for today.

    `usd_spent` may be 0 (or negative, treated as 0 — ledger never goes
    backwards). The (actor, day, tier) aggregate is maintained via UPSERT so
    concurrent calls land safely.

    `idempotency_key` (the LiteLLM request id, or a run_id from the sweep
    runner) makes a retried record a no-op: the key is claimed in
    `spend_idempotency` (migration 017) in the SAME transaction as the
    aggregate increment, so a second call with the same key adds nothing.
    When None, the caller opts out of dedup (legacy behavior — every call
    increments). See review MEDIUM "Spend ledger double-counts on retries".
    """
    micros = max(0, round(usd_spent * 1_000_000))
    if micros == 0:
        return
    day = _today_utc()
    with (
        pg_connection() as conn,
        conn.cursor() as cur,
    ):
        if idempotency_key is not None:
            cur.execute(
                """
                INSERT INTO spend_idempotency
                    (idempotency_key, actor, day, tier, usd_spent_micros)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (idempotency_key) DO NOTHING
                """,
                (idempotency_key, actor, day, tier, micros),
            )
            if cur.rowcount == 0:
                # Key already claimed — this dispatch was already counted.
                # Skip the aggregate increment so retries don't double-count.
                return
        cur.execute(
            """
            INSERT INTO actor_spend (actor, day, tier, usd_spent_micros, call_count, last_call_at)
            VALUES (%s, %s, %s, %s, 1, NOW())
            ON CONFLICT (actor, day, tier) DO UPDATE
              SET usd_spent_micros = actor_spend.usd_spent_micros + EXCLUDED.usd_spent_micros,
                  call_count = actor_spend.call_count + 1,
                  last_call_at = NOW()
            """,
            (actor, day, tier, micros),
        )
        # Explicit commit per the pg_pool write contract (the key claim +
        # aggregate increment must land atomically and durably).
        conn.commit()


def pull_litellm_spend(
    *,
    actor: str,
    since: datetime,
    litellm_url: str = "http://localhost:4000",
    litellm_key: str | None = None,
) -> dict[str, object]:
    """Pull per-request spend rows from LiteLLM's `/spend/logs` and
    upsert into `actor_spend`.

    ADR-026 D2 follow-up (2026-06-17). The wave-5 wire-up in
    `lab.sweep.runner.persistence._insert_run` only fires when the
    runner-side `cost_usd > 0`, but cells today leave it None. This
    pull is the missing piece: after a sweep, the operator (or the
    sweep-end hook) calls this with the sweep's start time and the
    sweep's actor; LiteLLM's spend ledger is the ground-truth for
    every cloud call routed through the proxy.

    Returns a summary dict with per-tier totals and call counts.

    The classification rule: `entry["model_group"]` is the canonical
    model name (matches `litellm_id` in the lab's models table). We
    pass that through :func:`lab.platform.model_tier.classify_tier`
    to get the spend tier.

    Idempotency: LiteLLM `request_id` would let us dedupe, but
    `record_spend` is additive — running this twice for the same
    window would double-count. The caller is responsible for picking
    a `since` that doesn't overlap a previous pull.
    """
    import httpx

    from lab.platform.model_tier import classify_tier

    headers = {}
    if litellm_key:
        headers["Authorization"] = f"Bearer {litellm_key}"
    params = {"start_date": since.astimezone(UTC).isoformat()}
    with httpx.Client(timeout=30.0) as client:
        resp = client.get(f"{litellm_url}/spend/logs", params=params, headers=headers)
        resp.raise_for_status()
        rows = resp.json()
    if not isinstance(rows, list):
        raise RuntimeError(f"unexpected /spend/logs payload shape: {type(rows).__name__}")

    by_day_tier: dict[tuple[date, Tier], tuple[float, int]] = {}
    for row in rows:
        model_group = str(row.get("model_group") or "")
        spend = float(row.get("spend") or 0.0)
        if spend <= 0 or not model_group:
            continue
        end_iso = row.get("endTime") or row.get("startTime") or ""
        try:
            day = datetime.fromisoformat(str(end_iso).replace("Z", "+00:00")).date()
        except (ValueError, TypeError):
            day = _today_utc()
        try:
            tier = classify_tier(model_group)
        except Exception as exc:
            import logging

            logging.getLogger(__name__).warning(
                "spend_pull_classify_tier_failed",
                extra={"model_group": model_group, "error": str(exc)},
            )
            continue
        if tier == 0:
            continue
        usd, calls = by_day_tier.get((day, tier), (0.0, 0))
        by_day_tier[(day, tier)] = (usd + spend, calls + 1)

    written: dict[str, object] = {"actor": actor, "rows_seen": len(rows), "tiers": {}}
    for (day, tier), (usd, calls) in by_day_tier.items():
        micros = max(0, round(usd * 1_000_000))
        if micros == 0:
            continue
        with (
            pg_connection() as conn,
            conn.cursor() as cur,
        ):
            cur.execute(
                """
                INSERT INTO actor_spend (actor, day, tier, usd_spent_micros, call_count, last_call_at)
                VALUES (%s, %s, %s, %s, %s, NOW())
                ON CONFLICT (actor, day, tier) DO UPDATE
                  SET usd_spent_micros = actor_spend.usd_spent_micros + EXCLUDED.usd_spent_micros,
                      call_count = actor_spend.call_count + EXCLUDED.call_count,
                      last_call_at = NOW()
                """,
                (actor, day, tier, micros, calls),
            )
        per_tier = written["tiers"]
        assert isinstance(per_tier, dict)
        per_tier[f"tier-{tier}"] = {"usd": round(usd, 6), "calls": calls, "day": day.isoformat()}
    return written


__all__ = [
    "PRIVATE_ACTORS",
    "SpendCapExceeded",
    "SpendReservation",
    "Tier",
    "TierForbidden",
    "check_spend_authority",
    "finalize_spend",
    "get_cap_micros",
    "get_spent_micros",
    "is_private_actor",
    "pull_litellm_spend",
    "record_spend",
    "release_spend",
    "reserve_spend",
]
