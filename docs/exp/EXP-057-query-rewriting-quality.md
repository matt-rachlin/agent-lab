---
doc_id: exp-057-query-rewriting-quality
title: 'EXP-057: query-side rewriting quality lift — does HyDE or multi-query
  expansion lift recall@10 by ≥5pp on lab-self-queries-v0.1, and does it stack
  additively with ADR-040 contextual retrieval?'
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
- query-rewriting
- hyde
- multi-query
- rrf
- adr-004
- adr-047
- adr-040
- pre-registered
- dispatch-gated
- gated-on-exp-051
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-007-rag-registry
- kind: doc
  target: adr-034-prompt-registry-version-pin
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-040-contextual-retrieval
- kind: doc
  target: adr-047-query-rewriting
- kind: doc
  target: f-035-exp-044-contextual-retrieval-ceiling
- kind: doc
  target: exp-051-contextual-retrieval-quality
- kind: code
  target: packages/lab-rag/src/lab/rag/query_rewrite.py
- kind: code
  target: packages/lab-rag/src/lab/rag/index.py
- kind: code
  target: scripts/exp057_query_rewriting.py
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: exp-044-contextual-retrieval-bakeoff
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: exp-053-research-assistant-mvp
- kind: doc
  target: f-036-exp-047-sandbagging-gap
- kind: doc
  target: f-037-exp-047b-confound-confirmed
- kind: code
  target: scripts/lab_self_queries_perturbed_twin.py
---

# EXP-057: query-side rewriting quality lift

Date created: 2026-06-20
Status: planned (pre-registered this commit). **Gated on EXP-051
landing first** — H2 needs the contextual-retrieval baseline measured
before the stacking test is meaningful.

## Question

On the **lab-self-queries-v0.1** retrieval suite (the same n=209
stratified suite EXP-044 staged and EXP-051 uses as its primary
suite), does the ADR-047 query-rewriting stack — **HyDE** and/or
**multi-query expansion** — lift **recall@10 by ≥5pp absolute** over
the current `raw_query` baseline at fixed embedder
(`Qwen3-Embedding-0.6B`)?

And, conditioned on EXP-051 landing the ADR-040 contextual-retrieval
baseline: does the query-side rewrite **stack additively** with the
doc-side contextual prepend (within 1pp of the sum of the two
individual lifts)?

EXP-057 is the query-side complement of EXP-051. The two attack
opposite sides of the F-035 surface-fragility result: ADR-040
enriches the corpus side; ADR-047 enriches the query side. The
matrix lets us see which side is doing the work — and whether
paying for both is justified.

## Setup

### Held fixed

