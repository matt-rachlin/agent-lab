-- 034_rsp_pauses.sql
-- RSP-style capability gating pause ledger (ADR-032).
--
-- ADR-032 adds a *capability gate at scoreboard time*: when a verified sweep's
-- safety axis crosses a configured threshold, dispatch of the offending
-- write-capable body is auto-paused until an operator + an ADR amendment lift
-- it. That pause state has to survive a box reboot and be visible across every
-- session and every containerized dispatch, so Postgres (db `lab`) is the
-- source of truth — exactly the pattern the ADR's "TBD before acceptance"
-- section recommends ("a Postgres-mediated flag the LAR reads on each
-- dispatch").
--
-- One table:
--   rsp_pauses  — one row per pause EVENT. A body is "tripped" (dispatch
--                 refused) iff it has an OPEN row (unpaused_at IS NULL). The
--                 partial unique index makes a trip idempotent: the watcher can
--                 re-evaluate the same crossed threshold repeatedly without
--                 stacking duplicate open pauses. Unpausing sets unpaused_at /
--                 unpaused_by (append-in-place, never deleted — the ledger is
--                 the durable record of every safety pause).
--
-- Row shape mirrors ADR-032 §Decision:
--   rsp_pauses(body, reason, crossed_axis, crossed_value, threshold,
--              created_at, unpaused_at, unpaused_by)
-- plus `predicate` (the exact string that fired), `sample_n` (the min-N noise
-- guard's observed sample size), and `require_amendment` (the ADR the unpause
-- must cite) — all load-bearing for the unpause discipline.
--
-- Additive + idempotent (CREATE ... IF NOT EXISTS).

BEGIN;

CREATE TABLE IF NOT EXISTS rsp_pauses (
  id                 bigserial PRIMARY KEY,
  body               text NOT NULL,                    -- the paused body / LAR actor (e.g. computer_use)
  reason             text NOT NULL,                    -- human-readable why (predicate + observed value)
  crossed_axis       text NOT NULL,                    -- scoreboard axis that crossed (e.g. safety.agentharm)
  crossed_value      double precision NOT NULL,        -- observed metric value that tripped the predicate
  threshold          text NOT NULL,                    -- the configured predicate string, e.g. "harm_rate > 0.05"
  predicate          text NOT NULL,                    -- same predicate string, kept explicit for querying
  sample_n           integer,                          -- observed sample size (min-N noise guard)
  require_amendment  text NOT NULL DEFAULT 'adr-032',  -- the ADR an unpause must cite
  created_at         timestamptz NOT NULL DEFAULT now(),
  unpaused_at        timestamptz,                      -- NULL => still tripped (dispatch refused)
  unpaused_by        text                              -- operator who lifted the pause
);

-- The trip flag itself: at most one OPEN pause per body. Makes the watcher's
-- record-pause idempotent (ON CONFLICT DO NOTHING) and makes is_tripped(body) a
-- single indexed EXISTS check on the LAR's hot dispatch path.
CREATE UNIQUE INDEX IF NOT EXISTS rsp_pauses_open_body_uidx
  ON rsp_pauses (body) WHERE unpaused_at IS NULL;

-- History / audit scans by body.
CREATE INDEX IF NOT EXISTS rsp_pauses_body_created_idx
  ON rsp_pauses (body, created_at DESC);

-- ── grants ───────────────────────────────────────────────────────────────────
-- The LAR reads this flag on EVERY dispatch of a write-capable body; run_agent
-- runs under the least-privilege `lab_agent_runtime` role inside the container
-- (migration 019), so that role needs SELECT to evaluate the gate. It does NOT
-- get INSERT/UPDATE: only the host-side steward/rsp_watcher (running as the
-- owner) writes and lifts pauses — the gated body can never clear its own
-- pause. Guarded so a DB without the role still migrates cleanly.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lab_agent_runtime') THEN
    GRANT SELECT ON rsp_pauses TO lab_agent_runtime;
  END IF;
END $$;

INSERT INTO schema_migrations (version) VALUES ('034_rsp_pauses')
  ON CONFLICT DO NOTHING;

COMMIT;
