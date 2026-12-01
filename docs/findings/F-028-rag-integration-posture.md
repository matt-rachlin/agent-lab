---
doc_id: f-028-rag-integration-posture
title: 'F-028: RAG integration posture — hybrid + rerank + contextual + lab-self KB are in tree; agentic-RAG / domain KBs / multi-body adoption are not'
zone: lab
kind: finding
status: active
owner: m
created: '2026-06-17'
last_updated: '2026-06-18'
last_verified: '2026-06-18'
tags:
- lab
- finding
- rag
- posture
- exp-003
- f-006
- f-007
- adr-014
depends_on:
- kind: doc
  target: rag-survey-2026-06-17-index
- kind: doc
  target: plan-master-2026-06-17
- kind: doc
  target: f-006-rag-hybrid-wins-locals-need-kb
- kind: doc
  target: f-007-reranker-validation-refuted
- kind: code
  target: packages/lab-rag/src/lab/rag/
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/kb_query.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/synthesizer/synthesizer.py
- kind: code
  target: packages/lab-sweep/src/lab/sweep/runner/composition_cell.py
- kind: doc
  target: exp-029-cloud-model-bakeoff
- kind: doc
  target: exp-030-comp-composition-with-cloud-winners
- kind: doc
  target: f-026-exp-029-cloud-bakeoff-preliminary
- kind: doc
  target: f-027-exp-030-v1-pipeline-underperforms-verifier-overcorrection
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: f-030-mas-economics-posture
- kind: code
  target: packages/lab-bodies/src/lab/bodies
- kind: code
  target: packages/lab-rag/src/lab/rag
- kind: code
  target: scripts/build_lab_self_kb.py
importance: 2
---

# F-028: RAG integration posture — 2026-06-17 audit

trust_level: raw

Date: 2026-06-17
Source: in-tree audit of `packages/lab-rag/src/lab/rag/`,
`packages/lab-agent/src/lab/agent/tools/kb_query.py`,
`packages/lab-bodies/src/lab/bodies/`, the 14-doc
`docs/research/rag-survey-2026-06-17/` survey, the master plan
`docs/plans/master-2026-06-17.md` §1, and live `lab kb list` against
`~/db/kb/`. No new experiment dispatched — this is a snapshot finding,
not a measurement.

## TL;DR

The lab's RAG stack is **deeper than `lab kb list` suggests** and
**narrower than the deployable bar requires**. The retrieval primitives
that the 2026 survey calls table-stakes — hybrid dense+sparse, RRF
fusion, cross-encoder rerank with a host-side service, parent-child
chunking, contextual retrieval at index time, query-embedding +
rerank-result caches — are all in `lab.rag.*` and wired through the
`lab.agent.tools.kb_query` MCP tool. The KB inventory is two:
`bash` (500 sources, sealed) and `lab-self` (1993 chunks, sealed,
indexed in LanceDB). One of 36 deployable bodies
(`lab.bodies.synthesizer`, the researcher) actually calls `kb_query`
in its default tool list. The `composition_cell.STAGE_REGISTRY`
exposes researcher / verifier / blackboard / supervisor /
stats_consultant — **no `retriever` stage**.

**Deployable posture: not yet.** The hybrid retrieval finding F-006
(2026-05-12 era) and the reranker refutation F-007 both pre-date every
current cloud + local model. No model-vs-rubric measurement on the
research-grounded suite uses retrieval today; EXP-029 v1/v2 and
EXP-030 v1 (F-026, F-027) ran with `web_search` / `fetch_url` / `quote`
as the citation surface, **not** `kb_query`. Until at least one of the
deployable scoreboard EXPs runs with `kb_query` in the tool list and
beats its no-KB twin, the lab cannot claim "RAG-augmented deployable
agent" as a charter milestone.

## What's in tree (live as of 2026-06-17)

### Retrieval primitives — `packages/lab-rag/src/lab/rag/`

