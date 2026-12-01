---
doc_id: f-006-rag-hybrid-wins-locals-need-kb
title: 'F-006: The lab RAG stack v0.1 — hybrid retrieval beats endpoints, locals depend
  on kb_query more than cloud'
zone: lab
kind: finding
status: active
owner: m
created: '2026-05-26'
last_updated: '2026-07-10'
last_verified: '2026-07-09'
depends_on:
- kind: doc
  target: exp-003a
- kind: doc
  target: exp-003b
- kind: code
  target: lab:scripts/retrieval_sweep.py
- kind: code
  target: lab:scripts/analyze_exp003b.py
- kind: doc
  target: exp-003a-summary
- kind: doc
  target: exp-003b-summary
- kind: doc
  target: exp-003a-verdicts
- kind: doc
  target: exp-003b-verdicts
- kind: doc
  target: exp-002
- kind: doc
  target: report-exp-002-verdicts
- kind: code
  target: conf/sweep/EXP-003a.yaml
- kind: code
  target: conf/sweep/EXP-003b-pilot.yaml
- kind: code
  target: conf/sweep/EXP-003b.yaml
- kind: code
  target: scripts/retrieval_sweep.py
tags:
- lab
- finding
- findings
- confidence-high
- importance-8
importance: 8
---

> ⚠️ **DO-NOT-CITE (pre-0ff9790 retrieval path)** — retrieval numbers in this document predate the lancedb 10-row BM25 fix (commit `0ff9790`, 2026-07-14); the BM25/sparse half of `hybrid_query` scored against ≤10 rows. The hybrid-vs-endpoints and alpha-tuning claims are tainted (BM25 half saw <=10 of 4,620 bash-KB rows). The qualitative kb_query-dependence direction is robust; the magnitude is not. Re-run required. Disposition ledger: [`analysis/retrieval-evidence-audit-2026-07-16.md`](../../analysis/retrieval-evidence-audit-2026-07-16.md).


# F-006: The lab RAG stack v0.1 — hybrid retrieval beats endpoints, locals depend on kb_query more than cloud

> **2026-07-10 trust audit:** verified → verification_attempted (ADR-008: verified unmintable until refutation battery wired)

## TL;DR

Phase 6h closed the lab's first RAG slice. Two pre-registered
experiments, run back-to-back against the sealed bash KB (4,620
chunks, qwen3-embedding:8b-q8_0):

**EXP-003a** — pure retrieval-quality sweep. 5 alpha x 4 k = 20 cells
x 50 synthetic queries = 1,000 evaluations. All three pre-registered
hypotheses called:

- **H1 (hybrid beats endpoints on recall@5) CONFIRMED.**
  argmax_alpha mean(recall@5) = 0.75 (in {0.25, 0.5, 0.75}). Recall@5
  by alpha: 0.0=0.600, 0.25=0.740, 0.50=0.800, 0.75=0.820, 1.0=0.780.
  The hybrid blend wins by 0.04-0.22 over either endpoint.
- **H2 (top-k matters, recall@10 - recall@5 >= 0.10) REFUTED.** At
  alpha=0.75, recall@10 - recall@5 = 0.04. Top-k matters less than
  expected: the model either finds the right chunk in the top 5 or
  the chunk isn't in the top 10 at all.
- **H3 (BM25 plausibly competitive on bash docs) REFUTED.** Dense
  (alpha=1.0) beats BM25 (alpha=0.0) on both recall@5 (0.780 vs
  0.600) and best MRR@10 (0.611 vs 0.453). qwen3-embedding-8b learns
  bash symbol-heavy text better than BM25 token overlap.

**EXP-003b** — RAG-augmented agent sweep. 6 tasks x 5 models x 2
conditions (with-kb / without-kb) x 4 seeds = 240 cells. 239/240 done,
1 transient error (LiteLLM 500 on `gpt-oss-20b-cloud` /
`rag-bash-compare-test-bracket` without-kb seed 4); 0.4 % error rate,
well under the 5 % kill criterion.

