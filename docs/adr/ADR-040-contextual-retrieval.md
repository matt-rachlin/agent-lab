---
doc_id: adr-040-contextual-retrieval
title: 'ADR-040: adopt contextual retrieval + second-stage reranker for the
  Mathlib4 + lab-self KBs'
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
- contextual-retrieval
- reranker
- qwen3-reranker
- bge-reranker
- mathlib4
- nygard
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-007-rag-registry
- kind: doc
  target: f-035-exp-044-contextual-retrieval-ceiling
- kind: doc
  target: exp-044-contextual-retrieval-bakeoff
- kind: code
  target: packages/lab-rag/src/lab/rag/index.py
- kind: code
  target: packages/lab-rag/src/lab/rag/embedder.py
- kind: doc
  target: exp-029-cloud-model-bakeoff
- kind: doc
  target: exp-046-theorem-prover-001
- kind: doc
  target: exp-051-contextual-retrieval-quality
- kind: doc
  target: f-007-reranker-validation-refuted
---

# ADR-040: adopt contextual retrieval + second-stage reranker

Date: 2026-06-20
Status: proposed (decision pending EXP-051 readout)

## Context

The current RAG stack in `lab.rag.*` is intentionally minimal:

- Embedder: `Qwen3-Embedding-0.6B` (local, served via Ollama).
- Index: `lancedb` with hybrid dense + BM25 (`hybrid_query` in
  `packages/lab-rag/src/lab/rag/index.py`).
- Chunks: raw text only — no document-level context prepended.
- Reranker: none. Top-k is whatever the hybrid scorer returns.
- Active KBs: Mathlib4 (`~/db/kb/mathlib4/`, ~200k chunks), lab-self
  (`~/db/kb/lab-self/`), and the smoke-sized `mathlib4-smoke` (3k
  chunks) that EXP-046 uses today.

Two empirical signals pressure this baseline:

1. **F-035 (paired orig/perturbed retrieval probe, n=400 stratified)**
   showed surface-form fragility on the lab-self KB: recall@10 drops
   ~8pp under entity-rename + paraphrase perturbation that leaves gold
   chunk unchanged. The naive embedder + hybrid scorer is reading
   shallow surface features, not the underlying claim. Raised
   contamination posture: any new retrieval claim above importance 5
   needs the paired n≥100 stratified probe (2026-06-17 amendment to
   ADR-004).
2. **EXP-046 throughput** on the Mathlib4-smoke KB shows the top-10
   hybrid candidates often contain the right Mathlib declaration in
   positions 5-10 — the model just doesn't see it in its 6-chunk
   context window. A reranker that bubbled the relevant chunk to the
   top-3 would lift the prover's success rate without retraining.

Anthropic published "Contextual Retrieval" (2024) showing that
prepending a 50-100 token doc-level summary to each chunk before
embedding lifts recall@10 by 35-50% on multi-doc corpora at modest
re-embed cost. F-007 (lab) and published BGE numbers show
second-stage cross-encoder reranking lifts recall@10 by an additional
5-15pp on dense-retrieval candidates. The combination is the
state-of-practice for production RAG; the lab has been deferring it
behind ADR-007's "ship the simplest thing first" stance.

The simplest thing has now hit its ceiling: F-035 says the naive
retriever can't ground claims at importance ≥6 on its own, and
EXP-046's prover is bottlenecked by retrieval quality. Time to add
the next stage.

EXP-044 is the lab-self KB version of this question. ADR-040 is the
generalization across KBs — Mathlib4 first (because it's the
load-bearing retrieval target for the prover stack and EXP-046
exposes the most direct gain), lab-self second (depends on the
paused lab-self contextual build script being resumed).

## Decision

Adopt two changes to the retrieval pipeline, gated on EXP-051's
recall@10 readout:

### 1. Contextual prepend (Anthropic 2024)

For each chunk in the index, the indexing pipeline generates a 50-100
token doc-level summary describing "what this chunk is about in the
context of the whole document". The summary is prepended to the chunk
text **before embedding** (and before BM25 tokenization). The chunk's
displayed content is unchanged when surfaced to a downstream agent —
only the retrieval representation carries the prepend.

Driver for the prepend generation: the lab's local steward driver
(`qwen3-30b-moe` via LiteLLM), with a pinned system prompt + temp=0.
The prepend prompt + driver SHA are recorded in the index manifest
so cache validity can be checked at next rebuild.

### 2. Second-stage reranker

The retrieval pipeline gains a `rerank(query, candidates)` stage:
hybrid scorer returns top-100, the reranker scores each
(query, chunk) pair, and the top-10 by rerank score is returned. The
two candidate rerankers to compare in EXP-051:

- **`Qwen3-Reranker-0.6B`** (~600M params, ~1.2 GB VRAM) — F-007
  pick for the paused lab-self bake-off (EXP-044). Same family as
  the embedder; consistent tokenizer.
- **`BGE-reranker-base`** (~280M params, ~700 MB VRAM) — widely
  deployed, well-characterized published numbers, runs fast on CPU
  as a fallback for the embedder-loaded GPU.

EXP-051 picks the deployable reranker by recall@10 lift; on a
within-CI tie, the smaller model (BGE-base) wins on operational
grounds.

### Scope of this ADR

