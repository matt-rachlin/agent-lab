-- 029_exprun_run_markers.sql
-- Lightweight per-RUN marker for ExpRun-driven experiments (DB-sync gap fix).
--
-- The problem: `experiment_runs` is LLM-eval-shaped — NOT-NULL FKs to
-- `models`/`tasks`/`config_hash` — so it only fits the 2-of-~10 ExpRun families
-- that are model×task sweeps. Interp / diffusion / agent / NLI ExpRuns have no
-- `model_id` or `task_id` to give it, so they NEVER register a run there and
-- `lab exp list` shows them `planned / 0 runs` forever, even after they finish.
-- Forcing them in would fabricate model_ids or pollute `models`.
--
-- The fix: a SEPARATE, ontology-free marker — one row per ExpRun `run_id`,
-- carrying only what every family already produces (slug, out_dir, cell counts,
-- status, provenance). NO FK to models/tasks: that decoupling is the whole
-- point — the same shape fits every ExpRun family uniformly. `exp_slug` is a
-- SOFT link to `experiments.slug` (no hard FK: a run may record a label variant
-- like `EXP-082-METRIC-RELIABILITY` for a DB row `EXP-082`, and slugs are not
-- guaranteed to pre-exist at write time — the read side matches tolerantly).
--
-- Additive + idempotent (CREATE ... IF NOT EXISTS). Safe to re-run.

BEGIN;

CREATE TABLE IF NOT EXISTS exprun_runs (
  run_id        text PRIMARY KEY,                    -- ExpRun.run_id (12-hex)
  exp_slug      text NOT NULL,                       -- as recorded by the driver (soft link)
  out_dir       text,                                -- analysis/<exp> the run wrote to
  n_cells       integer,
  n_verified    integer,
  status        text NOT NULL DEFAULT 'running',     -- done|error|running
  mlflow_run_id text,
  git_sha       text,
  started_at    timestamptz,
  completed_at  timestamptz,
  created_at    timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT exprun_runs_status_check
    CHECK (status = ANY (ARRAY['done'::text, 'error'::text, 'running'::text]))
);

-- The read-side join (lab.core.experiment.list_experiments/get_experiment)
-- counts markers per experiment by exact-or-prefix slug match, so index the
-- soft-link column.
CREATE INDEX IF NOT EXISTS exprun_runs_exp_slug_idx ON exprun_runs (exp_slug);
CREATE INDEX IF NOT EXISTS exprun_runs_status_idx ON exprun_runs (status);

-- Grants: ExpRun writes this from the sweep process, which for containerized
-- experiments runs under lab_agent_runtime. Guarded so a DB without that role
-- (pre-migration 019) still migrates cleanly. Mirrors migration 024.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lab_agent_runtime') THEN
    GRANT SELECT, INSERT, UPDATE ON exprun_runs TO lab_agent_runtime;
    -- The status flip on `experiments` needs UPDATE on that table too.
    GRANT SELECT, UPDATE ON experiments TO lab_agent_runtime;
  END IF;
END $$;

INSERT INTO schema_migrations (version) VALUES ('029_exprun_run_markers')
  ON CONFLICT DO NOTHING;

COMMIT;