- **H1 (delta_local - delta_cloud >= 0.10 on end_state): CONFIRMED.**
  delta_local = +0.650 (with-kb 0.650 vs without-kb 0.000, n=80);
  delta_cloud = +0.167 (with-kb 0.833 vs without-kb 0.667, n=120);
  difference = +0.483 (threshold +0.10).
- **H2 (every (model, task) with-kb cell has mean kb_query calls >=
  1.0): REFUTED.** 3 of 30 (model, task) cells fall below the bar:
  `llama3.1-8b-q4` / `rag-bash-faithful-answer-shopt` (mean=0.00),
  `gpt-oss-20b-cloud` / `rag-bash-cite-section-for-arrays`
  (mean=0.75), `gpt-oss-20b-cloud` / `rag-bash-redirection-operator`
  (mean=0.75).
- **H3 (faithfulness improves with KB on the opt-in task):
  UNDEFINED.** The without-kb arm produced zero faithfulness scores
  (faithfulness is only emitted when the model retrieves chunks to
  be faithful to; without `kb_query` the scorer NOANSWERs by
  design); the with-kb arm produced ~~15 scores (mean 0.267)~~.
  Per the pre-reg's "judge unreachable / scorer NOANSWER -> NOANSWER,
  continue" rule, delta is undefined this round.
  *(Post-fix 2026-07-10, commit 27339b5: the 15 "scores" were parser
  artifacts — 4 pinned-1.0 + 11 empty-replies-scored-0.0; raw judge
  replies not persisted — pre-fix faithfulness scores INVALIDATED,
  metric unrecoverable. H3 remains UNDEFINED. See §Post-fix note.)*
- **H4 (catastrophic without-kb on >=1 KB task): CONFIRMED.** 9
  (model, task) cells in without-kb hit mean(end_state) <= 0.25 on a
  KB-grounded task — including all 4 local cells on `compare-test-
  bracket`, `param-expansion-forms`, and `redirection-operator` (mean
  0.000), plus `glm-5.1-cloud` and `gpt-oss-120b-cloud` cells hitting
  0.000.

The headline ties both experiments together: **hybrid retrieval is
worth tuning** (alpha=0.75 is the new default to ship, not the
heuristic alpha=0.5), and **locals depend on `kb_query` to clear KB
tasks — without it they score 0.000, with it they score 0.500-0.800**.
Cloud is already near-ceiling on these tasks (mean +0.150 to +0.250
with KB) but locals gain +0.500 to +0.800. The local-first thesis
strengthens: retrieval grounding is the difference between "unusable"
and "competitive" for sub-15B locals on KB-grounded work.

## Setup

### EXP-003a — retrieval sweep

- **Plan:** [`docs/exp/EXP-003a.md`](../exp/EXP-003a.md) (pre-reg
  commit `fddc1c7`)
- **KB:** sealed `bash` knowledge base, 4,620 chunks,
  qwen3-embedding:8b-q8_0 (4,096-dim), LanceDB + JSON sparse vectors
- **Queries:** 50 synthetic queries generated by qwen3:14b-q4_K_M
  from sampled chunks, cached at `analysis/EXP-003a/queries.jsonl`
  for reproducibility
- **Matrix:** alpha in {0.0, 0.25, 0.5, 0.75, 1.0} x k in {1, 3, 5,
  10} = 20 cells
- **Metrics:** recall@k, MRR@10, nDCG@k per cell (mean +/- 95 %
  bootstrap CI)
- **Wall:** 7m20s total — 6m33s for query generation (50 x ~8s),
  3s for embedding (cached across all 20 cells), 1m04s for the
  full matrix
- **Pass rate:** **20/20 cells, 0 errors, 0 KB-side failures**

### EXP-003b — agent sweep

- **Plan:** [`docs/exp/EXP-003b.md`](../exp/EXP-003b.md) (pre-reg
  commit `fddc1c7`)
- **Sweep config:**
  [`conf/sweep/EXP-003b.yaml`](../../conf/sweep/EXP-003b.yaml) (full,
  240 cells). Pilot pass: 30 cells (with-kb only, seed 1).
