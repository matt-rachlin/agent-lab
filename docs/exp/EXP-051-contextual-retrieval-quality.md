---
doc_id: exp-051-contextual-retrieval-quality
title: 'EXP-051: contextual retrieval + reranker quality lift on Mathlib4 and
  miniF2F-valid — does the stack improve recall@10 by ≥5pp over raw_hybrid?'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-06-20'
last_updated: '2026-06-20'
last_verified: '2026-06-20'
tags:
- lab
- exp
- rag
- contextual-retrieval
- reranker
- mathlib4
- minif2f
- adr-004
- adr-040
- pre-registered
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-007-rag-registry
- kind: doc
  target: adr-040-contextual-retrieval
- kind: doc
  target: f-035-exp-044-contextual-retrieval-ceiling
- kind: doc
  target: f-007-reranker-validation-refuted
- kind: doc
  target: exp-046-theorem-prover-001
- kind: code
  target: scripts/exp051_contextual_retrieval.py
- kind: code
  target: packages/lab-rag/src/lab/rag/index.py
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: exp-044-contextual-retrieval-bakeoff
- kind: doc
  target: exp-052-context-recipe-matrix
- kind: doc
  target: exp-053-research-assistant-mvp
- kind: code
  target: scripts/build_mathlib_retrieval_kb.py
- kind: code
  target: scripts/lab_self_queries_perturbed_twin.py
---

# EXP-051: contextual retrieval + reranker quality lift

Date created: 2026-06-20
Status: planned (pre-registered this commit)

## Question

On the **Mathlib4 KB** (load-bearing for the EXP-046 prover stack)
and a **held-out miniF2F-valid retrieval probe** (cross-corpus check),
does the ADR-040 retrieval stack — Anthropic-style contextual prepend
+ second-stage cross-encoder reranker — lift **recall@10 by ≥5pp
absolute** over the current `raw_hybrid` baseline at fixed
embedder (`Qwen3-Embedding-0.6B`)?

EXP-051 is the generalization of EXP-044's question off the (paused)
lab-self KB onto the live Mathlib4 KB plus an end-task-aligned probe.
It is also the gate ADR-040 needs to land.

## Setup

### Held fixed

- **Embedder**: `Qwen3-Embedding-0.6B` (local, served via Ollama).
  Same across all 4 arms.
- **Index backend**: `lancedb` per `packages/lab-rag/src/lab/rag/index.py`.
  Same across all 4 arms.
- **Hybrid scorer**: existing `hybrid_query` (dense + BM25, weights
  per current defaults). Same across all 4 arms; only the prepend +
  rerank layers differ.
- **Chunker**: 512-token chunks, 64-token overlap (Mathlib4 KB's
  current chunker). Chunk ids stable, so retrievals are pp-paired
  across arms.
- **Eval suites**:
  - `lab-self-queries-v0.1` — the n=209 held-out lab-self query set
    EXP-044 stages (gold chunks, stratified by query type). Used as
    the **primary** suite because it's already labeled and stratified.
  - `minif2f-valid-retrieval-v0.1` — held-out miniF2F-valid retrieval
    probe (TBD; n≥150 queries derived from EXP-046's prover-failed
    tasks, each labeled with the Mathlib4 chunk that *would have*
    proved the task). Used as the **H2** cross-corpus generalization
    test.
- **Reranker candidates**: `Qwen3-Reranker-0.6B` and
  `BGE-reranker-base`. Both run on the 3080 Ti; both fit alongside
  the embedder.

### Arms

- **(a) `raw_hybrid`** (control): naive chunks + `hybrid_query` top-10.
  No prepend, no rerank. This is today's stack.
- **(b) `+contextual`**: chunks with prepend context (50-100 token
  doc-level summary, driver = `qwen3-30b-moe`, prompt + driver SHA
  pinned per ADR-040). `hybrid_query` top-10. No rerank.
- **(c) `+reranker`**: naive chunks + `hybrid_query` top-100 →
  cross-encoder rerank → top-10. Reranker is the EXP-051-picked
  model (see picking rule below).
- **(d) `+both`**: contextual chunks + `hybrid_query` top-100 →
  cross-encoder rerank → top-10. Stacked.

