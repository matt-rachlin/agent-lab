-- 024_labjobs_durable.sql
-- labjobs v2: durable semantic job registry + board (ADR-077, rebuild).
--
-- Postgres (db `lab`) is the SOURCE OF TRUTH for job identity and lifecycle so a
-- job survives a Valkey outage, a client crash, and a box reboot — the exact
-- SPOF that made labjobs v1 (Valkey hashes with a 60 s TTL) a display, not a
-- registry. Valkey keeps the `labjobs:*` namespace as the LIVE layer only (bar
-- updates, log lines, heartbeats, pub/sub); `labjobsd` reconciles Valkey → PG.
--
-- Two tables:
--   labjob        — one semantic card per unit of work (kind/title/description/
--                   issuer/links/status/callback…), retained until explicitly
--                   cleared (nothing auto-vanishes; §3).
--   labjob_event  — append-only lifecycle audit + the TUI history feed
--                   (job.start | job.update | callback.* | transition.rejected…).
--
-- Additive + idempotent (CREATE ... IF NOT EXISTS). `lab.platform.labjobs._store.
-- ensure_schema` execs this same file, so a process can self-provision without
-- `just db-migrate`.

BEGIN;

-- ── the job registry ─────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS labjob (
  job_id        text PRIMARY KEY,                     -- ULID (26-char Crockford)
  kind          text NOT NULL DEFAULT 'adhoc',        -- experiment|pipeline|agent-run|service|adhoc|unregistered
  title         text NOT NULL,
  description   text,
  issuer        text,                                 -- crew name | timer:<unit> | user:<login> | pueue
  issuer_session text,                                -- crew session_id when applicable
  host          text NOT NULL DEFAULT '',
  pid           integer,
  status        text NOT NULL DEFAULT 'queued',
  links         jsonb NOT NULL DEFAULT '{}'::jsonb,   -- exp|pueue_task|mlflow_run|container|trace_path|gpuw_job|heddle_run|adr
  resources     jsonb NOT NULL DEFAULT '{}'::jsonb,   -- {gpu,vram_mb,ram_gb}
  progress      jsonb NOT NULL DEFAULT '{}'::jsonb,   -- snapshot folded from Valkey by labjobsd
  est_seconds   integer,
  callback      jsonb,                                -- one spec or a list of specs (§4)
  callback_delivered_at timestamptz,                  -- once-only delivery guard
  error         text,
  degraded      boolean NOT NULL DEFAULT false,       -- ran Valkey-only while PG was down
  created_at    timestamptz NOT NULL DEFAULT now(),
  started_at    timestamptz,
  finished_at   timestamptz,
  last_hb       timestamptz,
  cleared_at    timestamptz,
  cleared_by    text,
  meta          jsonb NOT NULL DEFAULT '{}'::jsonb
);
-- The board only ever scans uncleared jobs; ordering is status then recency.
CREATE INDEX IF NOT EXISTS labjob_board_idx
  ON labjob (status, created_at) WHERE cleared_at IS NULL;
CREATE INDEX IF NOT EXISTS labjob_issuer_idx
  ON labjob (issuer) WHERE cleared_at IS NULL;

-- ── lifecycle audit + history feed ───────────────────────────────────────────
CREATE TABLE IF NOT EXISTS labjob_event (
  id      bigserial PRIMARY KEY,
  ts      timestamptz NOT NULL DEFAULT now(),
  job_id  text NOT NULL REFERENCES labjob (job_id) ON DELETE CASCADE,
  type    text NOT NULL,                              -- job.start|job.update|callback.*|transition.rejected
  payload jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS labjob_event_job_idx ON labjob_event (job_id, ts);
CREATE INDEX IF NOT EXISTS labjob_event_ts_idx ON labjob_event (ts);

-- ── grants ───────────────────────────────────────────────────────────────────
-- Job registration is not a crown jewel; the containerized runtime role may
-- register/adopt/advance its own jobs. Guarded so a DB without the role (added
-- in migration 019) still migrates cleanly.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lab_agent_runtime') THEN
    GRANT SELECT, INSERT, UPDATE ON labjob, labjob_event TO lab_agent_runtime;
    GRANT USAGE, SELECT ON SEQUENCE labjob_event_id_seq TO lab_agent_runtime;
  END IF;
END $$;

INSERT INTO schema_migrations (version) VALUES ('024_labjobs_durable')
  ON CONFLICT DO NOTHING;

COMMIT;
