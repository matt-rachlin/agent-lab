-- 009_composition_attribution.sql
-- ADR-014 §5 attribution support for EXP-018.
--
-- Each composition-pipeline cell that runs writes one row here:
--   - structural fields (pipeline_ok, stage_outputs, error_stage_name) are
--     written by the runner at cell-completion time.
--   - the harness verdict fields (attrib, rule_fired, labeled_at) are
--     written later by `lab analyze attribute SLUG`, which inspects the
--     stage_outputs against the cell's eval_results.
--
-- The split lets the verdict be re-derived without re-running the sweep:
-- changes to the labeler's rules are a `lab analyze attribute` re-run, not
-- a sweep restart.
BEGIN;

CREATE TABLE IF NOT EXISTS composition_attribution (
  run_id           text PRIMARY KEY REFERENCES experiment_runs(run_id) ON DELETE CASCADE,
  experiment_slug  text NOT NULL,
  pipeline_ok      boolean NOT NULL,
  stage_outputs    JSONB,
  error_stage      integer,
  error_stage_name text,
  error            text,
  -- Verdict (filled post-hoc by lab analyze attribute):
  attrib           text,
  rule_fired       text,
  labeled_at       timestamptz,
  CONSTRAINT compattr_attrib_check CHECK (
    attrib IS NULL OR attrib IN ('researcher', 'verifier', 'both', 'unknown')
  )
);

CREATE INDEX IF NOT EXISTS idx_compattr_experiment_slug
  ON composition_attribution(experiment_slug);

CREATE INDEX IF NOT EXISTS idx_compattr_unlabeled
  ON composition_attribution(experiment_slug)
  WHERE attrib IS NULL;

INSERT INTO schema_migrations (version) VALUES ('009_composition_attribution')
  ON CONFLICT DO NOTHING;

COMMIT;
