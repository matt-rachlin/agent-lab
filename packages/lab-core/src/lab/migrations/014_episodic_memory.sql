-- 014_episodic_memory.sql
-- Episodic memory store (ADR-030, Phase 1 E of the 2026-06-18 agent-build plan).
--
-- pgvector-backed persistent trajectory memory: a place for bodies to
-- write "I tried X for goal Y, the verifier rejected it because Z" and
-- have a sibling body retrieve it by similarity next week. Required by
-- the voyager_skills body (Phase 2) and EXP-042 Reflexion.
--
-- Schema notes:
--   * `embedding vector(1024)` matches ADR-030 §Decision (BGE-large /
--     equivalent 1024-dim model). The lab.rag default embedder produces
--     a wider vector (qwen3-embedding:8b-q8_0 → 4096 dims); the
--     `lab.platform.memory_store` helper soft-degrades to embedding=NULL
--     when the embedder is unreachable or the dim doesn't match, falling
--     back to text-LIKE search at recall time. Pinning the embedding
--     model id in a meta row (and refusing cross-model queries) is the
--     follow-up per ADR-030 §"Risk: embedding drift".
--   * `retired_at` is soft-delete (ADR-030 §"Eviction" — soft cap, not
--     hard delete; we keep the row in case a cross-trace audit needs it).
--   * `dedup_hash` is SHA-256 of whitespace-collapsed, lowercased content.
--     Skips a re-insert from the same `(agent, role)` pair regardless of
--     embedding availability — see `lab.platform.memory_store.remember`.
--   * `metadata` carries free-form bookkeeping (trace_id, reflection
--     pointer per ADR-031, retrieval_count for the eviction utility
--     score). Kept as JSONB so callers can extend without a migration.
BEGIN;

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS episodic (
    episodic_id   SERIAL PRIMARY KEY,
    agent         TEXT NOT NULL,
    role          TEXT NOT NULL,
    content       TEXT NOT NULL,
    embedding     vector(1024),
    metadata      JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    retired_at    TIMESTAMPTZ,
    dedup_hash    TEXT
);

CREATE INDEX IF NOT EXISTS episodic_agent_idx
    ON episodic (agent)
    WHERE retired_at IS NULL;

CREATE INDEX IF NOT EXISTS episodic_dedup_idx
    ON episodic (dedup_hash);

CREATE INDEX IF NOT EXISTS episodic_agent_role_dedup_idx
    ON episodic (agent, role, dedup_hash)
    WHERE retired_at IS NULL;

-- HNSW per ADR-030 §Decision (the ADR sketches ivfflat; HNSW gives
-- better recall at this scale and is the lab's default going forward).
CREATE INDEX IF NOT EXISTS episodic_embedding_idx
    ON episodic
    USING hnsw (embedding vector_cosine_ops);

INSERT INTO schema_migrations (version) VALUES ('014_episodic_memory')
ON CONFLICT DO NOTHING;

COMMIT;
