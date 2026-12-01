-- 020_crew_coordination.sql
-- crew: durable cross-session coordination (ADR-069, replaces claude-nexus).
--
-- Postgres (db `lab`) is the SOURCE OF TRUTH for the coordination fabric so it
-- survives a Valkey outage and a not-yet-live target session — the exact SPOF
-- that killed claude-nexus (Valkey-only, zero error handling). Valkey pub/sub is
-- an optional real-time layer layered on top by `lab.crew.bus` (fail-soft).
--
-- Three surfaces:
--   crew_session  — the roster: who is here (identity keyed on the Claude Code
--                   session_id, which is stable across /clear and --resume).
--   crew_claim    — what each session is writing; overlap detection turns the
--                   parallel-writer hazard into a mechanism, not a convention.
--   crew_message  — a durable per-recipient inbox (survives the target being
--                   offline); addressable by name or role, plus broadcast.
--   crew_event    — append-only audit + the TUI's history feed.
--
-- Additive + idempotent (CREATE ... IF NOT EXISTS). `lab.crew.store.ensure_schema`
-- execs this same file, so a session can self-provision without `just db-migrate`.

BEGIN;

-- ── roster ─────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS crew_session (
  session_id      text PRIMARY KEY,               -- CLAUDE_CODE_SESSION_ID
  name            text UNIQUE NOT NULL,            -- crew-owned friendly name
  role            text,                            -- agent | human | <launcher>
  host            text NOT NULL DEFAULT '',
  cwd             text,
  worktree        text,
  branch          text,
  pid             integer,
  tmux_session    text,                            -- optional live-nudge address
  transcript_path text,                            -- liveness proxy (mtime)
  status          text NOT NULL DEFAULT 'idle',
  activity        text,                            -- one-line "what I'm doing"
  gpu_holder      boolean NOT NULL DEFAULT false,
  started_at      timestamptz NOT NULL DEFAULT now(),
  last_seen       timestamptz NOT NULL DEFAULT now(),
  meta            jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS crew_session_status_idx  ON crew_session (status);
CREATE INDEX IF NOT EXISTS crew_session_lastseen_idx ON crew_session (last_seen);

-- ── claims ───────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS crew_claim (
  id          bigserial PRIMARY KEY,
  session_id  text NOT NULL REFERENCES crew_session (session_id) ON DELETE CASCADE,
  resource    text NOT NULL,                       -- path | glob | EXP | resource
  kind        text NOT NULL DEFAULT 'path',        -- path | exp | gpu | resource
  mode        text NOT NULL DEFAULT 'write',       -- write | read
  note        text,
  active      boolean NOT NULL DEFAULT true,
  created_at  timestamptz NOT NULL DEFAULT now(),
  released_at timestamptz
);
-- Overlap queries only ever scan active claims.
CREATE INDEX IF NOT EXISTS crew_claim_active_idx ON crew_claim (resource) WHERE active;
CREATE INDEX IF NOT EXISTS crew_claim_session_idx ON crew_claim (session_id) WHERE active;

-- ── inbox ────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS crew_message (
  id           bigserial PRIMARY KEY,
  from_session text,
  from_name    text,
  to_name      text,                               -- one of to_name/to_role/broadcast
  to_role      text,
  broadcast    boolean NOT NULL DEFAULT false,
  body         text NOT NULL,
  created_at   timestamptz NOT NULL DEFAULT now(),
  read_at      timestamptz,
  delivered    boolean NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS crew_message_to_name_idx ON crew_message (to_name, read_at);
CREATE INDEX IF NOT EXISTS crew_message_to_role_idx ON crew_message (to_role, read_at);
CREATE INDEX IF NOT EXISTS crew_message_broadcast_idx ON crew_message (created_at) WHERE broadcast;

-- ── event log ────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS crew_event (
  id         bigserial PRIMARY KEY,
  ts         timestamptz NOT NULL DEFAULT now(),
  session_id text,
  kind       text NOT NULL,
  payload    jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS crew_event_ts_idx ON crew_event (ts);

-- ── grants ───────────────────────────────────────────────────────────────────
-- Coordination data is not a crown jewel; the containerized runtime role may
-- participate (register/claim/message). Guarded so a DB without the role (role
-- added in 019) still migrates cleanly.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lab_agent_runtime') THEN
    GRANT SELECT, INSERT, UPDATE ON crew_session, crew_claim, crew_message, crew_event
      TO lab_agent_runtime;
    GRANT USAGE, SELECT ON SEQUENCE
      crew_claim_id_seq, crew_message_id_seq, crew_event_id_seq
      TO lab_agent_runtime;
  END IF;
END $$;

INSERT INTO schema_migrations (version) VALUES ('020_crew_coordination')
  ON CONFLICT DO NOTHING;

COMMIT;
