---
doc_id: adr-047-query-rewriting
title: 'ADR-047: query-side rewriting — HyDE + multi-query expansion as a pluggable
  pre-retrieval stage'
zone: lab
kind: adr
status: proposed
owner: m
created: '2026-06-20'
last_updated: '2026-06-20'
last_verified: '2026-06-20'
tags:
- lab
- adr
- rag
- retrieval
- query-rewriting
- hyde
- multi-query
- rrf
- nygard
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-007-rag-registry
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-040-contextual-retrieval
- kind: doc
  target: f-035-exp-044-contextual-retrieval-ceiling
- kind: doc
  target: exp-051-contextual-retrieval-quality
- kind: code
  target: packages/lab-rag/src/lab/rag/query_rewrite.py
- kind: code
  target: packages/lab-rag/src/lab/rag/index.py
- kind: code
  target: packages/lab-rag/src/lab/rag/expand.py
- kind: doc
  target: adr-034-prompt-registry-version-pin
- kind: doc
  target: exp-057-query-rewriting-quality
---

# ADR-047: query-side rewriting — HyDE + multi-query expansion

Date: 2026-06-20
Status: proposed (decision pending EXP-057 readout, itself gated on
EXP-051 landing first)

## Context

ADR-040 (contextual retrieval + second-stage reranker) attacks the
**document side** of the retrieval match: each chunk gets a 50-100
token doc-level summary prepended before embedding so that surface
form on the corpus side is enriched. F-035's paired orig/perturbed
probe (n=400 stratified) showed the lab's naive `hybrid_query`
retriever is surface-form fragile on the lab-self KB; the contextual
prepend mitigates that fragility from the corpus side.

The **query side** has the symmetric problem and a symmetric
mitigation. Two well-published techniques apply:

