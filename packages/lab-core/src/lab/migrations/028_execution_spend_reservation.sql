-- 028_execution_spend_reservation.sql
-- ADR-026 atomic spend reservation (EXEC-07).
--
-- The pre-call spend check in migration 010 / lab.platform.spend only refused
-- when ALREADY-RECORDED spend was >= cap. It did not reserve the *next* call's
-- maximum cost, so (a) a single large call could overshoot the cap and (b) two
-- concurrent calls could each read spend < cap, both fire, and jointly cross it
-- (a read-then-call-then-write race). ADR-026 §82-101 requires a call that
-- WOULD exceed the cap to be refused BEFORE HTTP.
--
-- This table holds outstanding reservations. lab.platform.spend.reserve_spend
-- takes a per-(actor,day,tier) advisory lock, sums recorded spend + outstanding
-- reservations, and refuses if adding the call's max cost would cross the cap —
-- all in one transaction, so concurrent reservations serialize and cannot both
-- cross. finalize_spend converts a reservation to recorded spend (idempotent on
-- the reservation id) and clears it; release_spend clears an unused one.
--
-- Stored in micros (1 USD = 1_000_000), matching actor_spend (migration 010).
-- Additive + idempotent.
BEGIN;

CREATE TABLE IF NOT EXISTS spend_reservations (
  reservation_id   text PRIMARY KEY,
  actor            text NOT NULL,
  day              date NOT NULL,
  tier             smallint NOT NULL,
  reserved_micros  bigint NOT NULL,
  status           text NOT NULL DEFAULT 'reserved',
  created_at       timestamptz NOT NULL DEFAULT NOW(),
  settled_at       timestamptz,
  CONSTRAINT spend_reservations_tier_check CHECK (tier IN (0, 1, 2)),
  CONSTRAINT spend_reservations_micros_nonneg CHECK (reserved_micros >= 0),
  CONSTRAINT spend_reservations_status_check
    CHECK (status IN ('reserved', 'finalized', 'released'))
);

-- Hot path: sum outstanding reservations for one actor/day/tier.
CREATE INDEX IF NOT EXISTS idx_spend_reservations_outstanding
  ON spend_reservations (actor, day, tier)
  WHERE status = 'reserved';

INSERT INTO schema_migrations (version) VALUES ('028_execution_spend_reservation')
  ON CONFLICT DO NOTHING;

COMMIT;
