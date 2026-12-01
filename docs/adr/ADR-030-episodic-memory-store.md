---
doc_id: adr-030-episodic-memory-store
title: 'ADR-030: Episodic memory store — pgvector-backed trajectory memory'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-06-18'
last_updated: '2026-07-08'
last_verified: '2026-06-18'
tags:
- lab
- adr
- memory
- pgvector
- long-horizon
- bdi
- voyager
- reflexion
depends_on:
- kind: doc
  target: adr-001-storage-stack
- kind: doc
  target: adr-013-action-authorization
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: long-horizon-agents-2026-06-17
- kind: doc
  target: symbolic-bdi-llm-architectures-survey-2026-06-17-index
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: adr-031-reflexion-harness
- kind: doc
  target: exp-042-episodic-reflexion-swe
---

# ADR-030: Episodic memory store

Status: accepted (2026-07-08; **scoped to EXPERIMENTAL foundation** 2026-07-16, CF-09) — de facto: `memory_store.py` + migration `014_episodic_memory.sql` + `bodies/episodic` landed as the **foundation**. This is NOT validated production memory: formal validation (EXP-042) is parked, and several "required from day one" items below are **not implemented** (see the corrected §"Eviction + dedup policy"). The code carries `EXPERIMENTAL = True` markers. A deployable claim MUST NOT rest on episodic recall until EXP-042 (the 5-task integration validation, then the full grid) unparks and passes.
Date: 2026-06-18
Deciders: Matt Rachlin

## Context

Long-horizon agents
([`long-horizon-agents-2026-06-17`](../research/long-horizon-agents-2026-06-17.md)),
BDI scaffolds
([`symbolic-bdi-llm-architectures-survey-2026-06-17`](../research/symbolic-bdi-llm-architectures-survey-2026-06-17/index.md)),
Voyager-style skill libraries, and Reflexion (see
[[ADR-031]]) all share one missing primitive: **persistent trajectory
memory** that outlives a single run and is queryable by similarity.

Currently the lab has only short-term scratch memory in Valkey, scoped
to the single agent_runtime call. There is no place for a body to
write "I tried X for goal Y, the verifier rejected it because Z" and
have a sibling body retrieve it next week.

The slot was [reserved in `docs/adr/index.md`](index.md) at the
2026-06-17 audit, with the framing pointing at the long-horizon
research doc.

## Decision

We introduce **pgvector-backed episodic memory** in the lab Postgres
instance (ADR-001 storage stack).

Schema (migration NNN):

```sql
CREATE TABLE lab.episodic (
    id            BIGSERIAL PRIMARY KEY,
    agent         TEXT NOT NULL,            -- LAR actor
    role          TEXT NOT NULL,            -- 'observation' | 'action' | 'reflection' | 'skill'
    content       TEXT NOT NULL,            -- the summarized text
    embedding     vector(1024),             -- BGE-large or equivalent
    reflection    TEXT,                     -- optional self-critique (ADR-031)
    trace_id      UUID,                     -- joins to MLflow run / composition trace
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX episodic_agent_created ON lab.episodic (agent, created_at DESC);
CREATE INDEX episodic_embedding_ivfflat
    ON lab.episodic USING ivfflat (embedding vector_cosine_ops);
```

Two surfaces:

1. **Platform helper** —
   `packages/lab-platform/src/lab/platform/memory_store.py` exposes
   `write(agent, role, content, *, reflection=None, trace_id=None)`,
   `query(agent, query_text, *, k=8)`, and `evict(agent, policy)`.
   Embeddings are computed via the lab's existing embedding endpoint
   (LiteLLM `embed/*`).
2. **Body wrapper** —
   `packages/lab-bodies/src/lab/bodies/episodic/` is a Body that
   retrieves the top-k relevant episodes for the current prompt and
   prepends them as a context section. Any body composes with
   `episodic` via STAGE_REGISTRY (ADR-014).

Eviction + dedup policy (originally specified as "required from day one";
**corrected 2026-07-16, CF-09** — the shipped foundation implements none of
the three; they are the unmet production requirements EXP-042 must close
before this store may be called production memory):

- **Dedup** — *specified*: on write, skip if cosine similarity > 0.95 against
  any episode from the same agent in the last 7 days. **Implemented**: exact
  SHA-256 hash dedup only (`memory_store.remember`); the similarity path is
  unimplemented (`dedup_threshold` is inert). **UNMET.**
- **Eviction** — *specified*: soft cap 10 000 rows per agent; on
  write-after-cap, delete the lowest-utility decile, where utility = `0.7 *
  recency_score + 0.3 * retrieval_count`, with `retrieval_count` maintained by
  `query()`. **Implemented**: `evict_older_than` does *age-based* soft-delete
  only; no row cap, no utility score, and `recall()` does not maintain
  `retrieval_count`. **UNMET.**
- **PII / private-actor isolation** — *specified*: `agent` checked against
  `lab.platform.authz.PRIVATE_ACTORS` (ADR-026); private actors store to a
  separately-permissioned schema and cross-agent retrieval refuses them.
  **Implemented**: none — all agents share one `episodic` table with no
  isolation. **UNMET.**
- **Embedding pin** (added 2026-07-16) — the default RAG embedder emits a
  4096-dim vector that does not fit the 1024-dim `embedding` column, so the
  production default path stores `embedding=NULL` and recall degrades to
  substring `LIKE`. Semantic recall requires an injected dim-matching
  `embed_fn`. Pinning the embedding-model id in a meta row (and refusing
  cross-model queries) is a follow-up. **UNMET.**

## Consequences

- **Easier**: EXP-042 (episodic + Reflexion) gets a concrete substrate;
  Voyager-style `voyager_skills` body becomes implementable; BDI
  scaffolds gain durable beliefs.
- **Easier**: [[ADR-031]] Reflexion harness plugs directly into the
  `write(..., reflection=...)` surface.
- **Harder**: gates retention scope under a future compliance ADR
  (PII for private actors; cross-agent leakage surface). The
  PRIVATE_ACTORS check is the minimum; a fuller ADR is owed once the
  first private-actor body lands.
- **Harder**: pgvector index maintenance — `ivfflat` requires periodic
  `REINDEX` as the table grows; a vacuum cadence belongs in the
  storage runbook.
- **Risk**: embedding drift. If the embedding model is swapped, old
  vectors are not comparable. Mitigation: pin the embedding model id
  in a `meta` row; refuse cross-model queries until a backfill.

## Considered alternatives

- **Valkey only** — current state. Fast, but no vector search and no
  durability across restarts of the agent host.
- **Sqlite + sqlite-vss** — viable for a single-host lab but doesn't
  compose with the existing Postgres-centric stack (ADR-001) and
  doesn't share auth with `lab.platform.spend` / `lab.guard_calls`.
- **Dedicated vector DB (Qdrant, Weaviate)** — extra service to run;
  pgvector at this scale is fine and the operational surface is
  smaller.
- **In-context only** — fails by definition for >30-turn trajectories
  and any cross-run carry-over (which is the whole point of episodic
  memory).

## TBD before acceptance

- Embedding model pin (likely `bge-large-en-v1.5` Q5 or the
  `embed/*` LiteLLM default — pin in migration).
- Exact cosine threshold for dedup (0.95 is a guess; tune on the first
  10k rows).
- Compliance ADR scope for the PII / private-actor schema.
