-- 030_bundle_registry.sql
-- Agent-System Bundle lifecycle registry — Postgres-durable backing (ADR-079 §2).
--
-- The ASB manifest is immutable and content-addressed, so its lifecycle *state*
-- (declared → certified → deployed → retired) cannot live inside it. That state
-- lives here, in a registry keyed by digest, mirroring the file-backed layout the
-- registry shipped with. Postgres (db `lab`) is the source of truth so a Bundle's
-- state survives a box reboot and is visible across sessions.
--
-- Two tables:
--   bundle_records      — one row per digest: the sealed manifest (jsonb) + its
--                         current lifecycle state.
--   bundle_transitions  — append-only lifecycle history; `seq` orders the
--                         transitions per digest (UNIQUE(digest,seq)).
--
-- Additive + idempotent (CREATE ... IF NOT EXISTS). `lab.heddle.bundle._pg_store.
-- ensure_schema` execs this same file, so a process can self-provision without
-- `just db-migrate`.

BEGIN;

-- ── the digest-keyed registry ────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS bundle_records (
  digest      text PRIMARY KEY,                       -- sha256:… content address
  name        text NOT NULL,
  version     integer NOT NULL,
  state       text NOT NULL DEFAULT 'declared',       -- declared|certified|deployed|retired
  manifest    jsonb NOT NULL,                          -- by-alias model_dump of the sealed manifest
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now()
);

-- ── append-only lifecycle history ────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS bundle_transitions (
  id        bigserial PRIMARY KEY,
  digest    text NOT NULL REFERENCES bundle_records (digest) ON DELETE CASCADE,
  to_state  text NOT NULL,
  at        timestamptz NOT NULL,                     -- caller-supplied, tz-aware (not DEFAULT now())
  note      text NOT NULL DEFAULT '',
  evidence  text,
  seq       integer NOT NULL,
  UNIQUE (digest, seq)
);
CREATE INDEX IF NOT EXISTS bundle_transitions_digest_idx ON bundle_transitions (digest, seq);

-- ── grants ───────────────────────────────────────────────────────────────────
-- Registering/advancing a Bundle is not a crown jewel; the containerized runtime
-- role may read + write its own registry rows. Guarded so a DB without the role
-- (added in migration 019) still migrates cleanly. No DELETE — teardown/retention
-- runs as the owner.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lab_agent_runtime') THEN
    GRANT SELECT, INSERT, UPDATE ON bundle_records, bundle_transitions TO lab_agent_runtime;
    GRANT USAGE, SELECT ON SEQUENCE bundle_transitions_id_seq TO lab_agent_runtime;
  END IF;
END $$;

INSERT INTO schema_migrations (version) VALUES ('030_bundle_registry')
  ON CONFLICT DO NOTHING;

COMMIT;
