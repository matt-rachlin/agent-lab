-- 010_actor_spend.sql
-- ADR-026 cost-gated tier authority: per-actor per-day spend ledger.
--
-- Every LAR call that routes through LiteLLM increments this table with
-- the response's `usage.cost_usd`. The runtime checks the running total
-- against the per-actor per-day cap BEFORE firing the next call; if the
-- cap is reached, the call is refused (side_effect="denied_spend_cap").
--
-- Tier is recorded so caps can differ per tier (tier-0 = unlimited,
-- tier-1 = $2 default, tier-2 = $5 default).
--
-- Stored in micros (1 USD = 1_000_000) so we never lose precision to
-- float arithmetic. Caps are in micros too.
BEGIN;

CREATE TABLE IF NOT EXISTS actor_spend (
  actor               text NOT NULL,
  day                 date NOT NULL,
  tier                smallint NOT NULL,
  usd_spent_micros    bigint NOT NULL DEFAULT 0,
  call_count          integer NOT NULL DEFAULT 0,
  last_call_at        timestamptz,
  PRIMARY KEY (actor, day, tier),
  CONSTRAINT actor_spend_tier_check CHECK (tier IN (0, 1, 2)),
  CONSTRAINT actor_spend_spent_nonneg CHECK (usd_spent_micros >= 0)
);

CREATE INDEX IF NOT EXISTS idx_actor_spend_actor_day ON actor_spend(actor, day);

-- Per-actor per-tier caps. NULL cap = unlimited (tier-0 default).
CREATE TABLE IF NOT EXISTS actor_spend_caps (
  actor               text NOT NULL,
  tier                smallint NOT NULL,
  cap_micros_per_day  bigint,
  PRIMARY KEY (actor, tier),
  CONSTRAINT actor_spend_caps_tier_check CHECK (tier IN (0, 1, 2)),
  CONSTRAINT actor_spend_caps_nonneg CHECK (cap_micros_per_day IS NULL OR cap_micros_per_day >= 0)
);

-- Seed: ADR-026 defaults for the special actor "*" (= every actor unless
-- overridden). Tier-0 unlimited; tier-1 $2/day; tier-2 $5/day.
INSERT INTO actor_spend_caps (actor, tier, cap_micros_per_day) VALUES
  ('*', 0, NULL),
  ('*', 1, 2000000),
  ('*', 2, 5000000)
ON CONFLICT (actor, tier) DO NOTHING;

INSERT INTO schema_migrations (version) VALUES ('010_actor_spend')
  ON CONFLICT DO NOTHING;

COMMIT;