The reranker-picking rule for arms (c) and (d): run EXP-051 once
with **`Qwen3-Reranker-0.6B`** in slot (c)/(d), once with
**`BGE-reranker-base`**, and report both. The deployable pick (per
ADR-040) is whichever recall@10 lift is higher; on a within-CI tie,
BGE-base wins on smaller-model operational grounds.

### Matrix

- 4 arms × 2 reranker variants (only affects c/d) × 2 suites ×
  (209 + ≥150) queries × 8 seeds = **≥34,576 cells** worst case.
  Seed-level variance: (i) prepend generation jitter (driver served
  via Ollama at temp=0 still has scheduling non-determinism), (ii)
  rerank ties broken by deterministic id ordering (low variance
  contribution), (iii) embedder batching jitter.
- Suite a is the only suite where (b)/(d) need re-prepended chunks
  on the lab-self side — those chunks share ids with EXP-044's
  cached `ctx:*` summaries and can be reused if the driver pin
  matches. On the Mathlib4 side, prepend generation is fresh.

### Estimated cost

- Prepend generation (Mathlib4 ~200k chunks × ~50-100 token
  summary at ~5 tok/s with 4-way Ollama parallelism): ~50-90 min
  wall. One-time at index build.
- Re-embed (200k chunks × ~150 chunks/sec): ~22 min wall.
- Per-query cost: dense + BM25 + (for c/d) 200ms rerank pass.
  ~34k cells × ~300ms avg = ~3 hrs end-to-end on 4-way parallel
  embedder + reranker workers.
- Total wall time: ~5-7 hrs (dominated by prepend generation).
- Cloud cost: $0 (all local).
- GPU envelope: embedder (~1.2 GB) + reranker (~0.7-1.2 GB) +
  driver during build (~6 GB qwen3-30b-moe Q4) — fits within 12 GB
  in disjoint phases (prepend build first; then unload driver;
  then query-time runs with embedder + reranker only).

## Hypotheses

- **H1 (contextual lift, primary suite)**: mean recall@10 for arm
  **(b)** `+contextual` ≥ arm **(a)** `raw_hybrid` + **5pp absolute**
  on the `lab-self-queries-v0.1` suite. Paired-bootstrap 95% CI
  lower bound on the absolute lift > 0pp.
- **H2 (cross-corpus generalization)**: H1 holds (mean recall@10
  arm (b) ≥ arm (a) + 5pp absolute, CI lower bound > 0pp) on the
  `minif2f-valid-retrieval-v0.1` held-out probe.
- **H3 (rerank additivity, primary suite)**: mean recall@10 for arm
  **(d)** `+both` ≥ arm **(b)** `+contextual` + **3pp absolute**.
  The reranker's marginal contribution must clear the 200ms/query
  cost. Tested separately for each reranker variant; the picked
  reranker is whichever delivers H3.