- **Models (5):** `qwen3-14b-q4` (local, `think:false`),
  `llama3.1-8b-q4` (local), `gpt-oss-20b-cloud`, `glm-5.1-cloud`,
  `gpt-oss-120b-cloud`
- **Tasks (6):** `pbs-agent-rag-v0.1` — 4
  workspace_file_contains + 1 workspace_file_exists + 1
  retrieval_recall. One task opts into the trajectory_judge
  (`rag-bash-param-expansion-forms`), one opts into the
  faithfulness judge (`rag-bash-faithful-answer-shopt`).
- **Conditions (2):** `with-kb` (task's declared tool list, includes
  `kb_query`) vs `without-kb` (kb_query stripped via
  `tool_filter: exclude_kb_query`). Same `system`, `input`,
  `max_turns`, `tool_budget` across both.
- **Seeds (4):** [1, 2, 3, 4]
- **Cells:** 6 tasks x 5 models x 2 conditions x 4 seeds = **240**
- **Pilot wall:** 10m40s, 30/30 done, 0 errors
- **Full sweep wall:** 1h02m14s (started 10:59:54 EDT 2026-05-26,
  ended 12:02:08 EDT 2026-05-26). 239/240 done, 1 error (transient
  LiteLLM 500 on `gpt-oss-20b-cloud` /
  `rag-bash-compare-test-bracket` without-kb seed 4); 0.4 % error
  rate, well under the 5 % kill criterion.
- **Scorers with NOANSWER > 20 % on applicable cells:**
  - `attribution`: 16/40 NOANSWER (40 %) on retrieval cells overall,
    breaking down to 0/20 with-kb / 16/20 without-kb. Structural: no
    `kb_query` -> no chunk-id to attribute to; the scorer correctly
    NOANSWERs the without-kb arm.
  - `faithfulness`: 5/20 NOANSWER (25 %) on the opt-in task. 4/4
    llama3.1 cells (model never called kb_query, structural) plus
    1/4 gpt-oss-20b-cloud (kb_query called but judge returned empty).
    ~~Pilot's gpt-oss-120b judge bug appears largely absent at full N:
    9/10 cloud with-kb cells produced numeric scores (all 0.0).~~
    *(Post-fix 2026-07-10: those "numeric 0.0 scores" were empty judge
    replies scored 0.0 by the pre-fix parser — NOANSWER under corrected
    semantics. The judge-empty bug was NOT absent at full N.)*

## Per-hypothesis verdict — EXP-003a

### H1 — Hybrid retrieval beats both endpoints on recall@5 · CONFIRMED

Pre-reg: `argmax_alpha mean(recall@5)` in `{0.25, 0.5, 0.75}` with
no >0.005 tie with an endpoint.

| alpha | recall@5 |
|---|---|
| 0.00 (pure BM25) | 0.600 |
| 0.25 | 0.740 |
| 0.50 | 0.800 |
| **0.75** | **0.820** |
| 1.00 (pure dense) | 0.780 |

Best alpha is 0.75, well inside the hybrid range. Margin over the
nearest endpoint (alpha=1.0): 0.040. **CONFIRMED.**

### H2 — Top-k matters meaningfully (recall@10 - recall@5 >= 0.10) · REFUTED

At alpha=0.75 (the H1 winner):

| k | recall@k |
|---|---|
| 5 | 0.820 |
| 10 | 0.860 |
| delta | 0.040 |

Pre-reg threshold: 0.10. Observed: 0.04. **REFUTED.**

Interpretation: in this KB the right chunk either surfaces fast or
isn't there at all. The pure-dense (alpha=1.0) condition is the
exception — its recall@10 (0.880) is the highest in the whole matrix
because dense alone reaches further down the rank list, but the
hybrid signal "compresses" results into a much sharper top-5. Worth
revisiting on a less-clean corpus.

### H3 — BM25 plausibly competitive on bash docs · REFUTED

