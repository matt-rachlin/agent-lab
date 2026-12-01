-- 032_bundle_memory.sql
-- Durable per-Bundle (per-agent) long-term memory (Wave-4 "Memory subsystem").
--
-- Distinct from the two memories that already exist:
--   * lab.platform.agent_memory  — EPHEMERAL working/session memory (Valkey TTL +
--                                  filesystem), keyed by (body, session_id).
--   * lab.platform.memory_store  — episodic TRAJECTORY memory (ADR-030), keyed by
--                                  a LAR actor name, roles observation/reflection/…
-- This table is the third kind: a deployed agent's *durable long-term memory* —
-- facts, user preferences, and standing context that must outlive every session
-- AND every individual run, scoped to the Agent-System Bundle identity that owns
-- it (ADR-079). `lab.platform.bundle_memory.BundleMemory` is the typed API over it.
--
-- Scoping = isolation. Every row carries a `scope` (the Bundle identity string;
-- `bundle:<name>` for durable cross-version agent memory, or the `sha256:…` digest
-- for strict per-immutable-Bundle isolation). Every read/write in the API filters
-- `WHERE scope = %s`, so one agent can never see another's memories. There is NO
-- API path that omits the scope predicate.
--
-- Schema notes:
--   * `embedding vector` is DELIBERATELY undimensioned. The lab's default embedder
--     emits 4096-dim vectors (qwen3-embedding:8b-q8_0) and its fallback 2560-dim
--     (qwen3-embedding:4b); pgvector's hnsw/ivfflat indexes cap at 2000 dims, so a
--     fixed `vector(1024)` column (as in 014_episodic_memory) forces the production
--     path to store NULL and degrade to substring search — the documented CF-09 trap.
--     An undimensioned column stores the REAL vector at its native width; recall is a
--     scope-filtered exact cosine seq-scan (each agent holds tens–hundreds of rows,
--     so no index is needed and recall is exact, not approximate).
--   * `embed_model` PINS the embedding model per row. Cosine is only meaningful within
--     one model's space, so recall compares the query only against rows sharing its
--     `embed_model` — the embedding-drift guard that ADR-030 deferred. NULL embedding
--     ⇒ the row participates in lexical/recency recall only.
--   * `key` is an optional stable identifier for UPSERT semantics (a preference like
--     "tone" is one evolving row, not an append log). The partial UNIQUE index below
--     enforces one live row per (scope, kind, key) when key is present; keyless rows
--     (most facts) are unconstrained and de-duplicated by `dedup_hash` instead.
--   * `retired_at` is soft-delete (auditability; mirrors episodic/bundle tables).
--   * `metadata` is a free-form JSONB bag (source run_id, confidence, ttl hints).
--
-- Additive + idempotent (CREATE ... IF NOT EXISTS). `lab.platform.bundle_memory.
-- ensure_schema` execs this same file so a process can self-provision without
-- `just db-migrate`.
--
-- Depends on migration 001 (which creates `schema_migrations`): the trailing
-- INSERT records this version there. 001 is always applied first by the ordered
-- migration runner, so this holds in every path (runner, ensure_schema, psql -f).

BEGIN;

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS bundle_memory (
    memory_id   BIGSERIAL PRIMARY KEY,
    scope       TEXT NOT NULL,
    kind        TEXT NOT NULL DEFAULT 'fact'
                CHECK (kind IN ('fact', 'preference', 'context')),
    key         TEXT,
    content     TEXT NOT NULL,
    embedding   vector,
    embed_model TEXT,
    metadata    JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    retired_at  TIMESTAMPTZ,
    dedup_hash  TEXT NOT NULL
);

-- Scope-scoped recency read path (the isolation predicate is the leading column).
CREATE INDEX IF NOT EXISTS bundle_memory_scope_idx
    ON bundle_memory (scope, updated_at DESC)
    WHERE retired_at IS NULL;

-- Scope + kind (facts vs preferences vs context) recency read path.
CREATE INDEX IF NOT EXISTS bundle_memory_scope_kind_idx
    ON bundle_memory (scope, kind, updated_at DESC)
    WHERE retired_at IS NULL;

-- Supersede the original non-unique dedup index (an earlier cut of this
-- migration) with the UNIQUE one below. IF EXISTS → safe on a fresh DB.
DROP INDEX IF EXISTS bundle_memory_dedup_idx;

-- Exact-content dedup for keyless memories — UNIQUE so `remember()` can dedup
-- with an atomic INSERT ... ON CONFLICT DO NOTHING (no check-then-act race: two
-- concurrent identical-content writers still collapse to ONE row). Partial on
-- `key IS NULL` so it constrains ONLY keyless rows; keyed rows dedup by key via
-- the index below. The two partial-unique predicates are disjoint (key IS NULL
-- vs key IS NOT NULL), so an insert can conflict on at most one of them.
CREATE UNIQUE INDEX IF NOT EXISTS bundle_memory_keyless_dedup_uq
    ON bundle_memory (scope, kind, dedup_hash)
    WHERE retired_at IS NULL AND key IS NULL;

-- One live row per (scope, kind, key) when a stable key is supplied (UPSERT target).
CREATE UNIQUE INDEX IF NOT EXISTS bundle_memory_key_uq
    ON bundle_memory (scope, kind, key)
    WHERE retired_at IS NULL AND key IS NOT NULL;

-- ── grants ───────────────────────────────────────────────────────────────────
-- A containerized deployed body reads + writes its OWN scope's memories via the
-- `lab_agent_runtime` least-privilege role (migration 019). Reading/writing durable
-- memory is not a crown jewel — but scope isolation is enforced in the API layer,
-- not by row-level security here, so this grant trusts the body to pass its own
-- scope (the same trust model as bundle_records in 030). SELECT/INSERT/UPDATE only;
-- NO DELETE (memories are soft-deleted via retired_at). Guarded so a DB without the
-- role (added in 019) still migrates cleanly.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lab_agent_runtime') THEN
    GRANT SELECT, INSERT, UPDATE ON bundle_memory TO lab_agent_runtime;
    GRANT USAGE, SELECT ON SEQUENCE bundle_memory_memory_id_seq TO lab_agent_runtime;
  END IF;
END $$;

INSERT INTO schema_migrations (version) VALUES ('032_bundle_memory')
  ON CONFLICT DO NOTHING;

COMMIT;