| module | shape | survey crosswalk |
|---|---|---|
| `chunker.py` | markdown-structural; `ChunkMode.FLAT` + `ChunkMode.PARENT_CHILD`; `chunk_document_contextual()` (Anthropic 2024-09 contextual retrieval, Tier-3 cache) | `chunking.md` core + late-chunking gap |
| `embedder.py` | Ollama dense (`qwen3-embedding:8b-q8_0`, 4096 dims) + BM25 sparse, VRAM-aware batching | `embeddings.md` |
| `index.py` | LanceDB writer + hybrid query (RRF default, alpha-blend ablation reachable) | `vector_db.md` + `retrieval_techniques.md` |
| `rerank.py` + `rerank_client.py` + `rerank_server.py` | Qwen3-Reranker-0.6B default, BGE-reranker-v2-m3 fallback; host-side FastAPI service so the sandbox image doesn't carry `torch` | `rerankers.md` |
| `cache.py` | Valkey two-tier — `emb:` (24h TTL) + `rrk:` (1h TTL), KB-version-namespaced | `cost_latency.md` |
| `eval_retrieval.py` | retrieval-only eval harness (recall@k / nDCG over labeled triples) | `evaluation.md` |
| `expand.py` + `hype.py` | query expansion + HyDE-style hypothetical-question generation | `query_transform.md` |
| `manifest.py` + `skip.py` + `_plan.py` + `_budget.py` | KB build orchestration (budget gates, source skip rules, parallel embed plan) | KB-build infra, no survey equivalent |
| `fetchers/` | `git.py`, `html_single.py`, `manpage.py` | source ingestion, no survey equivalent |

### Agent-facing tool — `packages/lab-agent/src/lab/agent/tools/kb_query.py`

- FastMCP stdio server. Sandbox-aware: harness bind-mounts host
  `~/db/kb/` read-only at `LAB_KB_ROOT=/kb`.
- Returns `{hits, kb_status}` or `{hits, error}` — missing infra is a
  result, never an exception. Model can reason about it.
- 1500-char text cap per hit; KB-name regex (`^[A-Za-z0-9][A-Za-z0-9._-]*$`)
  prevents path escape.

### Body adoption (the live composition surface)

| body family | imports `kb_query` | live? |
|---|---|---|
| `synthesizer` (the researcher) | yes — in its default tool factory | yes (EXP-030 v1 ran it on cloud) |
| `delegating_researcher` / `reflective_writer` / `supervisor` / `blackboard_researcher` / `chain_of_agents` / `chain_of_verification` / `mixture_of_agents` / `plan_then_execute` / `self_discover` / `research_fanout` / `research_pipeline` / 25 others | **no** | yes (live), retrieval-blind |

Of 36 deployable bodies in `packages/lab-bodies/src/lab/bodies/`,
**one** wires `kb_query`. Composition shapes that orchestrate multiple
researchers (`mixture_of_agents`, `chain_of_agents`,
`plan_then_execute`) inherit the gap multiplicatively.

### Sweep-runner stages — `composition_cell.STAGE_REGISTRY`

Active factories: `researcher`, `verifier`, `blackboard`, `supervisor`,
`stats_consultant`. Stubs: `analyst`, `maintainer`, `comms`, `ops`.
Deprecated → `researcher`: `synthesizer`, `scout`. **No `retriever`
stage.** Retrieval is currently a tool the researcher calls, not a
pipeline stage you can ablate. The master plan §1 names the
`retriever → researcher → verifier` shape as one of the four unblock
candidates; STAGE_REGISTRY has no entry for it yet.

## Knowledge base inventory — `~/db/kb/`

`lab kb list` (sandbox-disabled, against host `~/db/kb/`):

| KB | status | embed model | n_chunks | notes |
|---|---|---|---:|---|
| `bash` | sealed | `qwen3-embedding:8b-q8_0` | 500 sources | manpage + script corpus, ingested via `fetchers/manpage.py` |
| `lab-self` | sealed | `qwen3-embedding:8b-q8_0` | 1993 (chunks.jsonl); LanceDB at `index/chunks.lance/` | charter + ADRs + EXPs + findings + runbooks + logs + plans + protocols + SOPs + model cards; built 2026-06-17 14:01Z via `scripts/build_lab_self_kb.py` (the contextual variant is paused — see hard constraints) |

