-- 017_spend_idempotency.sql
-- ADR-026 spend-ledger idempotency: dedup key for per-call spend records.
--
-- `lab.platform.spend.record_spend` now accepts an `idempotency_key` (the
-- LiteLLM request id at the LLM chokepoint, or the sweep runner's run_id).
-- Before incrementing the `actor_spend` aggregate it claims the key here in
-- the SAME transaction; a second `record_spend` with the same key is a
-- no-op. This closes the "spend ledger double-counts on retries" review
-- finding: the LLM chokepoint's post-call record and the sweep runner's
-- `_insert_run` ON CONFLICT DO UPDATE re-run path can no longer both add the
-- same dollars twice.
--
-- Stored in micros (1 USD = 1_000_000), matching the actor_spend convention
-- (migration 010). The row also captures actor/day/tier for post-hoc audit
-- of which dispatch a given key belonged to.
--
-- Additive + idempotent.
BEGIN;

CREATE TABLE IF NOT EXISTS spend_idempotency (
  idempotency_key   text PRIMARY KEY,
  actor             text NOT NULL,
  day               date NOT NULL,
  tier              smallint NOT NULL,
  usd_spent_micros  bigint NOT NULL DEFAULT 0,
  recorded_at       timestamptz NOT NULL DEFAULT NOW(),
  CONSTRAINT spend_idempotency_tier_check CHECK (tier IN (0, 1, 2)),
  CONSTRAINT spend_idempotency_spent_nonneg CHECK (usd_spent_micros >= 0)
);

CREATE INDEX IF NOT EXISTS idx_spend_idempotency_actor_day
  ON spend_idempotency(actor, day);

INSERT INTO schema_migrations (version) VALUES ('017_spend_idempotency')
  ON CONFLICT DO NOTHING;

COMMIT;