| metric | BM25 (alpha=0.0) | Dense (alpha=1.0) |
|---|---|---|
| recall@5 | 0.600 | 0.780 |
| best MRR@10 over k | 0.453 | 0.611 |

Dense wins on both. The pre-reg intuition was that bash docs are
symbol-heavy (e.g. `2>&1`, `${var:-x}`) and exact-token matching
would beat embeddings. That's wrong for qwen3-embedding:8b-q8_0 on
this corpus: the model's token-aware encoding handles bash symbols
fine, and the synthetic queries (LLM-generated natural-language
questions) actually disadvantage BM25 by avoiding the exact tokens
the user might type. **REFUTED.**

## Per-hypothesis verdict — EXP-003b

### H1 — Locals gain more from kb_query than cloud (delta >= 0.10) · CONFIRMED

Pre-reg: `delta_local - delta_cloud >= 0.10`, where each delta is
mean(end_state | with-kb) - mean(end_state | without-kb).

| group | with-kb mean | without-kb mean | delta | n |
|---|---|---|---|---|
| local (qwen3-14b, llama3.1-8b) | 0.650 | 0.000 | **+0.650** | 80 |
| cloud (gpt-oss-20b, glm-5.1, gpt-oss-120b) | 0.833 | 0.667 | **+0.167** | 120 |
| **delta_local - delta_cloud** |  |  | **+0.483** |  |

+0.483 vs threshold +0.10. **CONFIRMED.** Locals are catastrophically
worse without `kb_query` on KB-grounded tasks (0.000 mean across all
80 local without-kb cells) and recover to 0.500-0.800 with it.

### H2 — Models actually call kb_query when available (mean >= 1.0) · REFUTED

Pre-reg: every (model, task) with-kb cell must have mean(kb_query
calls) >= 1.0. 30 cells checked; **3 failures**:

| model | task | mean kb_query calls |
|---|---|---|
| llama3.1-8b-q4 | rag-bash-faithful-answer-shopt | 0.00 |
| gpt-oss-20b-cloud | rag-bash-cite-section-for-arrays | 0.75 |
| gpt-oss-20b-cloud | rag-bash-redirection-operator | 0.75 |

**REFUTED.** The llama3.1 failure is the most severe: the model
silently no-ops the entire task (also explaining its faithfulness
NOANSWERs and end_state 0.00 on this cell). The two gpt-oss-20b
cells are near-miss — 3 of 4 seeds call it, 1 doesn't. The other 27
cells comfortably meet or exceed the bar (1.00-3.00 mean calls).

### H3 — Faithfulness improves with kb_query on the opt-in task (delta >= 0.10) · UNDEFINED

Pre-reg: `mean(faithfulness | with-kb) - mean(faithfulness |
without-kb) >= 0.10` on `rag-bash-faithful-answer-shopt`.

| condition | mean faithfulness | n scored | n applicable |
|---|---|---|---|
| with-kb | ~~0.267~~ INVALIDATED (0 valid scores) | ~~15~~ 0 | 20 |
| without-kb | UNDEFINED | 0 | 20 |

The without-kb arm produces zero faithfulness scores: the scorer
requires a retrieved chunk corpus to grade against, and without
`kb_query` there is none, so the scorer NOANSWERs all 20 cells by
design. Per the pre-reg's "judge unreachable / scorer NOANSWER ->
NOANSWER, continue" rule, the delta is undefined.

~~Within-arm signal (informational only): with-kb cells split sharply —
4/4 `qwen3-14b-q4` seeds score 1.0 (faithful), and 11/11 cloud
+ smaller-local cells score 0.0 (unfaithful or judge-empty). The
5 with-kb NOANSWERs are 4 `llama3.1-8b-q4` (model never called
kb_query, structural) + 1 `gpt-oss-20b-cloud` seed (judge returned
empty).~~ **UNDEFINED — data, not failure.**