The `lab kb list` `sources: 0` for `lab-self` is a manifest-shape
artifact (no `sources:` field in the YAML), not an empty KB. The
LanceDB index is populated and the chunks.jsonl is 1993 lines.

**Domain KBs that the survey + master plan name and are NOT built**:
- `arxiv-recent` (master plan §1 row 3): cron-pull most-recent month
  of arXiv `cs.AI`/`cs.LG`/`cs.CL`/`stat.ML`, ranked top candidate.
- `code-rag` (survey critique §"Domain-specific RAG verticals"): no
  repo-level / AST-aware / repo-map KB.
- `legal` / `biomedical` / `sql-hybrid` — survey-named verticals, no
  in-house KB.
- `multimodal` (ColPali / VisRAG): not in tree; needs vision-language
  embedder integration first.

## Runbooks

`docs/runbooks/contextual-retrieval-implementation.md` is the only RAG
runbook in tree. It documents `chunk_document_contextual()`, the
Tier-3 contextual-summary cache, and the smoke build at
`~/db/kb/lab-self-contextual/`. No runbook yet for `kb_query` operation,
KB lifecycle (build → seal → version → invalidate), or RAG eval
methodology.

## Survey gaps the lab doesn't address yet

From `docs/research/rag-survey-2026-06-17/critique-gaps-and-overlaps.md`,
mapped to in-tree status:

| survey gap | in-tree status | gating |
|---|---|---|
| Multimodal RAG (ColPali, VisRAG, Cohere Embed v4) | absent | needs VLM embedder; gated on a multimodal use-case |
| Conversational / multi-turn RAG (query rewriting from dialog history) | absent | not a near-term lab use-case |
| Code RAG (repo-level, AST-aware) | absent | candidate vertical — F-006 v2 should include |
| Adversarial robustness (PoisonedRAG, indirect prompt injection) | partial — `kb_query` is read-only RO bind-mount; no corpus-poisoning defense | gated on first untrusted-corpus KB |
| Differentially private / federated retrieval | absent | not a lab use-case (single-tenant) |
| Training-time integration (REALM, RETRO, Atlas, kNN-LM) | absent | gated on FT campaign — see plan §2 |
| Context compression (LLMLingua, RECOMP, xRAG) | absent | low cost / high return — candidate Wave-2 |
| Reasoning-heavy patterns (IRCoT, FLARE, ITER-RETGEN, DRAGIN) | absent | aligned with `agentic_rag` body lineage |
| Agentic-RAG (Self-RAG, CRAG, adaptive) | absent as a body | candidate `chain_of_verification` extension |
| Speculative RAG / RankRAG / HippoRAG / MemGPT-as-retrieval | absent | survey reading queue |
| Production observability (OpenTelemetry GenAI conventions, drift detection) | partial — `lab.observability` has OTel; retrieval traces emit, but no drift alerter | aligned with §7 in master plan |
| Continuous eval / shadow evals | absent | gated on a deployed RAG body running real traffic |

## What this means

- **F-006 (hybrid wins) is still the operating assumption**, but its
  evidence base is May 2026, pre-dates `qwen3-embedding:8b-q8_0` and
  every current cloud arm. A re-run against the current 5-cloud +
  2-local matrix is master plan §1 row 6.
- **F-007 (reranker refuted +10pp)** is a load-bearing negative
  result — Qwen3-Reranker-0.6B is the default in `rerank.py` but the
  survey's `rerankers.md` shows the field moved (BGE-reranker-v2-m3 +
  Jina rerank v2 + Cohere rerank-3.5 at >+10pp on BEIR). The lab's
  decision to keep rerank on by default but never re-validate is
  defensible only if a F-007 v2 lands.
