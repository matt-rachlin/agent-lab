---
doc_id: runbook-context-fabric
title: 'Runbook: Context Fabric — the shared knowledge/memory/retrieval boundary'
zone: lab
kind: runbook
status: active
owner: m
created: '2026-07-16'
last_updated: '2026-07-16'
tags:
- lab
- context-fabric
- rag
- memory
---

# Runbook: Context Fabric (shared services)

The **shared** Context Fabric is the platform's knowledge/memory/retrieval
boundary: shared KBs selectable by `kb_name`, working/session/persistent agent
memory, an experimental cross-session episodic store, and one canonical typed
context object. This runbook is the single inherited contract so the next
reviewer does not re-derive it.

**Scope fence (Decision K).** Only the fleet-scoped `kb_name` / shared-KB-root
services ship here. A body-owned sealed KB, a Bundle knowledge declaration, an
artifact-local retrieval namespace, and per-body KB refresh UI are the **next
campaign** (`→bundle-campaign`) and must not be built in this layer.

## Components & where they live

| Concern | Module | Contract |
|---|---|---|
| KB build | `lab.rag.ingest.build_kb` | provenance rows + versioned `Manifest` |
| Retrieval | `lab.rag.index.hybrid_query` | RRF/alpha fusion, rerank/multi-query **off by default** |
| Agent retrieval tool | `lab.agent.tools.kb_query` | validates shared-KB namespace, returns states not raises |
| Typed context | `lab.platform.context_pack.ContextPack` | versioned, tamper-evident, budget-aware evidence pack |
| Working/session/persistent memory | `lab.platform.agent_memory.AgentMemory` | 3-tier scratchpad + enforced recitation cadence |
| Cross-session episodic (EXPERIMENTAL) | `lab.platform.memory_store` + `lab.bodies.episodic.EpisodicBody` | pgvector store; lexical-by-default fallback |

## The canonical `ContextPack` (CF-05)

`lab.platform.context_pack.ContextPack` is the one schema that carries KB hits,
working/episodic memory, and tool evidence across council and pipeline calls.
Invariants (enforced by pydantic validators, tested in
`tests/unit/platform/test_context_pack.py`):

- Discriminated `EvidenceItem.kind` ∈ `kb_hit | working_memory |
  episodic_memory | tool_evidence`; stable item/pack IDs.
- Mandatory `Provenance` (producer/tool/model/run + retrieval/observation ts);
  a `sha256` content digest — **content mutation under a stored digest is
  rejected on load** (tamper-evident).
- Explicit `TokenBudget` (`limit/reserved/used/remaining` + tokenizer /
  model-context identity); over-drawn/negative budgets rejected;
  `ContextPack.assemble()` records an explicit `TruncationRecord` for every
  dropped item (never silent).
- Unknown `schema_version` rejected. Deterministic `ordered_items()` / `render()`.

`schema_version = "context-pack/v1"`. Adapters translate lower-layer objects in
(`EvidenceItem.from_kb_hit`, `AgentMemory.to_context_pack`); the schema module
imports nothing from `lab.rag` (ADR-017 DAG). **Council (CF-06) and Heddle
(CF-07) carriers are deliberate follow-ups** pending the Compositions
evidence-envelope (COMP-01); the type + adapters exist, the cross-layer wiring
does not yet.

## Agent memory (CF-08)

`AgentMemory` is a 3-tier per-body/per-session primitive (working in-memory /
Valkey-backed session TTL / filesystem persistent). The ADR-043 recitation
cadence is **mechanically enforced**: route each model turn through
`assemble_turn_context()` and a recitation cannot be skipped for more than
`N_RECITE = 5` turns. `to_context_pack()` converts working memory into a typed
`ContextPack` preserving provenance. Certified against a **real Valkey server**
(`packages/lab-platform/tests/test_agent_memory_live.py`): TTL-backed session
recovery, filesystem persistence recovery, budget refusal, provenance-preserving
pack conversion. **Follow-up:** no shipped body yet routes its turns through the
enforcing API (adoption is the remaining wiring).

## Episodic memory — EXPERIMENTAL (CF-09)

`lab.platform.memory_store` + `EpisodicBody` are an **experimental foundation**,
NOT validated production memory (`EXPERIMENTAL = True` markers; ADR-030 scoped
accordingly). Unmet ADR-030 "day-one" requirements: semantic dedup (exact-hash
only), utility-score eviction (age-based only), private-actor isolation (none),
embedding pin (the 4096-dim RAG embedder does not fit the 1024-dim column, so
the **default recall path is lexical `LIKE`**, not vector). The recall→run→record
plumbing is validated on a fixture against the real Postgres `episodic` table by
`scripts/exp042_episodic_validation.py`; the **full model-backed EXP-042 5-task
integration run is a named PENDING item** (compute-blocked). Do not ship a
deployable claim on episodic recall.

## Retrieval evidence discipline (CF-01)

The LanceDB 10-row BM25 bug (`to_arrow()` capped at 10 rows) is fixed
(`0ff9790`, 2026-07-14) and regression-tested. **All pre-fix retrieval findings
and EXPs are quarantined** `DO-NOT-CITE (pre-0ff9790 retrieval path)`:

- Ledger: `analysis/retrieval-evidence-audit-2026-07-16.md`
- Census + marker verifier: `python analysis/retrieval_evidence_census.py --verify`

A post-fix re-run may *replace* a quarantined result but must not silently
reinterpret it. Re-runs are gated on GPU + the first current certification (CF-02).

## Failure behavior

- Valkey unreachable → `AgentMemory` session tier warns + degrades to an
  in-process dict (never raises).
- Embedder unreachable / wrong-dim → `memory_store` stores `embedding=NULL` and
  recall falls back to substring `LIKE`.
- `hybrid_query` rerank/multi-query default off; a failed rewrite must fall back
  to raw retrieval (fail-closed) with provenance.

## Certified vs pending (2026-07-16)

See `analysis/layers-to-shipped-2026-07-16/cert-context-fabric.md`. Current
maturity is **PARTIAL** — CF-01/05/08/09(scoping+fixture) are done; **CF-02
(retrieval certification), CF-03 (query-rewrite value gate), and CF-04 (one
production rewrite route) are compute-blocked** and block full SHIPPED. The
maturity map is intentionally **not** flipped to SHIPPED.
