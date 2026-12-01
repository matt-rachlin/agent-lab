-- 023_gen_jobs_cloud_approval.sql
-- Cloud approval-gating for gen_jobs (Phase 4; ADR-076 rule 7 + ADR-073 §4).
--
-- The cloud request broker (lab.diffusion.backends.cloud.CloudBroker) writes a
-- gen_jobs row that a human must approve before any spend happens, and enforces
-- a monthly $25 cap (plan §8.3) over the current month's cloud rows. Two additive
-- changes make that representable without touching the 022 schema:
--
--   1. `created_at` — the 022 gen_jobs table has only started_at/finished_at
--      (both NULL until the job runs), so "sum(cost_usd) of THIS MONTH's cloud
--      rows" had no timestamp to filter on. Add a NOT NULL DEFAULT now() column.
--   2. Relax the status CHECK to admit the two approval-lifecycle states the
--      broker needs: 'pending_approval' (submitted, awaiting a human) and
--      'denied' (a human refused it). 'queued'/'running'/'succeeded'/'failed'
--      keep their 022 meaning; an approved cloud job transitions
--      pending_approval -> queued.
--
-- Additive + idempotent.

BEGIN;

-- 1. created_at (idempotent add; backfills existing rows to now()).
ALTER TABLE gen_jobs ADD COLUMN IF NOT EXISTS created_at timestamptz NOT NULL DEFAULT now();
CREATE INDEX IF NOT EXISTS gen_jobs_created_idx ON gen_jobs (created_at);

-- Index for the broker's monthly-cap sum over cloud rows.
CREATE INDEX IF NOT EXISTS gen_jobs_backend_created_idx ON gen_jobs (backend, created_at);

-- 2. Relax the status CHECK. The 022 inline CHECK is auto-named
--    gen_jobs_status_check; drop-if-exists then re-add the widened set so this
--    migration is safe to re-run and safe on a DB where the name differs.
ALTER TABLE gen_jobs DROP CONSTRAINT IF EXISTS gen_jobs_status_check;
ALTER TABLE gen_jobs ADD CONSTRAINT gen_jobs_status_check
    CHECK (status IN (
        'pending_approval',  -- cloud submit awaiting human approval (ADR-076 r7)
        'denied',            -- a human refused the cloud submit
        'queued',
        'running',
        'succeeded',
        'failed'
    ));

INSERT INTO schema_migrations (version) VALUES ('023_gen_jobs_cloud_approval')
  ON CONFLICT DO NOTHING;

COMMIT;