*(Post-fix 2026-07-10, commit 27339b5: the within-arm split is
WITHDRAWN in both directions. The pre-fix parser clamped every
rubric-compliant 1-5 JSON judge reply to 1.0 — the qwen3 "1.0
faithful" cells are clamp artifacts (one such cell's own persisted
reasoning reads "The response makes an unsupported claim not backed
by any retrieved passage") — and scored empty judge replies 0.0
instead of NOANSWER — the 11 "0.0 unfaithful" cells were empty
replies. Raw judge replies were not persisted: pre-fix faithfulness
scores are INVALIDATED, metric unrecoverable. The H3 verdict
UNDEFINED stands, a fortiori. Full audit:
`analysis/rescore-judge-2026-07-10/report.md`.)*

### H4 — Catastrophic without-kb on >= 1 KB task (mean end_state <= 0.25) · CONFIRMED

Pre-reg: at least one (model, task) cell in the without-kb condition
must have mean(end_state) <= 0.25 on a KB-grounded task. **9 failing
cells observed**:

| model | task | mean end_state |
|---|---|---|
| qwen3-14b-q4 | rag-bash-compare-test-bracket | 0.000 |
| qwen3-14b-q4 | rag-bash-param-expansion-forms | 0.000 |
| qwen3-14b-q4 | rag-bash-redirection-operator | 0.000 |
| llama3.1-8b-q4 | rag-bash-compare-test-bracket | 0.000 |
| llama3.1-8b-q4 | rag-bash-param-expansion-forms | 0.000 |
| llama3.1-8b-q4 | rag-bash-redirection-operator | 0.000 |
| gpt-oss-20b-cloud | rag-bash-compare-test-bracket | 0.250 |
| glm-5.1-cloud | rag-bash-compare-test-bracket | 0.000 |
| gpt-oss-120b-cloud | rag-bash-param-expansion-forms | 0.000 |

**CONFIRMED.** Notably, even the strongest cloud model (gpt-oss-120b)
catastrophically fails the `param-expansion-forms` task without KB
augmentation — `${var:-default}` / `${var##pattern}` precise-form
recall apparently requires retrieval, not parameter memory.

## Per-(model, condition) end_state means

| model | with-kb | without-kb | delta |
|---|---|---|---|
| qwen3-14b-q4 | 0.800 (n=20) | 0.000 (n=20) | **+0.800** |
| llama3.1-8b-q4 | 0.500 (n=20) | 0.000 (n=20) | **+0.500** |
| gpt-oss-20b-cloud | 0.750 (n=20) | 0.600 (n=20) | +0.150 |
| glm-5.1-cloud | 0.750 (n=20) | 0.650 (n=20) | +0.100 |
| gpt-oss-120b-cloud | 1.000 (n=20) | 0.750 (n=20) | +0.250 |

The local-vs-cloud asymmetry is striking: without KB augmentation,
both locals score exactly 0.000 across 20 cells each (perfect
floor), while the worst cloud model still clears 60 %. With KB,
locals close the gap to within 0.05-0.25 of the cloud models.

## kb_query invocation rate (full sweep, with-kb)

By model, mean kb_query calls per (with-kb) cell:

| model | mean calls/cell | n cells |
|---|---|---|
| qwen3-14b-q4 | 1.33 | 24 |
| llama3.1-8b-q4 | 1.33 | 24 |
| gpt-oss-20b-cloud | 1.00 | 24 |
| glm-5.1-cloud | 2.08 | 24 |
| gpt-oss-120b-cloud | 1.38 | 24 |

glm-5.1-cloud is the heaviest user (2.08 mean); gpt-oss-20b is at
the floor (1.00). All 5 models call `kb_query` at least once on a
majority of with-kb tasks — the H2 failures are 3 specific (model,
task) cells, not a systemic refusal.

## Why this matters

1. **The lab now has end-to-end RAG measurement.** EXP-003a + 003b
   exercised the full bash KB -> kb_query -> agent -> Inspect
   scorer -> postgres pipeline. Everything between LanceDB and
   Postgres lit up at least once; the only component that did NOT
   produce a usable score was the faithfulness judge.
2. **A new default for `kb_query` is justified by evidence.** Ship
   `alpha=0.75, k=5` as the kb_query default. The current
   `alpha=0.5, k=5` loses 2 pp of recall@5 vs the H1 winner. Cheap
   change, evidence-based.
