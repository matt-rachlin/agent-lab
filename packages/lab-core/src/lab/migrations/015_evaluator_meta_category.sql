-- 015_evaluator_meta_category.sql
-- Add 'meta' to the evaluators.category CHECK constraint.
--
-- Phase 3 (EXP-049 dep): the CF paired-eval scorer registers under
-- category='meta'. Meta evaluators don't score a single (run, task)
-- in isolation — they consume eval_results from multiple runs and
-- emit a delta/regression verdict. See
-- packages/lab-eval/src/lab/eval/builtin/cf_paired_scorer.py.
--
-- Additive + idempotent.

BEGIN;

DO $$ BEGIN
  IF EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'evaluators_category_check'
  ) THEN
    ALTER TABLE evaluators DROP CONSTRAINT evaluators_category_check;
  END IF;
END $$;

ALTER TABLE evaluators
  ADD CONSTRAINT evaluators_category_check
  CHECK (category IN ('deterministic','llm_judge','human','external','meta'));

COMMIT;