- Applies to: Mathlib4 KB (load-bearing for EXP-046, EXP-029
  follow-ups), lab-self KB (load-bearing for the steward +
  finding-drafter, gated on EXP-044's KB-build resume).
- Does NOT apply to: any KB built before this ADR lands — those keep
  their current shape until rebuild, and the registry (ADR-007)
  records whether each KB is `naive` vs `contextual+reranked`.
- The change is composable with the existing `hybrid_query` — the
  reranker is the new outer layer; the hybrid scorer is the candidate
  generator.

## Consequences

### Mandatory

- `packages/lab-rag/src/lab/rag/index.py` gains a `rerank_query`
  function that wraps `hybrid_query` with the cross-encoder reranker.
  Default `top_k_candidates=100`, `top_k_return=10`. Reranker model
  pinned via env var (`LAB_RAG_RERANKER`) defaulting to whichever
  model EXP-051 picks.
- A new `scripts/build_mathlib_retrieval_kb.py --contextual` flag
  drives the prepend-generation pass. Existing naive Mathlib4 KB
  stays on disk under its current name; the contextual variant lands
  as `mathlib4-contextual` so EXP-046 can swap retrievers via env
  flag without re-running compute.
- `lab.rag` README is updated to describe the new path. ADR-007
  registry rows for affected KBs get the `retrieval_shape` field.

### Cost

- Re-embed cost on Mathlib4 (~200k chunks): the embedder runs at
  ~150 chunks/sec on the 3080 Ti; full re-embed ~22 min wall. Adding
  the prepend generation (Ollama-served qwen3-30b-moe at ~5 tok/s
  for the 50-100 token summary) is dominated by generation: ~3-4
  hrs wall for the full Mathlib4 corpus, parallelizable across 4
  Ollama workers to ~50-90 min.
- Per-query overhead at retrieval time: +200 ms for the reranker
  pass (cross-encoder on ~100 candidates on the 3080 Ti). EXP-046
  throughput drops from ~7 cells/min to ~6 cells/min — acceptable.
- VRAM: the reranker (~1.2 GB Qwen3 or ~0.7 GB BGE) co-loads with
  the embedder (~1.2 GB Qwen3-Embedding-0.6B). Total RAG footprint
  ~2-3 GB, leaving ~9 GB for the prover/judge model. Fits.
- Disk: the contextual variant doubles the index size (prepend text
  + embedding). ~4 GB additional on Mathlib4.

### Expected gain (published + lab signals)

- Anthropic 2024: +35-50% relative recall@20 on multi-doc corpora
  from contextual prepend alone. Lab is asking for +5pp absolute
  recall@10 (≈+8-15% relative on a 0.4-0.6 baseline) as the H1 gate
  — a meaningfully conservative target relative to published numbers.
- BGE-reranker / F-007 lab signals: +5-15pp absolute recall@10 from
  cross-encoder rerank on dense candidates.
- Stacked, the gate is +5pp on H1 (contextual alone) and a further
  marginal contribution from rerank tested in EXP-051's H3.

### Risks (named, mitigated in EXP-051)

- **Prepend hallucination**: the driver writes a summary that
  *claims* the chunk is about something it isn't. Lifts retrieval
  scores artificially, hurts downstream answer quality. Mitigated by
  EXP-051's precision@10 gate and by holding out a contamination
  probe (paired orig/perturbed at n≥100 stratified).
- **Reranker overfit to corpus**: the picked reranker may not
  generalize beyond Mathlib4. EXP-051's H2 tests on a held-out
  miniF2F-valid retrieval probe (the prover's actual eval).
- **Cache drift**: the 1341 cached `ctx:*` summaries from the paused
  EXP-044 build are NOT reused for Mathlib4 (different corpus). New
  generation; each entry signed with (driver SHA, prepend prompt SHA,
  chunk text hash).

## Alternatives considered

### A. Stay on naive hybrid

Rejected. F-035 already shows the naive retriever can't carry
importance ≥6 claims; EXP-046 is retrieval-bottlenecked. Doing
nothing is choosing to cap the prover stack at the current
recall@10.

### B. Reranker only, no contextual prepend

Rejected as a stopping point — the published evidence is that the
two stack additively, and the prepend cost is one-time at index
build. EXP-051's H3 will test the reranker-only arm explicitly as
the fallback decision path; if H1 (contextual lift) fails but H3
(rerank lift) holds, ADR-040 narrows to rerank-only.

### C. Contextual prepend only, no reranker

Rejected at the operational level — adding a 200ms rerank step to
already-paid query latency is a small cost for the published +5-15pp
lift. EXP-051's H2 will test the contextual-only arm; if rerank
adds nothing measurable, ADR-040 narrows to prepend-only.

### D. Switch embedder to a larger model

Rejected for now. Qwen3-Embedding-0.6B is the F-007 deployable; a
larger embedder (e.g. `qwen3-embedding:8b-q8_0`) would tie up
~6-10 GB of the 12 GB GPU and is incompatible with co-loading a
prover/judge model. Re-evaluate after EXP-051 lands; if recall@10
is still the bottleneck, an embedder swap is the next ADR.

### E. Graph retrieval (LightRAG / GraphRAG)

Rejected for this ADR — operationally heavier (graph build,
storage, additional driver calls), and the published gains over
hybrid+rerank+contextual are not consistently above noise on
technical corpora the size of Mathlib4. Park as a later option once
the simpler stack is shipped.

## Status

`proposed` — awaiting EXP-051 readout. The decision branches:

- **H1 + H2 confirm + H3 picks a reranker**: ADR-040 lands as
  written. Both the contextual prepend and the picked reranker
  become default for Mathlib4 + (gated) lab-self.
- **H1 confirms, H3 picks no reranker (within-CI tie favors
  no-rerank)**: ADR-040 narrows to contextual-prepend only.
- **H1 fails, H3 picks a reranker**: ADR-040 narrows to reranker
  only.
- **Both fail**: ADR-040 is rejected; revisit with a different
  embedder (alternative D) or graph retrieval (alternative E).