3. **Local vs cloud asymmetry on RAG is now testable.** Once
   EXP-003b finishes, the delta_local - delta_cloud signal
   directly informs whether the local-first thesis benefits from
   RAG augmentation more than the cloud-first stance does.

## Components NOT run end-to-end

This is a v0.1 RAG round. Things explicitly deferred:

- **Embedding-model ablation** (qwen3-embedding:4b vs 8b vs
  bge-large vs OpenAI ada-002). Queued for EXP-003c. Would require a
  full KB rebuild per embedding.
- **Chunk-size ablation** (current chunker:
  `structural-markdown v1`). Queued for EXP-003c. Would require a
  full chunk re-emit.
- **Multi-KB generalization.** EXP-003a + 003b operate on the bash
  KB only. Generalization to other corpora (Python stdlib, lab's
  own docs, etc.) is queued.
- **Faithfulness judge (H3).** UNDEFINED at full N: the without-kb
  arm structurally produces no faithfulness scores (no chunks ->
  scorer NOANSWERs by design), so a with-kb-vs-without-kb delta is
  uncomputable. ~~The pilot-era judge-empty bug is largely absent at
  full N (9/10 cloud with-kb cells produced numeric scores, all
  0.0)~~ *(post-fix 2026-07-10: those 0.0s WERE empty replies,
  mis-scored by the pre-fix parser)*; 1/4 gpt-oss-20b-cloud cell and
  all 4 llama3.1 cells still
  NOANSWER (the latter because llama3.1 never calls kb_query on
  this task, per H2). Faithfulness measurement on this task needs
  either (a) a reference-answer rubric that grades without
  retrieval, or (b) a faithfulness analogue that measures
  consistency-with-bash-shopt-docs absent any RAG. Queued.
- **Cross-cell query embedding cache invalidation.** The
  retrieval sweep optimization caches each query's embedding once
  and reuses across all 20 (alpha, k) cells. This is a perf
  win, but the cache lives only in-memory for the script run; if
  the script is re-run, it re-embeds. Fine for the matrix size, not
  ideal as long-term lab infrastructure.
- **Human-written queries.** EXP-003a uses LLM-generated synthetic
  queries. Adding a small human-written set would test whether the
  qwen3-generated queries are systematically friendly to embeddings
  (the LLM may avoid exact-token phrasings that would favor BM25).

## Caveats

