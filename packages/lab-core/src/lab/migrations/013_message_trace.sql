-- 013_message_trace.sql
-- Typed message-bus trace store (ADR-033, Phase 1 B of the
-- 2026-06-18 agent-build plan).
--
-- Composition bodies under packages/lab-bodies and the platform-layer
-- composition.py pass ad-hoc dict payloads between stages. ADR-033
-- introduces typed Pydantic `Message[T]` envelopes with sender / recipient
-- / stage / payload / trace_id / parent_id / envelope_version. This table
-- is the optional replay-debug sink for those envelopes; bodies do NOT
-- have to use it. `persist_message` in lab.platform.messaging is the
-- opt-in writer; soft-degrades to a no-op when the DB is unreachable.
--
-- Schema notes:
--   * `trace_id` is the composition trace; all envelopes from one
--     composition run share it. Indexed for fast replay-by-trace.
--   * `parent_id` chains the lineage (e.g. ADR-031 Reflexion retries).
--     Nullable: head-of-trace messages have no parent.
--   * `payload` is the serialized Pydantic model (model_dump(mode="json")).
--   * Bodies adoption is a follow-up dispatch — this migration only
--     lands the table.
BEGIN;

CREATE TABLE IF NOT EXISTS message_trace (
    message_id  SERIAL PRIMARY KEY,
    trace_id    TEXT NOT NULL,
    parent_id   TEXT,
    sender      TEXT NOT NULL,
    recipient   TEXT NOT NULL,
    stage       TEXT NOT NULL,
    payload     JSONB NOT NULL,
    envelope_version TEXT NOT NULL DEFAULT 'v1',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS message_trace_trace_idx ON message_trace (trace_id);
CREATE INDEX IF NOT EXISTS message_trace_parent_idx ON message_trace (parent_id);

INSERT INTO schema_migrations (version) VALUES ('013_message_trace')
  ON CONFLICT DO NOTHING;

COMMIT;
