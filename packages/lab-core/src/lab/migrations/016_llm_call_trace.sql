-- 016_llm_call_trace.sql
-- Per-call LLM usage sink for actor/stage-attributed profiling.
--
-- Build-vs-adopt scan (docs/runbooks/nemo-agent-toolkit.md §3b / §4b): the
-- lab already COMPUTES per-call latency / cost / tokens / actor / tier inside
-- `lab.platform.litellm_client.lab_completion`, but only emits them to a
-- labjob log line + returns them. Nothing persists them to a queryable sink
-- (frontier calls hit the ledger; MLflow gets only tier/model tags). This
-- table is that sink — the missing ingredient for the nvidia-nat
-- `parent_function`-attributed rollup, lab-native.
--
-- Written by `lab.platform.usage_trace.record_usage`, which the LLM entry
-- points call ONLY when `LAB_USAGE_TRACE` is enabled (opt-in; soft-degrades
-- to a no-op when the DB is unreachable, like `persist_message`). Rolled up
-- by `profile_by_actor` / `profile_by_stage` in the same module.
--
-- Schema notes:
--   * `actor` — the agent node (e.g. "agent:critic" threaded by
--     composition.agent_as_tool); always present. Drives profile_by_actor.
--   * `stage` — composition stage id (ADR-014 §5 / ADR-033); nullable
--     because a bare lab_completion call outside a pipeline has none.
--   * `trace_id` / `run_id` — composition trace + experiment run, for
--     scoping a rollup to one pipeline run / one EXP cell. Nullable.
--   * `cost_usd_micros` — cost in micros (1 USD = 1_000_000), matching the
--     actor_spend convention (migration 010) so we never lose precision.
--   * `elapsed_ms` — wall-clock latency of the call.
--
-- Additive + idempotent.
BEGIN;

CREATE TABLE IF NOT EXISTS llm_call_trace (
    id                BIGSERIAL PRIMARY KEY,
    trace_id          TEXT,
    run_id            TEXT,
    actor             TEXT NOT NULL,
    stage             TEXT,
    model             TEXT NOT NULL,
    layer             TEXT NOT NULL,
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens      INTEGER NOT NULL DEFAULT 0,
    cost_usd_micros   BIGINT NOT NULL DEFAULT 0,
    elapsed_ms        INTEGER NOT NULL DEFAULT 0,
    purpose           TEXT NOT NULL DEFAULT '',
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT llm_call_trace_cost_nonneg CHECK (cost_usd_micros >= 0),
    CONSTRAINT llm_call_trace_elapsed_nonneg CHECK (elapsed_ms >= 0)
);

CREATE INDEX IF NOT EXISTS llm_call_trace_trace_idx ON llm_call_trace (trace_id);
CREATE INDEX IF NOT EXISTS llm_call_trace_run_idx ON llm_call_trace (run_id);
CREATE INDEX IF NOT EXISTS llm_call_trace_actor_idx ON llm_call_trace (actor);

INSERT INTO schema_migrations (version) VALUES ('016_llm_call_trace')
  ON CONFLICT DO NOTHING;

COMMIT;