1. **HyDE — Hypothetical Document Embeddings**
   ([Gao et al., 2022](https://arxiv.org/abs/2212.10496)). The LLM is
   asked to *imagine the answer* to the query, the hypothetical
   answer is embedded, and the hypothetical-answer vector is what
   gets searched against the corpus. The intuition: a query like
   "how do you prove `Nat.add_comm` in Lean 4?" matches the chunk
   text "we prove `Nat.add_comm` by induction on the second
   argument…" much more readily on dense semantics than the raw
   query does. Published lifts: +5-15pp recall@10 on technical
   corpora at zero corpus-side change.
2. **Multi-Query Expansion (MQE)** — generate N reformulations of
   the query, retrieve top-k for each, dedup the candidate set by
   `chunk_id`, fuse rank lists via Reciprocal Rank Fusion (RRF,
   Cormack et al. 2009). Reduces sensitivity to a single query's
   word choice; widely deployed in production stacks
   ([LangChain `MultiQueryRetriever`](https://python.langchain.com/docs/modules/data_connection/retrievers/MultiQueryRetriever),
   LlamaIndex `QueryRewriterTransform`).

The lab already has the two pieces in scattered form:

- `packages/lab-rag/src/lab/rag/expand.py` (Phase 12, 2026-05-26) is
  the multi-query phrasing generator. It returns N+1 phrasings and
  the retriever in `index.py::multi_query_retrieve` already
  RRF-fuses across them.
- `packages/lab-rag/src/lab/rag/hype.py` (Phase 11, 2026-05-26)
  generates **hypothetical questions** at *index* time, embedding
  them alongside the chunk body. That's HyPE (questions side), not
  HyDE (answers side).

What's missing is the **query-time HyDE path** and a **shared
QueryRewriter abstraction** that wraps both modes behind one
interface so the agent + retrieval call sites pick a strategy with
one env flag instead of branching on per-module code paths.

EXP-051 (T1 of this session) tests ADR-040 — the **doc-side** lift.
EXP-057 (this ADR's gate) tests the **query-side** lift in isolation
plus the **stacked** lift of query-side + doc-side. The contamination
posture in F-035 forces us to characterize both sides separately:
if the prepend is doing all the work, paying for the query-rewrite
latency is wasted; if the query rewrite is doing all the work, we
can skip the (one-time but heavyweight) prepend re-embed on smaller
KBs that don't justify it.

## Decision

Introduce `lab.rag.query_rewrite.QueryRewriter`, a pluggable
pre-retrieval stage with two production modes, layered into the
retrieval pipeline as an *optional* outer stage in front of
`hybrid_query` / `rerank_query` (the ADR-040 layer).

### 1. Interface

A single abstract base + two concrete implementations:

```python
class QueryRewriter(ABC):
    mode: Literal["raw", "hyde", "multi_query"]
    @abstractmethod
    def rewrite(self, query: str) -> list[str]:
        """Return one or more query strings to embed + search.

        Element 0 SHOULD be a sensible "original-ish" fallback so the
        retriever can still degrade to single-query behaviour if the
        rewrite call fails. Implementations MUST never raise — on
        LLM failure they return [query] (the raw query)."""
```

The retrieval call site is the one that decides how to fuse multiple
rewritten queries' candidate lists. `query_rewrite.dedupe_and_fuse`
handles that with RRF.

### 2. Two production modes

- **`hyde`** (`HyDERewriter`) — `rewrite(query)` calls the rewriter
  LLM once with a HyDE system prompt ("you are a domain expert;
  answer this query in 2-4 sentences as if you were writing the
  documentation that contains the answer") and returns a one-element
  list `[hypothetical_answer]`. The embedder then embeds that
  hypothetical answer; the candidate list comes back. The raw query
  is **dropped** at retrieval time on the dense head (per the HyDE
  paper's recipe). The BM25 head still uses the raw query so we
  don't lose lexical exact-match — this is a lab choice (HyDE paper
  is dense-only); on a hybrid stack, dropping BM25 sensitivity
  hurts code/identifier queries.
- **`multi_query`** (`MultiQueryRewriter`) — `rewrite(query)`
  calls the rewriter LLM once with the existing
  `lab.rag.expand:multi_query` prompt (proven in Phase 12) and
  returns N+1 strings (original + N reformulations). The retriever
  runs `hybrid_query` once per string, dedup-fuses via RRF with the
  lab's existing `RRF_K = 60` constant. Default `N = 4`
  reformulations (rewriter returns 5 strings total).

A **`raw`** mode (`RawRewriter`) is provided as the no-op /
control / "rewriter disabled" implementation that always returns
`[query]`. Useful for arm (a) of EXP-057 and for unit-test
fixtures.

A **`both` mode is NOT introduced as a third subclass** — the
combination is a retrieval-pipeline composition concern, not a
rewriter concern. EXP-057's "+both" arm runs `multi_query` to get
N+1 reformulations, then runs HyDE on each reformulation (1 LLM
call per reformulation, parallelized via the rewriter LLM's batch
endpoint), producing up to `(N+1) × 1` hypothetical answers
embedded against the corpus. The candidate lists from all branches
fuse via the same RRF function.

### 3. Rewriter LLM pinning (per ADR-035)

- **Primary**: L2 cloud — `kimi-k2.6-cloud` (Ollama Cloud). The
  rewrite latency budget is 1-2 query-paths per agent decision;
  pushing it onto L2 keeps per-query end-to-end under 1.5 s
  (kimi-k2.6-cloud at 2-3 s p50 to first token + 200-500 ms for
  a 50-token completion). The lab's per-agent-step budget is 2-3 s
  for retrieval; we fit.
- **L1 fallback**: `qwen3:8b` (local Ollama) — used when
  `OLLAMA_CLOUD_AVAILABLE=0`, when the lab is offline, or when a
  per-experiment override pins the L1. Same prompt; same parsing;
  same return shape. Quality drop expected on the **HyDE** path
  (the hypothetical-answer task rewards a larger model). EXP-057's
  H4 measures the L1-vs-L2 rewriter gap explicitly.
- **L3 not allowed by default.** Calling a frontier model in front
  of every retrieval would blow the per-step latency budget by
  10×. An explicit `LAB_RAG_QUERY_REWRITE_TIER=L3` override exists
  for human-in-the-loop evals only.

The rewriter model SHA + prompt SHA + temperature are recorded in
the retrieval trace per ADR-034 (prompt registry version pin).

### 4. Pairs with ADR-040 — both can stack

`QueryRewriter` operates *before* `hybrid_query`; ADR-040's
contextual prepend operates *at index build time on the corpus side*;
ADR-040's reranker operates *after* `hybrid_query`. All three
compose cleanly in the order:

```
query
  │
  ▼ (this ADR)
QueryRewriter.rewrite(query)     →  [q0, q1, … qN]
  │
  ▼ (per rewritten query)
hybrid_query(qi, top_k=100)       ←  contextual-prepended index (ADR-040)
  │
  ▼ (lab.rag.query_rewrite)
dedupe_and_fuse([…])              →  fused top-100 (RRF k=60)
  │
  ▼ (ADR-040, optional)
rerank(query, fused_top_100)      →  top-10 returned
```

EXP-057's H2 measures whether ADR-040 (contextual+rerank) and
ADR-047 (query rewrite) stack **additively** (within 1pp of the
sum of individual lifts) on the same lab-self-queries-v0.1 suite
EXP-051 used. If they stack sub-additively (the two interventions
fix the same failure cases), the deployable recipe picks the
cheaper-per-query option (query-rewrite only — no index rebuild).

### 5. Scope of this ADR

- **Applies to**: all KBs queried via `lab.rag.index.hybrid_query`
  or `lab.rag.index.rerank_query` — Mathlib4, lab-self,
  mathlib4-contextual, and any future KB built on the same backend.
- **Does NOT apply to**: any retrieval path that bypasses
  `lab.rag.*` (e.g., grep-based fallbacks in agent tools). Those
  paths are unaffected.
- The rewriter is **off by default** at this ADR — adding it as
  the default ships once EXP-057's H1 confirms.

## Consequences

### Mandatory

- `packages/lab-rag/src/lab/rag/query_rewrite.py` lands the
  `QueryRewriter` ABC + the three implementations + the
  `dedupe_and_fuse` RRF helper.
- `packages/lab-rag/src/lab/rag/index.py` gains a
  `rewritten_query(query, rewriter, …)` wrapper that orchestrates
  the per-rewrite retrieval + fuse. The existing `multi_query_retrieve`
  function (Phase 12) is refactored to call into
  `query_rewrite.MultiQueryRewriter` + the shared fuse helper —
  removes the duplicated RRF logic.
- A new env flag `LAB_RAG_QUERY_REWRITE_MODE` accepts
  `raw|hyde|multi_query|both` and defaults to `raw` until EXP-057
  flips it. `LAB_RAG_QUERY_REWRITE_TIER` accepts `L1|L2` and
  defaults to `L2`.
- The rewriter model SHA + prompt SHA + temperature are written
  into the retrieval trace's `query_rewrite_meta` block (per
  ADR-034). EXP-057's analysis script reads these to detect drift.

### Cost

- **Latency per query**: one extra LLM round-trip to the rewriter.
  L2 (kimi-k2.6-cloud) ~1.0-1.5 s p50; L1 (qwen3:8b) ~300-500 ms
  p50 for the rewriter call itself. The retrieval calls fan out
  per rewritten query — N+1 hybrid_query calls for multi_query, 1
  for HyDE. The hybrid_query is fast (~80 ms per call on the
  current Mathlib4 KB), so the multi_query branch adds (N+1) × 80
  ms ≈ 400 ms for N=4. End-to-end: ~1.5-2.5 s per query for the L2
  path, ~700-900 ms for the L1 path.
- **Cloud cost**: kimi-k2.6-cloud at ~$0.05/M input + $0.15/M output
  tokens. Rewriter prompts are ~100-200 input tokens, ~50-150
  output tokens; ~$0.00003 per query at the high end. EXP-057 at
  ~25k cells × 4 arms = ~$3 cloud cost. Negligible relative to the
  ADR-026 cost gate.
- **VRAM**: no change. The rewriter is L2 (cloud) or L1 (already
  loaded via Ollama). No new model co-loaded on the 3080 Ti.
- **Cache**: the rewriter call is **deterministic** (temperature=0
  for HyDE; temperature=0.2 for multi_query with seed pinned). A
  per-process LRU cache keyed on `(query, mode, model_sha,
  prompt_sha)` is the second-cheapest mitigation; persistent disk
  cache under `~/db/m/rag-rewrite-cache.sqlite` is the cheapest
  for repeated agent loops over the same KB and is what we ship.

### Expected gain (published + lab signals)

- **HyDE paper** (Gao et al., 2022): +5-15pp recall@10 vs raw
  query on technical / scientific corpora at fixed embedder.
  Strongest on long-tail factual queries; null-to-mild on
  identifier-heavy queries.
- **Multi-query lab evidence (Phase 12)**: the `multi_query_retrieve`
  path showed +2-4pp recall@10 on early lab-self smoke runs but
  was never pre-registered. EXP-057 is the first time we get a
  CI-bounded number.
- **Stacked (HyDE + multi_query)**: 0 to slightly-additive — the
  two interventions fix overlapping failure cases. EXP-057's H3
  measures.
- Lab gate: the best query-rewrite arm must lift recall@10 by
  **≥5pp absolute** vs `raw_query` on `lab-self-queries-v0.1`. The
  ADR-040 H1 gate is identical; this is intentional.

### Risks (named, mitigated in EXP-057)

- **Rewriter hallucinates an answer that diverges from the gold
  chunk's topic** (HyDE failure mode). Lifts retrieval scores
  artificially on the wrong chunks; hurts downstream answer
  quality. Mitigated by EXP-057's H5 precision@10 gate (must not
  regress more than 0.05 absolute).
- **Rewriter mode-collapse on multi_query** — the N reformulations
  are all near-paraphrases of the original, so RRF-fusing them
  reduces to the same rank list. Mitigated by EXP-057's per-query
  diversity probe: cosine-similarity between any two reformulations
  must average ≤ 0.95 (the lab measured 0.91 on Phase 12 smoke
  runs at N=3; N=4 + a slightly higher temperature should hold).
- **Latency budget creep** — once `query_rewrite` is on by default,
  the agent's per-step retrieval latency goes from ~300 ms to
  ~1.5-2.5 s. Mitigated by (a) the per-process cache, (b) the
  per-agent retrieval call count limit (already capped at 3 per
  step in `lab.agent.tools`), (c) the L1-fallback env flag for
  latency-bounded experiments.
- **Reverse contamination via the rewriter LLM training mix** —
  kimi-k2.6 has seen Mathlib4 + most public technical corpora.
  Could "leak" gold-chunk vocabulary into a HyDE rewrite that
  wouldn't be there for an unseen corpus. F-035 amendment forces
  the paired orig/perturbed probe regardless; EXP-057's
  contamination probe is required.
- **Surface protocol confound (F-036/F-037)** — the rewriter LLM
  is run with a single fixed prompt across all queries; we are
  NOT running per-query per-tier surface calibration on the
  rewriter. This is acceptable because the rewriter's output is
  consumed by an embedder (no prompt-surface effect on the
  embedder), not by another reasoning model. Documented in
  EXP-057's confounders section.

## Alternatives considered

### A. Stay on raw query

Rejected. ADR-040 attacks one side of the F-035 surface fragility
problem; the other side is unaddressed. The published evidence on
query-rewriting is consistent and the cost is small.

### B. HyDE only (no multi_query)

Rejected as the stopping point. HyDE is single-best-guess; on an
ambiguous query the single hypothetical answer can drift hard
from the gold topic. Multi_query hedges by retrieving against
multiple reformulations. EXP-057's H1 measures both arms; if
multi_query measurably under-performs HyDE *and* fails a per-arm
cost-effectiveness gate, ADR-047 narrows to HyDE-only.

### C. Multi_query only (no HyDE)

Rejected as the stopping point for the symmetric reason. The
existing Phase-12 code is multi_query-shaped; adding HyDE costs
~150 LoC + one new prompt. EXP-057's H1 measures both arms; if
HyDE measurably under-performs multi_query *and* fails the
per-arm cost-effectiveness gate, ADR-047 narrows to
multi_query-only.

### D. Train a fine-tuned query rewriter (Self-RAG / CRAG)

Rejected at this layer. Self-RAG / CRAG train the LLM to emit
reflection tokens that decide when to retrieve and when to
rewrite. The lab does not yet have a custom-trained retriever
checkpoint; training one is a separate experiment (EXP slot TBD,
gated on EXP-051 + EXP-057 landings). This ADR ships the
zero-training plug-in stage; the trained alternative is the next
step if zero-training plateaus.

### E. Agentic / self-querying RAG (LangChain LangGraph,
LlamaIndex SubQuestionQueryEngine)

Rejected for this ADR. Agentic RAG moves retrieval into a
multi-step graph the LLM drives — strictly more powerful than
query rewriting, but the latency budget is 5-10 s per agent step
(multiple LLM hops). Park as a follow-up ADR once the simpler
zero-graph rewriter is shipped and its plateau measured. Survey
doc 04 (`rag-context-survey-2026-06-20-04-agentic-self-querying-rag.md`)
collects the prior art for the follow-up.

### F. Make the rewriter the agent's own LLM (no separate model)

Rejected on the latency budget. The agent's own LLM is the
prover / steward / research-assistant — calling it for rewriting
adds a full reasoning-model call (~5-30 s on a 30B-class L1
model) per retrieval. The rewriter must be a cheap, dedicated
call; L2 kimi-k2.6-cloud is the right fit (fast first-token,
strong language understanding, no co-loading on the 3080 Ti).

## Status

`proposed` — gated on EXP-057. EXP-057 itself is gated on EXP-051
landing first (need ADR-040's contextual-retrieval baseline measured
for the H2 stacking test). Decision branches:

- **H1 + H2 confirm**: ADR-047 lands as written. Default `LAB_RAG_QUERY_REWRITE_MODE`
  flips to whichever single mode (or `both`) won H1.
- **H1 confirms for one mode only**: ADR-047 narrows to that mode.
- **H2 fails (rewrite and contextual don't stack)**: ADR-047 still
  lands (query-rewrite is useful in isolation), but the
  recommended recipe per KB is "pick the cheaper of the two
  interventions" — query-rewrite for small KBs that don't justify
  a contextual-prepend rebuild; contextual-prepend for large
  long-lived KBs where the rewriter latency dominates.
- **H1 fails**: ADR-047 is rejected; the lab stays on raw query
  and looks at alternative D (trained rewriter) or E (agentic
  RAG) as next steps.