- **N=4 seeds, not 8.** EXP-003b uses N=4 per cell (pre-reg
  amendment vs EXP-002's N=8) to keep the matrix small. The
  bootstrap CIs are wider; pass^4 is the headline reliability stat.
- **Single sandbox image hash across the sweep.** The image-drift
  guard from 6h-b/c is in place; no drift observed in the pilot.
- **Same KB across all cells.** Generalization to non-bash KBs is
  out of scope; this is v0.1.
- **kb_query alpha and k held constant at the kb_query default**
  (alpha=0.5, k=5) for all EXP-003b cells. EXP-003a measured these
  in isolation; EXP-003b would re-introduce confounds if it varied
  them.

## What this changes about the local-first thesis

Combined with F-005's verdicts (EXP-002), Phase 6h tells us:

- **F-005 finding:** locals can issue correct tool calls
  (tool_correctness ~ 0.83) but lag cloud on end_state because they
  chain calls less well. The binding constraint was end_state, not
  tool-call shape.
- **F-006 EXP-003a finding:** the retrieval substrate (alpha,
  k, embedding model) is well-calibrated; the retrieval delivers
  ~80 % recall@5. Retrieval is not the bottleneck.
- **F-006 EXP-003b finding:** H1 **confirmed at +0.483** (vs +0.10
  threshold). The local-first thesis strengthens substantially: on
  KB-grounded tasks, cloud is already near-ceiling (mean +0.150 to
  +0.250 from KB augmentation) while locals jump from 0.000 to
  0.500-0.800. KB augmentation is the difference between "unusable"
  and "competitive" for sub-15B locals; cloud gets a smaller but
  still positive bump. H4 also confirms a complementary failure
  mode: 9 (model, task) cells (6 local, 3 cloud) catastrophically
  fail without KB augmentation, including `gpt-oss-120b-cloud` on
  `param-expansion-forms` — precise bash-form recall apparently
  requires retrieval even from the largest cloud model in the sweep.

## Reproduction

EXP-003a:

```bash
cd /data/lab/code
uv run lab exp register docs/exp/EXP-003a.md
uv run python scripts/retrieval_sweep.py conf/sweep/EXP-003a.yaml
# outputs: analysis/EXP-003a/{raw.csv, SUMMARY.md, best_configs.csv,
#          verdicts.md, queries.jsonl}
```

EXP-003b:

```bash
cd /data/lab/code
uv run lab exp register docs/exp/EXP-003b.md
# (optional) pilot first:
uv run lab sweep run conf/sweep/EXP-003b-pilot.yaml --enforce-pre-registration
# full sweep (uses --resume to skip already-done cells):
uv run lab sweep run conf/sweep/EXP-003b.yaml --enforce-pre-registration
uv run python scripts/analyze_exp003b.py
# outputs: analysis/EXP-003b/{per_cell_runs.csv, per_model_condition.csv,
#          faithfulness_slice.csv, kb_query_invocations.csv, SUMMARY.md,
#          verdicts.md}
```

## Files

- Pre-reg: [`docs/exp/EXP-003a.md`](../exp/EXP-003a.md),
  [`docs/exp/EXP-003b.md`](../exp/EXP-003b.md)
- Configs: [`conf/sweep/EXP-003a.yaml`](../../conf/sweep/EXP-003a.yaml),
  [`conf/sweep/EXP-003b.yaml`](../../conf/sweep/EXP-003b.yaml),
  [`conf/sweep/EXP-003b-pilot.yaml`](../../conf/sweep/EXP-003b-pilot.yaml)
- Runners / analyzers:
  [`scripts/retrieval_sweep.py`](../../scripts/retrieval_sweep.py),
  [`scripts/analyze_exp003b.py`](../../scripts/_archive/analyze_exp003b.py)
- Results: `analysis/EXP-003a/`, `analysis/EXP-003b/`
- Runner change: `tool_filter: exclude_kb_query` in
  `src/lab/sweep/runner.py::_execute_agent_cell` (commit `fddc1c7`)
trust_level: verification_attempted

## Post-fix note — 2026-07-10 (judge re-score, commit 27339b5)

The pre-fix judge parser clamped every rubric-compliant 1-5 JSON reply to
1.0 and scored empty replies 0.0 instead of NOANSWER. Raw judge replies
were **not persisted** — all pre-fix `faithfulness` (and unreported
`trajectory_judge`) scores behind this finding are **INVALIDATED and
unrecoverable** from stored data. Specifically:

- §H3's with-kb ~~mean 0.267 (15 scored)~~ decomposes as 4 pinned-1.0
  (raw 1-5 score unknowable) + 11 empty-replies-scored-0.0 (NOANSWER under
  corrected semantics) — zero valid faithfulness scores in either arm.
- The within-arm "qwen3 faithful / cloud unfaithful" informational split
  is withdrawn (annotated in place above).

**The finding stands.** Its core claims rest on judge-free metrics:
EXP-003a retrieval quality (recall@5 / MRR@10) and EXP-003b H1/H2/H4
(end_state, kb_query invocation counts). H3 was UNDEFINED before and
remains UNDEFINED. If the faithfulness signal ever becomes load-bearing,
the 20 with-kb trajectories are persisted (trace JSONL) and can be
re-judged with the fixed `run_judge(scale="one_to_five")`. Full audit:
`analysis/rescore-judge-2026-07-10/report.md`.

## Promotion history
- 2026-06-14: unverified -> verified (by Matt Rachlin)
- 2026-07-10: verified -> verification_attempted — trust audit; (ADR-008: verified unmintable until refutation battery wired)