- **The retrieval surface that EXP-029/030 actually used was web
  fetching + quoting** (`web_search` + `fetch_url` + `quote` +
  `link_check` + `arxiv_search` + `github_search`), not `kb_query`
  against a built KB. Per F-026 v2 the citation axis was the dominant
  failure mode (0.04-0.42 cite_axis means at max_turns=8→60). A
  `kb_query`-backed researcher with a `lab-self` + `arxiv-recent` KB
  would convert "find a URL that matches a required domain" from
  "open the web, hope" into a deterministic lookup — directly
  addressing the F-026 cap-confound's downstream failure mode.
- **No `retriever` stage = no clean attribution.** F-027's
  `composition_attribution` table cleanly assigned 92.2% of pipeline
  failures to the verifier. The current shape can't attribute
  retrieval failures the same way because retrieval is internal to the
  researcher's tool loop. Adding the stage exposes a new ablation axis.
- **23 deployable multi-agent bodies + 1 retrieval-aware body** is
  not a coincidence — it's a design gap. The composition primitives
  (`pipeline / agent_as_tool / blackboard`) compose tools, not
  retrieval state. A `retriever` stage that materializes hits into
  the shared scratchpad before downstream stages run is the missing
  primitive.

## Deployment readiness — what gates "RAG-deployable"

For the scoreboard / charter language ("a deployable local agent") to
include "with RAG", at minimum the lab needs:

1. **A non-trivial domain KB built and sealed** — `lab-self` is built;
   `arxiv-recent` is named in master plan §1 row 3 and not built.
2. **`kb_query` in ≥3 production-relevant bodies** —
   `delegating_researcher`, `reflective_writer`, `research_pipeline` are
   the obvious targets. Currently 1/36.
3. **A `retriever` STAGE_REGISTRY entry** so composition cells can be
   ablated against retrieval. Master plan §1 row 4.
4. **F-006 v2 against current models** — replicate the hybrid > BM25 >
   dense ordering on `pbs-comp-research-v0.1` with the current 5-cloud
   + 2-local matrix. Master plan §1 row 6.
5. **F-007 v2** — re-validate the Qwen3-Reranker-0.6B vs no-rerank
   delta on the current matrix, given that the field has moved.
6. **A runbook for KB lifecycle** — build, seal, version, invalidate,
   serve-from-sealed. Currently `contextual-retrieval-implementation.md`
   is the only RAG runbook.

None of those gates have fired. Posture is: primitives ✅,
agent-tool wiring ✅, KB infrastructure ✅, deployable RAG agent ❌.

## Trust caveats per ADR-008

- `trust_level: raw`. This is a snapshot audit of the codebase + a
  read of two surveys + the master plan. No new measurement. The
  prior findings cited (F-006, F-007) are themselves verified, but
  their underlying experiments pre-date the current model matrix —
  re-verification at the current tier has not happened.
- The "deployable posture: not yet" verdict is opinion-grade
  synthesis. The factual portion (what's in tree, what isn't, which
  bodies wire `kb_query`, which KBs are built) is mechanically
  checkable from the cited paths and stands at `raw`.
- This finding cannot be cited as evidence of RAG capability or
  ineffectiveness. It documents posture and gates.

## Source artifacts

- Survey: `docs/research/rag-survey-2026-06-17/` (14 docs + critique).
- Master plan: `docs/plans/master-2026-06-17.md` §1 (Wave 1 RAG
  checklist + the four unblock candidates).
- Retrieval code: `packages/lab-rag/src/lab/rag/` —
  `chunker.py` / `embedder.py` / `index.py` / `rerank.py` /
  `rerank_client.py` / `rerank_server.py` / `cache.py` /
  `eval_retrieval.py` / `expand.py` / `hype.py` / `manifest.py` /
  `skip.py` / `fetchers/`.
- Agent tool: `packages/lab-agent/src/lab/agent/tools/kb_query.py`.
- Live KBs: `~/db/kb/bash/` (500 sources, sealed) +
  `~/db/kb/lab-self/` (1993 chunks, sealed, LanceDB indexed).
- Body adoption: `packages/lab-bodies/src/lab/bodies/synthesizer/synthesizer.py`
  (the only body that imports `kb_query`).
