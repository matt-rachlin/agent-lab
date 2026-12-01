-- 012_prompt_registry.sql
-- Prompt registry (ADR-034, Phase 1 A of the 2026-06-18 agent-build plan).
--
-- Bodies under packages/lab-bodies inline prompt strings today, which makes
-- MLflow runs lose reproducibility on body edits. This table is the
-- canonical, content-addressed home for prompt text. Bodies fetch via
-- (name, version) or (sha256); `prompt_sha` is the join key on MLflow runs.
--
-- CDX-05: migration 001 ALSO creates a table named `prompts`, with an
-- INCOMPATIBLE legacy shape:
--     001: prompts(prompt_id, family, version, content_sha256, content, notes, registered_at)
--     012: prompts(prompt_id, name,   version, sha256,         body,    metadata, created_at, retired_at)
-- The runtime (lab.core.prompts) needs the 012 shape. The original 012 used
-- `CREATE TABLE IF NOT EXISTS`, which on a clean DB is a NO-OP (001's table is
-- already there) and then `CREATE INDEX ... ON prompts (name)` aborted the
-- transaction because `name` did not exist. Fix: reconcile whatever `prompts`
-- exists to the target shape, idempotently — safe on a fresh DB (001's empty
-- legacy table present), on a DB already at the 012 shape, and on a legacy DB
-- with rows (columns are RENAMED, so data is preserved).
BEGIN;

DO $$
BEGIN
  -- No prompts table at all (defensive — 001 normally created one): make the
  -- target shape directly.
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.tables
    WHERE table_schema = 'public' AND table_name = 'prompts'
  ) THEN
    CREATE TABLE prompts (
        prompt_id  SERIAL PRIMARY KEY,
        name       TEXT NOT NULL,
        version    TEXT NOT NULL,
        sha256     TEXT NOT NULL,
        body       TEXT NOT NULL,
        metadata   JSONB NOT NULL DEFAULT '{}'::jsonb,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        retired_at TIMESTAMPTZ
    );
  END IF;

  -- Legacy(001) -> target(012) column renames. Each guarded on (old exists AND
  -- new absent) so the block is re-runnable and a no-op once converted. The
  -- 001 UNIQUE(content_sha256) constraint survives the rename and keeps
  -- enforcing uniqueness on `sha256`.
  IF EXISTS (SELECT 1 FROM information_schema.columns
             WHERE table_name = 'prompts' AND column_name = 'family')
     AND NOT EXISTS (SELECT 1 FROM information_schema.columns
                     WHERE table_name = 'prompts' AND column_name = 'name') THEN
    ALTER TABLE prompts RENAME COLUMN family TO name;
  END IF;
  IF EXISTS (SELECT 1 FROM information_schema.columns
             WHERE table_name = 'prompts' AND column_name = 'content_sha256')
     AND NOT EXISTS (SELECT 1 FROM information_schema.columns
                     WHERE table_name = 'prompts' AND column_name = 'sha256') THEN
    ALTER TABLE prompts RENAME COLUMN content_sha256 TO sha256;
  END IF;
  IF EXISTS (SELECT 1 FROM information_schema.columns
             WHERE table_name = 'prompts' AND column_name = 'content')
     AND NOT EXISTS (SELECT 1 FROM information_schema.columns
                     WHERE table_name = 'prompts' AND column_name = 'body') THEN
    ALTER TABLE prompts RENAME COLUMN content TO body;
  END IF;
  IF EXISTS (SELECT 1 FROM information_schema.columns
             WHERE table_name = 'prompts' AND column_name = 'registered_at')
     AND NOT EXISTS (SELECT 1 FROM information_schema.columns
                     WHERE table_name = 'prompts' AND column_name = 'created_at') THEN
    ALTER TABLE prompts RENAME COLUMN registered_at TO created_at;
  END IF;

  -- Additive columns the runtime needs (no-ops when already present).
  ALTER TABLE prompts ADD COLUMN IF NOT EXISTS metadata   JSONB NOT NULL DEFAULT '{}'::jsonb;
  ALTER TABLE prompts ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
  ALTER TABLE prompts ADD COLUMN IF NOT EXISTS retired_at TIMESTAMPTZ;
END $$;

-- Unique constraints the runtime dedups on (register() checks both).
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'prompts_name_version_key') THEN
    ALTER TABLE prompts ADD CONSTRAINT prompts_name_version_key UNIQUE (name, version);
  END IF;
END $$;
DO $$ BEGIN
  -- Only add a sha256 uniqueness constraint if neither the 012 name nor the
  -- inherited 001 constraint (renamed column, original constraint name) exists.
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'prompts_sha256_key')
     AND NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'prompts_content_sha256_key') THEN
    ALTER TABLE prompts ADD CONSTRAINT prompts_sha256_key UNIQUE (sha256);
  END IF;
END $$;

CREATE INDEX IF NOT EXISTS prompts_name_idx ON prompts (name);
CREATE INDEX IF NOT EXISTS prompts_sha_idx  ON prompts (sha256);

INSERT INTO schema_migrations (version) VALUES ('012_prompt_registry')
  ON CONFLICT DO NOTHING;

COMMIT;