- **H4 (precision@10 doesn't collapse)**: mean precision@10 across
  arms (b)/(c)/(d) does not regress >0.05 absolute vs arm (a) on
  either suite. Catches the prepend-hallucination failure mode.
- **H5 (no per-stratum collapse on primary suite)**: H1 holds with
  Δ ≥ 0pp absolute (not necessarily ≥5pp) in **each** of the 4
  query-type strata in `lab-self-queries-v0.1`. Catches the "wins
  on factual lookup, fails on cross-doc reasoning" failure mode.
- **H6 (ADR-040 deployable gate)**: H1 + H2 + H4 + H5 all confirm,
  AND H3 confirms for at least one reranker variant. ADR-040 lands
  as written with the H3-passing reranker.

H6 is the deployable-gate hypothesis; H3's per-variant verdict
picks the reranker.

## Kill criteria

- **Contamination probe fails** (see below): if the paired
  orig/perturbed retrieval probe on arm (a) shows
  |Δ(orig − perturbed)| > 0.05 recall@10, the baseline is
  surface-form-overfit and the comparison is meaningless. Halt;
  re-do with a sanitized query set.
- **Driver drift mid-build**: if the prepend driver's model SHA
  changes during the build, halt and restart with the pinned SHA.
- **GPU pressure**: if the 3080 Ti OOMs with embedder + reranker
  co-loaded during query phase, fall back to CPU-only reranker
  (BGE-base only — Qwen3-Reranker on CPU is too slow). Record the
  fallback in the analysis.
- **Cost overrun**: hard cap 8 GPU-hours; abort if exceeded (no
  cloud cost so the ADR-026 actor isn't the gate, but compute time
  is).
- **Prepend-driver hallucinated gold leakage**: if any chunk's
  prepend text contains a verbatim ≥10-token span that matches a
  gold-chunk identifier from any query, halt; the driver is
  poisoning the index.

## Confounders to control

- **Chunker pinned**: 512+64 chunker is the same instance across
  arms; chunk ids stable so retrievals are pp-paired.
- **Embedder pinned**: `Qwen3-Embedding-0.6B` SHA recorded; Ollama
  `OLLAMA_MODEL_DIGEST` verified at sweep start.
- **Reranker pinned**: each candidate reranker's SHA + tokenizer
  hash recorded; same digest checked at sweep start.
- **Prepend driver pinned**: `qwen3-30b-moe` SHA + system prompt
  SHA + temperature (=0) recorded; cache entries signed with
  (chunk text hash, driver SHA, prompt SHA).
- **Seed-level pairing**: same seed per cell across arms (where
  applicable — rerank scoring is deterministic given the dense+BM25
  candidate set, so seed only varies driver generation phase + Ollama
  embedder batching).
- **Query order**: randomized once per seed; same order across arms
  in a given seed.
- **Hybrid weights frozen**: the existing `hybrid_query` dense+BM25
  weights are NOT tuned per arm. Tuning is a separate EXP if needed.

### Contamination posture

Per the 2026-06-17 amendment (PaCoST-style probe, n ≥ 100
stratified): **probe is in scope** because:

- Mathlib4 is publicly crawlable and overlaps the embedder's
  training mix (Qwen3-Embedding's pretraining likely saw Mathlib).
  F-035's surface-form result is direct evidence of this exposure
  on the lab-self KB; Mathlib4 is more, not less, exposed.
- The headline H1/H2 results will be claimed at importance 6-7 if
  ADR-040 lands. Importance >5 requires the paired probe.

Probe design (separate from the main eval, runs at dispatch gate):

- **Probe corpus, primary suite**: paired orig/perturbed twin of
  each `lab-self-queries-v0.1` query — perturbation = entity-rename
  inside the query body + non-meaning-altering paraphrase, gold
  chunk unchanged.
- **Probe corpus, secondary suite**: paired twin of each
  `minif2f-valid-retrieval-v0.1` query — same recipe.
- **n**: 100 paired pairs per suite, stratified by query type (25
  per type × 4 types on lab-self; stratified by miniF2F category on
  miniF2F).
- **Generator**: `scripts/lab_self_queries_perturbed_twin.py` (lab-self
  side, exists per F-035) and
  `scripts/minif2f_retrieval_perturbed_twin.py` (miniF2F side, **landed
  2026-07-17** — see Amendment below).
- **Pass criterion**: |Δ(orig − perturbed)| ≤ 0.05 absolute on
  recall@10 for arm **(a)** `raw_hybrid` (the most exposed-to-
  memorization arm). If arm (a) fails, all arms run with importance
  cap ≤ 5.
- **If miniF2F probe twin script not landed at dispatch time**: H2
  is reported as "untested under contamination amendment" and H6
  cannot fire (the deployable gate requires H2). The H1+H3+H4+H5
  side can still land at importance ≤ 6.

## Amendment 2026-07-17 (CF-02 — miniF2F retrieval twin generator landed)

The held-out miniF2F retrieval twin (`docs/exp/_data/minif2f-valid-retrieval-twin-v0.1.yaml`)
shipped as c3-batch-D admission scaffolding (commit `a2ac2678`) **without a committed
generator**, so its exact selection RNG was unrecoverable and it could not be
regenerated for the dispatch-gate reproducibility check. `scripts/minif2f_retrieval_perturbed_twin.py`
now closes that gap:

- **Canonical + deterministic**: `--verify` regenerates in-memory and diffs against the
  on-disk twin, failing closed on any drift; the twin is now reproducible from
  `seed=20260717`. Because EXP-051 is still `planned` (no run has consumed the twin), the
  selection was re-pinned deterministically from the source suite — no result depended on
  the prior opaque selection.
- **Recipe reconciliation of §230**: the miniF2F-side perturbation is
  **declaration-identifier rename** (`theorem aime_1991_p1 …` → `theorem exp051_probe_NNN …`),
  theorem body + gold Mathlib import labels byte-for-byte unchanged. For *retrieval*
  contamination this is the correct realization of the §230 "same recipe" intent: the
  competition problem-name is the memorized surface token a contaminated retriever keys on,
  while the math body is exactly what a clean retriever must match — so renaming only the
  identifier isolates surface-name memorization without touching the gold-relevance signal.
- Source pin unchanged (`minif2f-valid-retrieval-v0.1.yaml` sha256 `2f919d9a…`); quotas
  preserve the committed stratification profile (competition 33 / algebra 29 / numbertheory
  25 / other 10 / induction 3 = 100). No model calls.

## Reproduction

```bash
# 1. Register the plan (this file).
lab exp register docs/exp/EXP-051-contextual-retrieval-quality.md

# 2. Held-out miniF2F retrieval probe + twin (LANDED 2026-07-17):
#    - docs/exp/_data/minif2f-valid-retrieval-v0.1.yaml
#    - scripts/minif2f_retrieval_perturbed_twin.py  (--verify = reproducibility gate)

# 3. Build the contextual Mathlib4 KB:
python scripts/build_mathlib_retrieval_kb.py --contextual \
  --driver qwen3-30b-moe \
  --out /home/user/db/kb/mathlib4-contextual

# 4. Verify embedder + reranker digests:
lab rag verify-digests --embedder Qwen3-Embedding-0.6B \
  --reranker Qwen3-Reranker-0.6B,BGE-reranker-base

# 5. Run the contamination probe on arm (a) for both suites:
python scripts/lab_self_queries_perturbed_twin.py --n 100 \
  --stratified --target-arm raw_hybrid
python scripts/minif2f_retrieval_perturbed_twin.py --n 100 \
  --stratified --target-arm raw_hybrid

# 6. DISPATCH-GATED — only after probes pass + digests verified +
#    miniF2F probe twin script landed:
lab-dispatch scripts/exp051_contextual_retrieval.py \
  --suite lab-self --suite minif2f-valid-retrieval \
  --reranker Qwen3-Reranker-0.6B,BGE-reranker-base \
  --seeds 8 --enforce-pre-registration

# 7. Analyze + write F-NNN. Importance 7 if H6 confirms (ADR-040
#    deployable for both KBs); importance 6 if H1+H4+H5 only
#    (ADR-040 narrows to one of the partial branches); importance 5
#    if only the cross-corpus or precision gate clears.
```

## Pre-mortem

- **Risk**: the 5pp absolute H1 gate is too aggressive on the
  lab-self KB at its small corpus size (EXP-044's 30% relative gate
  was already flagged as aggressive). Mitigation: H1's primary
  reading is the CI on absolute lift; an inconclusive H1 (CI
  crosses 0pp) prompts EXP-051b at a relaxed 3pp gate on lab-self,
  with H2 (miniF2F, larger effect expected) carrying the deployable
  signal.
- **Risk**: prepend-driver hallucination lifts H1 numerically but
  hurts downstream prover quality on EXP-046 (the "retrieval looks
  better, prover does worse" failure mode). Mitigation: H4
  (precision@10) catches the most blatant version; a follow-up
  EXP-051c re-runs the EXP-046 prover with arm (d)'s retrieval to
  measure end-task lift directly. The current EXP gates only on
  retrieval metrics; deployment for the prover stack is a separate
  gate.
- **Risk**: Qwen3-Reranker-0.6B's tokenizer mismatches the
  Mathlib4 chunks' formal Lean syntax (the reranker may not
  segment Lean expressions usefully), giving BGE-reranker-base a
  spurious win. Mitigation: report per-stratum H3 (factual lookup
  vs Lean-formal vs proof-step) and note any reranker-tokenizer
  interaction in the writeup.
- **Risk**: the cached lab-self `ctx:*` summaries (1341 entries
  from EXP-044's paused build) were generated by a driver version
  that no longer matches the current pin. Mitigation: cache
  validity is checked via (chunk text hash, driver SHA, prompt SHA);
  mismatched entries are regenerated. Cache hit-rate logged in the
  analysis.
- **Risk**: re-running EXP-046 (pueue 237) and exp043b (pueue 238)
  while EXP-051's KB build is consuming the driver + embedder
  causes GPU contention. Mitigation: dispatch EXP-051 AFTER
  pueue 237 + 238 finish; the dispatcher checks the active-job
  table.

## Out of scope

- Tuning the hybrid dense+BM25 weights — frozen at current defaults.
  EXP-052 if needed.
- Alternative embedders (qwen3-embedding:8b-q8_0, e5-large, bge-m3).
  EXP-053 if H6 fails on the current embedder.
- Graph retrieval (LightRAG / GraphRAG). Parked per ADR-040
  alternative E.
- End-to-end prover lift on EXP-046 from the new retrieval stack.
  EXP-051c (gated on H6).
- The lab-self KB build resume (gated on the user's decision per
  EXP-044's un-met dependency #1).

## Files

- `scripts/exp051_contextual_retrieval.py` — dispatch driver
  (this commit, scaffold only).
- `conf/sweep/exp-051-contextual-retrieval-quality.yaml` — sweep
  config (TBD; lands with the full dispatch).
- `docs/exp/_data/minif2f-valid-retrieval-v0.1.yaml` — TBD,
  miniF2F-valid retrieval probe.
- `scripts/minif2f_retrieval_perturbed_twin.py` — TBD,
  contamination probe for the miniF2F side.
- `scripts/build_mathlib_retrieval_kb.py --contextual` — flag to
  add to the existing builder.
- `analysis/exp-051/` — post-run analysis (per-arm, per-reranker,
  per-suite, per-stratum recall@k curves; precision@10 plot;
  reranker pick verdict).

## Followups gated on this result

- **H6 confirmed**: ADR-040 lands as written. The H3-passing
  reranker becomes default. EXP-051c re-runs EXP-046 with the new
  retrieval stack to measure end-task prover lift.
- **H1 + H4 + H5 confirm, H2 fails**: ADR-040 lands restricted to
  the lab-self KB; Mathlib4 stays on raw_hybrid pending an
  EXP-051b that diagnoses the cross-corpus gap.
- **H1 confirms, H3 fails for both rerankers**: ADR-040 narrows to
  contextual-prepend only.
- **H1 fails, H3 confirms**: ADR-040 narrows to reranker-only.
- **H1 + H3 both fail**: ADR-040 is rejected. The embedder is the
  bottleneck; EXP-053 swaps to a larger embedder.

## Un-met dispatch dependencies

1. `docs/exp/_data/minif2f-valid-retrieval-v0.1.yaml` — held-out
   miniF2F-valid retrieval probe (gold-chunk-labeled, n≥150
   stratified by miniF2F category). Not yet landed.
2. `scripts/minif2f_retrieval_perturbed_twin.py` — miniF2F probe
   twin generator. Not yet landed.
3. `scripts/build_mathlib_retrieval_kb.py --contextual` — the
   contextual-mode flag on the existing builder. Not yet landed.
4. `Qwen3-Reranker-0.6B` and `BGE-reranker-base` available via the
   lab's model serving (Ollama or sentence-transformers loader).
   Reranker integration in `packages/lab-rag/src/lab/rag/index.py`
   is the ADR-040 implementation work.
5. Prepend driver `qwen3-30b-moe` pinned; system prompt SHA
   recorded; prepend cache schema landed.
6. pueue 237 (EXP-046) and pueue 238 (exp043b) finished — EXP-051's
   driver / embedder / reranker contend for the same GPU.
7. `lab-self-queries-v0.1` n=209 query set is the EXP-044 artifact;
   reused here. Already landed.