- Stage registry: `packages/lab-sweep/src/lab/sweep/runner/composition_cell.py`
  STAGE_REGISTRY (no `retriever` entry).
- Runbook: `docs/runbooks/contextual-retrieval-implementation.md`.
- Prior findings: F-006 (`F-006-rag-hybrid-wins-locals-need-kb.md`),
  F-007 (`F-007-reranker-validation-refuted.md`).

## Followups

- **Build `arxiv-recent` KB.** Master plan §1 row 3. Unblocks a
  research-grounded test with deterministic citation domains.
- **Add `kb_query` to `delegating_researcher`, `reflective_writer`,
  `research_pipeline` default tool lists.** Trivial body-by-body PR;
  master plan §1 row 1 generalized.
- **Add `retriever` STAGE_REGISTRY entry** with a factory that
  materializes hits into the shared scratchpad. Master plan §1 row 4.
- **F-006 v2 + F-007 v2** — re-run hybrid retrieval + reranker
  ablations against the current 5-cloud + 2-local model matrix on
  `pbs-comp-research-v0.1`. Master plan §1 row 6.
- **KB lifecycle runbook** — build → seal → version → invalidate →
  serve-from-sealed. Currently undocumented.
- **F-028 v2 after the above lands** — re-audit and grade the
  deployable posture against the six gates above.

## Amendment 2026-06-18 — items #2 and #6 closed

Two of the six "Deployment readiness" gates above landed today as part
of the Phase 0 work on the 2026-06-18 agent-build plan. Remaining four
gates stay open and are tracked in
`analysis/f-028-f-030-triage-2026-06-18.md`.

### Item #2 — `kb_query` in ≥3 production-relevant bodies — CLOSED

Closed by commit `e772218` ("feat(bodies): kb_query default-on for 3
researcher bodies (F-028 #2)"). Nuance worth recording:

- `delegating_researcher` already carried `kb_query` transitively
  through the synthesizer tool-list factory before the commit; the
  commit promoted the wiring to an explicit, documented default-on
  entry but it was not the body that changed in substance.
- `reflective_writer` was the body that actually went from no
  `kb_query` to default-on, picking up the deterministic-lookup path
  for the writer stage.
- `research_pipeline` got `kb_query` default-on for the researcher
  stage of the pipeline shape.
- `synthesizer.search_tools()` was refactored to extract a public
  `kb_query_tool()` factory at
  `packages/lab-bodies/src/lab/bodies/synthesizer/synthesizer.py:68`
  so other body modules import the same canonical Tool definition
  rather than duplicating the FastMCP shim.

Body adoption is now 4/36 (synthesizer, delegating_researcher,
reflective_writer, research_pipeline) — up from 1/36 at the time of
the original audit. The "1/36" framing earlier in this finding
remains as historical context for the 2026-06-17 snapshot.

### Item #6 — KB-lifecycle runbook — CLOSED

Closed by commit `42bfc6b` ("docs(runbooks): KB-lifecycle runbook
(F-028 #6)"). Lands at `docs/runbooks/kb-lifecycle.md` and documents
the build → seal → version → invalidate → serve-from-sealed flow
audit across `lab.rag.manifest` / `skip` / `_plan` / `_budget` plus
the sealed `~/db/kb/lab-self` and `~/db/kb/bash` KBs.

### Still open

The remaining four "Deployment readiness" gates from the original
finding stay open:

1. **Build `arxiv-recent` KB** (gate #1). Needs an arXiv fetcher in
   `lab.rag.fetchers/`; not present.
3. **`retriever` STAGE_REGISTRY entry** (gate #3). Requires an
   ADR-014 §5 amendment to define the stage contract; needs user
   sign-off per the triage.
4. **F-006 v2** (gate #4). Pre-reg + labeled retrieval triples for
   `pbs-comp-research-v0.1`.
5. **F-007 v2** (gate #5). Same triples as #4; distinct pre-reg.

Triage table with effort / risk / value and concurrency notes lives
at `analysis/f-028-f-030-triage-2026-06-18.md`. F-028 v2 re-audit
remains gated on at least items #1 and #3 landing.