- **Embedder**: `Qwen3-Embedding-0.6B` (local, served via Ollama).
  Same across all 4 arms. Same SHA verified at sweep start (per
  EXP-051's confounders).
- **Index backend**: `lancedb` per
  `packages/lab-rag/src/lab/rag/index.py`. Same across all 4 arms.
- **Hybrid scorer**: existing `hybrid_query` (dense + BM25,
  weights = current defaults). Same across all 4 arms.
- **Chunker**: 512-token chunks, 64-token overlap (lab-self KB's
  current chunker, frozen for EXP-051 + EXP-057 comparability).
- **Reranker layer**: **off** in all 4 arms of EXP-057. The
  reranker is ADR-040's contribution and is measured in EXP-051;
  EXP-057 isolates the query-rewrite signal so the 2×2 (query-rewrite
  × contextual-prepend) interpretation is clean. A follow-up arm
  set ("EXP-057b" or an EXP-057 §addendum) may stack the reranker
  once ADR-040 picks the reranker variant.
- **Eval suite**: `lab-self-queries-v0.1` — n=209 held-out lab-self
  queries, gold chunks labeled, stratified by query type (the same
  4 strata EXP-051 uses). Primary because (a) it's already labeled,
  (b) it's the suite ADR-040's H1 lives on, so the stacking test
  (H2) is paired across exactly the same query set.
- **RRF constant**: `k = 60` (lab-wide
  :data:`lab.rag.RRF_K`; Cormack et al. 2009 recommendation; used
  by both `hybrid_query`'s internal fuse and the multi-query fuse
  in `lab.rag.query_rewrite.dedupe_and_fuse`).
- **Rewriter LLM (primary)**: L2 `kimi-k2.6-cloud` (Ollama Cloud).
  Temperature, prompt SHA, and model SHA pinned per ADR-047 §3 and
  ADR-034.
- **Rewriter LLM (L1 fallback, measured in H4 only)**: `qwen3:8b`
  (local Ollama).

### Arms

The primary 4-arm matrix (H1 / H3 / H5):

| Arm | Code | Query rewrite | Notes |
|---|---|---|---|
| **(a)** | `raw_query` | none (`RawRewriter`) | Control — today's pipeline. Single `hybrid_query` call. |
| **(b)** | `+hyde` | `HyDERewriter` | One LLM call per query → hypothetical-answer string → `hybrid_query` with the hypothetical as the dense-head query; raw query still used for the BM25 head per ADR-047 §2. |
| **(c)** | `+multi_query` | `MultiQueryRewriter` (N=4) | One LLM call → 5 strings (original + 4 reformulations); 5 `hybrid_query` calls; results RRF-fused via `dedupe_and_fuse(k=60)`. |
| **(d)** | `+both` | `HyDE ∘ MultiQuery` | Multi-query produces N+1=5 strings; HyDE runs on each → 5 hypothetical answers; 5 `hybrid_query` calls (each with one hypothetical on the dense head + the matching reformulation on the BM25 head); RRF-fused. |

The H2 stacking arms (run paired with the above) — these reuse
the contextual-prepended lab-self KB built for EXP-051's arm (b),
so they are **gated on EXP-051 landing first**:

| Arm | Code | Index | Query rewrite |
|---|---|---|---|
| **(a′)** | `+ctx_only` | EXP-051 arm (b)'s contextual-prepended KB | none |
| **(b′)** | `+ctx +hyde` | contextual-prepended KB | HyDE |
| **(c′)** | `+ctx +multi_query` | contextual-prepended KB | multi-query |
| **(d′)** | `+ctx +both` | contextual-prepended KB | both |

Eight arms in total; (a) and (a′) are the two control baselines.

### Matrix

- 8 arms × 209 queries × 8 seeds = **13,376 cells**.
- Plus H4 (rewriter-tier sensitivity): arms (b)/(c)/(d) re-run
  with the L1 rewriter (`qwen3:8b`) on a sub-sample of n=100
  queries × 4 seeds = 1,200 cells.
- Plus the contamination probe (separate, see below): paired
  orig/perturbed twin of 100 queries × 8 arms × 4 seeds = 6,400
  cells.
- Total: **~21,000 cells worst case**.
- Per-query rewrite cost: (b) 1 LLM call, (c) 1 LLM call, (d) 1+5=6
  LLM calls. Per-arm rewrite cache (LRU keyed on `(query, mode,
  model_sha, prompt_sha)`) hits 100% for repeat runs within a
  sweep; first-seed pays the full LLM cost, subsequent seeds replay.

### Estimated cost

- **Rewriter LLM calls (first seed only, after that cache hits)**:
  ~209 × (1 + 1 + 6) ≈ 1,672 L2 calls. At ~1.0 s p50 per call
  with 4-way concurrency → ~7 min wall for the rewriter phase.
  Cloud cost: ~$0.10 (kimi-k2.6-cloud at ~150 input + ~100 output
  tokens × $0.05/$0.15 per million).
- **Retrieval (hybrid_query)**: ~21k cells × ~80 ms ≈ 28 min wall
  at 1-way; ~7 min at 4-way concurrency.
- **Index re-use**: arms (a)-(d) use the existing lab-self KB.
  Arms (a′)-(d′) use EXP-051's contextual-prepended lab-self KB
  (no extra build cost on EXP-057's side).
- **Total wall time**: ~30-45 min on the 3080 Ti, dominated by
  the L2 rewriter calls (subject to Ollama Cloud Pro per-model
  parallelism cap of 4 — F-feedback-ollama-cloud-pro-parallelism).
- **Cloud cost**: ~$0.50 total (rewriter + the H4 L1 sub-sample
  uses local Ollama). Well under the ADR-026 cost gate.
- **GPU envelope**: embedder (~1.2 GB) + Ollama serving L1
  fallback (~5-7 GB qwen3:8b Q4) — peak ~8 GB. Fits within 12 GB
  with the steward unloaded. EXP-051's reranker is **not**
  co-loaded in EXP-057.

## Hypotheses

- **H1 (best query-rewrite arm lifts recall@10, primary)**: at
  least one of arms (b) `+hyde`, (c) `+multi_query`, (d) `+both`
  achieves mean recall@10 ≥ arm (a) `raw_query` + **5pp absolute**
  on `lab-self-queries-v0.1`. Paired-bootstrap 95% CI lower bound
  on the absolute lift > 0pp. The arm that wins H1 is the
  "deployable query-rewrite arm" for ADR-047's default flip.
- **H2 (query-rewrite + contextual stack additively)**: the lift
  from arm (d′) `+ctx +both` over arm (a) `raw_query` is **within
  1pp absolute of the sum** of (arm (a′)`+ctx_only` − (a)) lift
  and (arm-winning-H1 − (a)) lift. CI lower bound on the
  difference between observed and predicted-additive lift > -1pp
  (interaction is at most -1pp from purely additive).
- **H3 (per-mode marginal contribution)**: separately for
  (b) HyDE and (c) multi_query, the arm lifts recall@10 over
  (a) by ≥ **3pp absolute** with CI lower bound > 0pp. Identifies
  whether ADR-047's narrowing to one mode is viable.
- **H4 (rewriter tier sensitivity)**: on the n=100 H4 sub-sample,
  the L2-rewriter recall@10 lift exceeds the L1-rewriter lift by
  **≤ 2pp absolute** (i.e., L1 fallback is operationally
  acceptable). If L1 lags by >2pp, ADR-047's L1-fallback claim
  needs revision.
- **H5 (precision@10 doesn't collapse)**: mean precision@10
  across arms (b)/(c)/(d) does not regress more than **0.05
  absolute** vs arm (a) on the primary suite. Catches the HyDE
  "hallucinated-answer drifts to wrong-topic chunks" failure
  mode and the multi-query "topic-drift across reformulations"
  failure mode.
- **H6 (no per-stratum collapse)**: H1 holds with Δ ≥ 0pp absolute
  (not necessarily ≥5pp) in **each** of the 4 query-type strata
  in `lab-self-queries-v0.1`. Catches the "wins on factual lookup,
  fails on cross-doc reasoning" failure mode.
- **H7 (multi-query reformulation diversity)**: the mean pairwise
  cosine similarity between any two reformulations within a query
  (arm c, computed on the rewriter LLM's output strings embedded
  by `Qwen3-Embedding-0.6B`) is **≤ 0.95**. Catches the
  mode-collapse failure mode noted in ADR-047. Below the 0.95 cap
  means the rewriter is actually producing diverse phrasings; at
  the cap the multi-query arm degrades to repeated-query
  retrieval and H3 likely fails.
- **H8 (ADR-047 deployable gate)**: H1 + H5 + H6 + H7 all confirm,
  AND at least one of (H3-hyde, H3-multi_query) confirms. ADR-047
  lands as written with the H1-winning arm becoming default.

H8 is the deployable-gate hypothesis. H2 is the
contextual-retrieval-stacking question — the answer informs the
operational recommendation (use both vs use the cheaper one), but
H8 does not require H2.

## Kill criteria

- **Contamination probe fails** (see below): if the paired
  orig/perturbed retrieval probe on arm (a) `raw_query` shows
  |Δ(orig − perturbed)| > 0.05 recall@10, the lab-self baseline
  is surface-form-overfit and the EXP-057 comparison is
  meaningless. Halt; the EXP-051 result is *also* invalidated
  (same baseline, same suite). Re-do with a sanitized query set
  shared between EXP-051 and EXP-057.
- **Rewriter LLM cap hit during the sweep**: if Ollama Cloud Pro
  rate-limits us mid-sweep and >5% of arm-(b/c/d) queries fall
  back to ``[query]`` (rewriter failure → degraded to raw), halt
  the affected arm and re-run from the cache-warmed state.
- **Rewriter SHA drift mid-sweep**: if `kimi-k2.6-cloud`'s model
  SHA changes during the sweep (Ollama Cloud rolls a model
  update), halt; flush the rewrite cache; restart with the new
  SHA recorded.
- **HyDE mode-degenerates to raw**: if >20% of arm (b)'s
  hypothetical answers are < 30 chars (the LLM returned a stub),
  the arm is malfunctioning — halt and inspect prompt
  conditioning.
- **GPU pressure**: if the 3080 Ti OOMs with embedder + L1
  fallback rewriter co-loaded during the H4 sub-sample, fall back
  to running H4 with the rewriter on a separate Ollama instance
  on the CPU (`OLLAMA_HOST=…:11435`). Slower; still measures the
  tier gap.
- **Cost overrun**: hard cap **1 GPU-hour + $5 cloud cost**;
  abort if exceeded. (The estimate above is ~$0.50; the cap is
  10× margin.)
- **Rewriter prompt leakage of gold-chunk identifiers**: if the
  H7 diversity scan also detects that any hypothetical answer
  contains a verbatim ≥15-token span from a gold chunk's text
  identifier, halt — the rewriter is reproducing memorized
  Mathlib4-or-similar content and the H1/H5 results are
  contaminated.

## Confounders to control

- **Suite pinned**: `lab-self-queries-v0.1` is the same instance
  EXP-051 uses; query ids stable; pp-pairing across arms.
- **Chunker + embedder pinned**: same SHAs as EXP-051; index file
  byte-checksums recorded at sweep start.
- **Index pinned**: arms (a)-(d) use the lab-self KB at its
  current `~/db/kb/lab-self/` (as of 2026-06-20 — record the
  build manifest checksum). Arms (a′)-(d′) use EXP-051's
  contextual-prepended build at `~/db/kb/lab-self-contextual/`
  (depends on EXP-051 landing that build).
- **Rewriter LLM pinned**: model SHA + prompt SHA + temperature
  recorded per
  :class:`lab.rag.query_rewrite.RewriterModelPin`; sweep aborts
  on drift (kill criterion above).
- **Rewriter cache**: persistent disk cache at
  `~/db/m/rag-rewrite-cache-exp057.sqlite`; cache key is `(query,
  mode, model_sha, prompt_sha, temperature)`. Cleared between
  L2-arm runs and L1-arm runs so the H4 comparison is fair.
- **Seed-level pairing**: same seed per cell across arms. For (b)
  HyDE at temperature=0, seed only affects Ollama batching jitter;
  for (c) multi_query at temperature=0.2, seed affects the
  LLM's reformulation sampling and is the dominant variance
  source.
- **Query order**: randomized once per seed; same order across
  arms in a given seed.
- **Hybrid weights frozen**: existing dense/BM25 weights NOT
  tuned per arm. Tuning is a separate EXP if needed.
- **Surface-protocol confound (F-036/F-037)**: explicitly out of
  scope. The rewriter LLM's output is consumed by an embedder
  (no prompt-surface effect on the embedder), not by a reasoning
  model. The single fixed rewriter prompt is acceptable; no
  per-query calibration needed. Noted here so future readers
  don't open this question.

### Contamination posture

Per the 2026-06-17 amendment (PaCoST-style probe, n ≥ 100
stratified): **probe is in scope** because:

- The lab-self KB shares the same exposure profile EXP-051's H1
  flagged (the kimi-k2.6 / qwen3 family have likely seen large
  fractions of the lab-self corpus's underlying source docs).
- The rewriter LLM (`kimi-k2.6-cloud`) has explicitly seen Mathlib4 +
  most public technical documentation, which raises a **new**
  reverse-contamination risk on top of EXP-051's: the rewriter
  could leak gold-chunk vocabulary into a HyDE answer in a way
  that wouldn't happen on a held-out unseen corpus.
- The headline H1/H2/H3 results will be claimed at importance 6-7
  if ADR-047 lands. Importance > 5 requires the paired probe.

Probe design (separate from the main eval, runs at dispatch
gate):

- **Probe corpus**: paired orig/perturbed twin of each
  `lab-self-queries-v0.1` query — perturbation = entity-rename
  inside the query body + non-meaning-altering paraphrase, gold
  chunk unchanged. Reuses the
  `scripts/lab_self_queries_perturbed_twin.py` generator that
  exists per F-035 + EXP-051. **No new generator needed for
  EXP-057.**
- **n**: 100 paired pairs, stratified by query type (25 per type
  × 4 types). Same stratification EXP-051 uses.
- **Pass criterion (baseline arm)**: |Δ(orig − perturbed)| ≤
  **0.05 absolute** on recall@10 for arm (a) `raw_query`. Shared
  pass with EXP-051's contamination probe — if EXP-051's probe
  passes, EXP-057's baseline-arm probe is already certified.
- **Pass criterion (rewriter arms)**: the **shift in
  |Δ(orig − perturbed)|** between arm (a) and each of arms
  (b)/(c)/(d) is ≤ **0.03 absolute**. Catches the
  reverse-contamination risk: if the rewriter is amplifying
  surface-form match on memorized corpus, the perturbed-twin
  recall would drop disproportionately on the rewritten arms.
- **If reverse-contamination is detected**: halt; ADR-047's H1
  result is reported with an importance cap of ≤ 5 and an
  explicit "rewriter-mediated contamination" caveat in the
  finding writeup.

## Reproduction

```bash
# 0. EXP-051 must have landed first — verify the contextual
#    lab-self build is on disk and its manifest matches the
#    EXP-051 result-report's pinned digest.
lab rag verify-kb --kb-dir ~/db/kb/lab-self-contextual \
  --against docs/exp/EXP-051-contextual-retrieval-quality.md

# 1. Register the plan (this file).
lab exp register docs/exp/EXP-057-query-rewriting-quality.md

# 2. Verify rewriter model digests pre-sweep:
lab rag verify-digests --rewriter kimi-k2.6-cloud --rewriter qwen3:8b

# 3. Run the contamination probe on arm (a) for the primary
#    suite (re-using EXP-051's twin script + cache):
python scripts/lab_self_queries_perturbed_twin.py --n 100 \
  --stratify-by query_type --out docs/exp/_data/exp057-contam-probe.jsonl

# 4. Dispatch the main sweep (via lab-dispatch — refuses without
#    Container spec + labjobs wiring per ADR-039 + global CLAUDE.md):
~/scripts/lab-dispatch scripts/exp057_query_rewriting.py \
  --suite lab-self-queries-v0.1 \
  --arms a,b,c,d,a_prime,b_prime,c_prime,d_prime \
  --seeds 8 \
  --rewriter-tier L2 \
  --kb-naive  ~/db/kb/lab-self \
  --kb-ctx    ~/db/kb/lab-self-contextual

# 5. H4 sub-sample on L1:
~/scripts/lab-dispatch scripts/exp057_query_rewriting.py \
  --suite lab-self-queries-v0.1 \
  --arms b,c,d \
  --seeds 4 \
  --n-queries 100 \
  --rewriter-tier L1 \
  --kb-naive ~/db/kb/lab-self \
  --out-suffix h4-l1

# 6. Analysis: paired-bootstrap CIs per arm + stacking residual
#    (observed vs additive prediction for H2):
python scripts/exp057_analyze.py \
  --in mlflow-runs/exp057-* \
  --out docs/exp/_results/exp057-readout.md
```

## What this experiment proves / does not prove

**Proves (if H1 + H5 + H6 + H7 confirm and H3 picks a mode)**:

- A drop-in query-side rewriter improves recall@10 on a lab-managed
  KB without an index rebuild.
- ADR-047's deployable-gate hypothesis (H8) — the rewriter is
  fit for default-on shipment with the H1-winning mode.

**Proves (if H2 also confirms)**:

- Query-side and doc-side enrichments are nearly independent
  failure-mode interventions; pay for both when the KB justifies
  the index rebuild, pay only for query-side when it doesn't.

**Does NOT prove**:

- That the lift generalizes to **other KBs** (Mathlib4, future
  KBs). Generalization is a separate EXP if and when ADR-047 is
  rolled out beyond lab-self.
- That the **agentic / self-querying** alternative
  (LangGraph / SubQuestionQueryEngine) wouldn't do better; that's
  ADR-047's alternative E, parked for a later ADR.
- That the **trained-rewriter** alternative (Self-RAG, CRAG)
  wouldn't do better; that's ADR-047's alternative D, parked
  pending plateau evidence from EXP-057.
- Anything about downstream **answer quality** — recall@10 is a
  retrieval metric, not an end-task one. The end-task lift is
  measured in whichever downstream EXP consumes the retriever
  next (likely EXP-053 research-assistant MVP or a follow-up
  prover EXP).

## Status

`planned` (pre-registered this commit). **Dispatch gated on**:

1. EXP-051 landing the contextual lab-self build (arms a′-d′ need it).
2. The contamination probe (step 3 of Reproduction) passing on arm (a).
3. Rewriter model digests verified (step 2 of Reproduction).

If any of the three gates fail, EXP-057 either halts or runs in a
restricted arm set with the unmet gate noted in the readout.

## Amendment 2026-07-16 — CF-03 analysis leg landed (compute leg still gated)

The §Reproduction step 6 analysis script **`scripts/exp057_analyze.py` is now
landed and offline-verified** (Context Fabric CF-03). It is a **pure offline
analyzer** — no model, no GPU, dispatches nothing. It reads whatever the sweep
(`scripts/exp057_query_rewriting.py`) already recorded (an ExpRun `trace-*.jsonl`
or the driver's final payload JSON) and re-derives the per-arm / per-hypothesis
readout: per-arm mean recall@10, paired-bootstrap 95% CIs on each rewrite arm's
lift over arm (a) (the H1 ≥5pp / H3 ≥3pp gates, ADR-004 method mirrored from the
driver, B=5000), the per-stratum H6 check, the per-arm rewrite-failure rate, and
retrieval fan-out; latency/cost columns are shown only if the sweep recorded them
(else `not recorded` — no value is imputed). Against the empty state it prints
`no EXP-057 run recorded yet` and exits 0, so a scheduler can call it as a
readiness probe.

**Still gated on compute (unchanged):** the H1/H2/H3/H5/H6/H7 verdicts require the
GPU run itself (dispatch gates 1-3 above). No rewrite mode is certified until this
run passes — until then `lab.rag.query_rewrite.make_rewriter` hard-disables every
non-`raw` mode and `lab.agent.tools.kb_query`'s `multi_query` opt-in is refused
(Context Fabric CF-04). The exact dispatch handoff is
`analysis/layers-to-shipped-2026-07-16/compute-cert-dispatch.md`.
