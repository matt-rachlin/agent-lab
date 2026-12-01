-- 011_composition_counterfactuals.sql
-- Counterfactual replay sidecar (B10 v1, 2026-06-17).
--
-- Each row records ONE counterfactual replay of a composition_pipeline cell:
-- "what if stage <stage_index_swapped> had emitted <substitute> instead of
-- its actual output?". The original run stays in experiment_runs +
-- composition_attribution untouched; this table is purely additive.
--
-- Multiple replays of the same run are allowed (different swap points or
-- substitutes) — `replay_id` is the surrogate key, `(run_id,
-- stage_index_swapped, substitute_summary)` is the natural-key
-- de-duplication key used by the CLI's upsert.
--
-- Methodology refs: CAR (arXiv:2606.08275), CausalFlow (arXiv:2605.25338),
-- Reflect (arXiv:2606.09071). See docs/runbooks/counterfactual-replay-methodology.md.
BEGIN;

CREATE TABLE IF NOT EXISTS composition_counterfactuals (
  replay_id              SERIAL PRIMARY KEY,
  run_id                 TEXT NOT NULL REFERENCES experiment_runs(run_id) ON DELETE CASCADE,
  stage_index_swapped    INTEGER NOT NULL,
  substitute_summary     TEXT NOT NULL,  -- first 200 chars of the substitute (str(substitute)[:200])
  flip                   TEXT NOT NULL CHECK (flip IN ('ok_to_fail','fail_to_ok','stayed_ok','stayed_fail')),
  original_ok            BOOLEAN NOT NULL,
  replay_ok              BOOLEAN NOT NULL,
  original_error_stage   TEXT,
  replay_error_stage     TEXT,
  diff                   JSONB,         -- full diff_pipeline_results dict
  replay_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (run_id, stage_index_swapped, substitute_summary)
);

CREATE INDEX IF NOT EXISTS idx_compcf_run_id
  ON composition_counterfactuals(run_id);

CREATE INDEX IF NOT EXISTS idx_compcf_flip
  ON composition_counterfactuals(flip);

INSERT INTO schema_migrations (version) VALUES ('011_composition_counterfactuals')
  ON CONFLICT DO NOTHING;

COMMIT;
