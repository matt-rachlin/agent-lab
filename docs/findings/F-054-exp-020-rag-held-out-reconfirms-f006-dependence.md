---
doc_id: f-054-exp-020-rag-held-out-reconfirms-f006-dependence
title: "F-054: EXP-020 held-out RAG re-eval — F-006's local-first kb_query-dependence RE-CONFIRMED on a disjoint held-out suite (delta_local-delta_cloud +0.649 vs +0.483), cohort with-kb effect-size corrected 0.760->0.619 (cloud-regression only, NOT contamination), contamination probe NEGATIVE. Verdict PARTIAL (H1-pending)."
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-11'
last_updated: '2026-07-11'
last_verified: '2026-07-11'
trust_level: raw
importance: 7
tags:
- lab
- finding
- rag
- held-out
- contamination-probe
- local-first
- adr-008
- adr-035
- exp-020
- f-006
depends_on:
- kind: doc
  target: exp-020-rag-held-out
- kind: doc
  target: f-006-rag-hybrid-wins-locals-need-kb
- kind: doc
  target: exp-003b
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: f-032-exp-030-v4-postmortem
- kind: code
  target: conf/sweep/rag-held-out-v0.1.yaml
- kind: code
  target: analysis/EXP-020-rag-held-out/summary.md
- kind: code
  target: analysis/EXP-020-rag-held-out/per-cell.csv
contamination_check:
  suite: pbs-agent-rag-held-v0.1
  model: qwen3-4b-ft-toolcall-q4-latest
  strategy: disjoint-held-out-slug surrogate (within-model v0.1->held-out delta NOT evaluable — the ft model has no v0.1 RAG eval leg; >30pp KILL uncomputable)
  n: 96
  drop: not-evaluable; surrogate NEGATIVE (ft held-out with-kb 0.781, 2nd-highest of 7, above cohort v0.1 mean 0.760; without-kb 0.000)
  ci_lower: 0.698
  seed: 8
---

> ⚠️ **DO-NOT-CITE (pre-0ff9790 retrieval path)** — retrieval numbers in this document predate the lancedb 10-row BM25 fix (commit `0ff9790`, 2026-07-14); the BM25/sparse half of `hybrid_query` scored against ≤10 rows. The held-out re-confirmation effect-size magnitude is tainted (pre-fix hybrid path). The contamination probe (NEGATIVE) is independent of the BM25 bug and stands. Disposition ledger: [`analysis/retrieval-evidence-audit-2026-07-16.md`](../../analysis/retrieval-evidence-audit-2026-07-16.md).


# F-054: EXP-020 held-out RAG re-eval — the F-006 local-first dependence claim survives a disjoint held-out suite; cohort effect-size corrected downward, NOT contamination

trust_level: raw (single sweep, 1344/1344 cells; reproducible from `per-cell.csv` but not independently re-run — ADR-008)

Date: 2026-07-11
Source: EXP-020 / RAG-HELD-OUT-001 (pre-registered audit-P4.5 held-out re-eval), full sweep of record — experiment_id 135 (db `lab`), pueue task 49, completed 2026-07-08 22:31 EDT, 1344/1344 cells `done`, 0 errors.

## TL;DR

The 2026-06-15 audit (A4 row 3) flagged that F-006's RAG suite
(`pbs-agent-rag-v0.1`) shares slugs with the SFT mix behind
`qwen3-4b-ft-toolcall` — so F-006's "hybrid wins / locals depend on
`kb_query`" claim could be a slug-memorization artefact. EXP-020 re-ran the
comparison on `pbs-agent-rag-held-v0.1`, a 12-task **held-out** suite with
provably-disjoint bash-topic slugs (12 tasks × 7 models × with/without-kb ×
N=8 = 1344 cells).

**The load-bearing result: F-006's local-first `kb_query`-dependence claim
is RE-CONFIRMED — and is SHARPER — on the disjoint held-out slugs.**
delta_local − delta_cloud = **+0.649** on held-out vs F-006's **+0.483** on
v0.1. Every local model gains from `kb_query` (ft +0.781, qwen3-14b +0.750,
llama3.1 +0.146, gemma4 +0.104; all CIs exclude 0); every cloud model is
*hurt* by it (glm −0.177, gpt-oss-120b −0.208, gpt-oss-20b −0.219; all CIs
exclude 0). Because the held-out slugs are disjoint from the SFT mix, this
**rules out the audit-A4 slug-memorization concern for the dependence
finding**.

The overall verdict is **PARTIAL (H1-pending)**: H1 (the hybrid-alpha matrix)
is **not computable on the agent path** — `alpha`/`fusion` are per-call tool
arguments the model chooses, not sweepable env/config knobs (pre-dispatch
amendment 2026-07-08). This finding therefore makes **no** hybrid-beats-endpoints
claim; that headline of F-006 (EXP-003a recall@5) is untouched here.

Two things move relative to F-006:

1. **The cohort-absolute with-kb effect-size is corrected downward,
   0.760 → 0.619** (H2 FAIL as-gated, −14.1pp, v0.1 outside the held-out CI).
   But the drop lives **entirely** in the two never-fine-tuned cloud gpt-oss
   models regressing on harder held-out topics (gpt-oss-120b −0.708,
   gpt-oss-20b −0.417); every local model *improved*. This is **NOT
   contamination** — the pre-reg's "held-out lower ⇒ v0.1 was SFT-inflated"
   reading is mis-specified for this all-stock cohort.
2. **The H3 invocation-rate sub-reading is REFUTED**: cloud calls `kb_query`
   MORE than locals (2.90 vs 1.71 mean calls/cell), the opposite of an F-006
   §3 secondary reading. The *dependence* reading (locals need the tool to
   score) is what re-confirmed; "locals call it more often" did not.

**Contamination probe: NEGATIVE (surrogate).** The pre-registered >30pp
v0.1→held-out KILL is **not evaluable** — the ft model was never run on
`pbs-agent-rag-v0.1`, so there is no v0.1 leg to difference. Best-available
surrogate is contamination-negative: ft held-out with-kb pass@1 = **0.781**
CI95 [0.698, 0.865], the 2nd-highest of 7 models (behind qwen3-14b 0.917) and
above the F-006 cohort v0.1 mean; a memorization-inflated model would *drop* on
disjoint slugs, not sit near the top. ft without-kb = 0.000 (full `kb_query`
dependence, like the other locals) — genuine retrieval, not slug memory.

## Source & method

- **Source EXP**: `docs/exp/EXP-020-rag-held-out.md` — Results "2026-07-08"
  + the pre-dispatch amendment "2026-07-08 — H1 not computable as written".
- **Sweep**: `RAG-HELD-OUT-001`, experiment_id 135 (db `lab`), pueue task 49.
  1344/1344 cells `done`, 0 errors. Config `conf/sweep/rag-held-out-v0.1.yaml`
  (EXP-003b two-config shape: with-kb hybrid-default vs without-kb).
- **Design**: 12 held-out tasks × 7 models × 2 configs × N=8 seeds = 1344
  cells. Bootstrap 95% CIs (1000×) per ADR-004.
- **Metric**: pass@1 = `end_state == 1.0` (binary programmatic scorer). Read
  from cell-level `agent_logs` end_state, **NOT** the scoreboard mirror
  (`eval_results` empty this run — F-032 operational-gap lesson).
- **Cohort (ADR-035 tiers)**: **local** — `qwen3-14b-q4`, `llama3.1-8b-q4`,
  `gemma4-12b`, `qwen3-4b-ft-toolcall-q4-latest`; **cloud** — `glm-5.1-cloud`,
  `gpt-oss-20b-cloud`, `gpt-oss-120b-cloud`. The dependence claim is a
  local-vs-cloud contrast; effect-size and deployability read per tier, not
  as a single blended number.
- **Contamination probe (pre-registered)**: `qwen3-4b-ft-toolcall` is the one
  SFT-exposed model; its within-model v0.1→held-out delta was the designated
  probe. See Gates below and the `contamination_check` frontmatter block.

## Gates & verdicts (run of record, 1344 cells)

| H | Gate | Result | Verdict |
|---|---|---|---|
| H1 replication (hybrid ≥ endpoints by ≥0.10) | alpha matrix on held-out | **not computable on agent path** — `alpha`/`fusion` are per-call tool args, not sweepable (amendment 2026-07-08) | **PENDING** |
| H2 no-contamination-boost (held-out with-kb within CI of v0.1 0.760; no >10pp drop) | ≤10pp | held-out cohort with-kb **0.619** CI95 [0.575, 0.663] vs v0.1 0.760 = **−14.1pp**, v0.1 outside CI | **FAIL as-gated** (mis-specified — see below) |
| H3 dependence (delta_local − delta_cloud ≥ 0.10) | ≥0.10 | **+0.649** (vs F-006 +0.483) | **CONFIRMED & sharper** |
| H3 invocation-rate sub-reading (locals call `kb_query` ≥ cloud) | — | REFUTED — cloud 2.90 vs local 1.71 calls/cell | **REFUTED** |
| Contamination KILL (ft >30pp v0.1→held-out drop) | <30pp | **not evaluable** (no v0.1 leg); surrogate contamination-NEGATIVE (ft with-kb 0.781, 2nd-highest; without-kb 0.000) | **KILL did not fire** |

**Overall: PARTIAL (H1-pending).** CONFIRMED requires H1 ∧ H2 ∧ H3; H1 is
uncomputable and H2 fails as-gated, so PARTIAL is the ceiling this dispatch can
reach.

## Headline numbers (per-model, paired with-kb − without-kb, from `per-cell.csv`)

| model | tier | with-kb | without-kb | delta | note |
|---|---|---|---|---|---|
| qwen3-14b-q4 | local | 0.917 | 0.167 | **+0.750** | largest local gain |
| qwen3-4b-ft-toolcall | local (SFT) | 0.781 | 0.000 | **+0.781** | contamination-probe surrogate |
| llama3.1-8b-q4 | local | 0.740 | 0.594 | +0.146 | CI excludes 0 |
| gemma4-12b | local | 0.417 | 0.312 | +0.104 | CI excludes 0 |
| glm-5.1-cloud | cloud | 0.812 | 0.990 | **−0.177** | `kb_query` HURTS |
| gpt-oss-120b-cloud | cloud | 0.292 | 0.500 | **−0.208** | `kb_query` HURTS |
| gpt-oss-20b-cloud | cloud | 0.333 | 0.552 | **−0.219** | `kb_query` HURTS |

- **delta_local (mean +0.445) − delta_cloud (mean −0.201) = +0.646** at the
  model-mean level; the pre-registered pooled computation gives **+0.649** vs
  F-006's +0.483. The dependence signal is not just replicated but stronger on
  the harder held-out topics.
- **Cohort with-kb pass@1 = 0.619** (bootstrap over cells; simple mean of the
  seven model-means is 0.613) vs F-006's v0.1 0.760. The −14.1pp gap is carried
  by the two cloud gpt-oss models alone; excluding them, the locals' with-kb
  scores are flat-to-up vs v0.1.

## Relationship to prior findings

- **Amends F-006 (importance 8).** F-006's *core* local-first claim ("locals
  depend on `kb_query` more than cloud", EXP-003b H1) is **re-confirmed on a
  disjoint held-out split**, which retires the audit-A4 slug-memorization
  concern *for the dependence finding specifically*. Two corrections attach:
  (i) the cohort-absolute with-kb effect-size drops 0.760 → 0.619 (cloud
  gpt-oss regression only); (ii) F-006's "hybrid beats endpoints" headline
  (EXP-003a recall@5) is **not** re-tested here (H1-pending) and stands on its
  own evidence. An Amendment on F-006 should record (i) + the held-out
  evidence link; this finding does **not** withdraw or weaken F-006's shipped
  `alpha=0.75, k=5` default.
- **The "Illusion of Progress" failure mode (arXiv 2504.01382) applies to the
  discarded judge signal.** The `trajectory_judge` was non-discriminating in the
  raw analysis (pass=1.0 on 669/671 cells, 38.9% disagreement vs end_state) — a
  textbook non-discriminating-judge red flag.
  The headline uses **programmatic `end_state` only**. Note: the EXP-020
  post-fix note (2026-07-10, commit 27339b5) since root-caused that
  non-discrimination as a **parser-clamp bug**, not a judge-model property; the
  pre-fix judge scores are invalidated/unrecoverable and were already excluded
  from every load-bearing number here.
- **F-032 operational gaps recur**: `eval_results` empty and `cost_usd` NULL on
  all 1344 cells. The scoreboard mirror would falsely read incomplete/fail;
  cell-level `end_state` refutes that. Spend is unrecoverable for this run.

## Evidence links

- **EXP pre-reg + results**: `docs/exp/EXP-020-rag-held-out.md` (Results
  2026-07-08; amendments 2026-07-08; post-fix note 2026-07-10).
- **Sweep**: `RAG-HELD-OUT-001`, experiment_id 135 (db `lab`), pueue task 49.
- **Analysis**: `analysis/EXP-020-rag-held-out/summary.md`,
  `analysis/EXP-020-rag-held-out/per-cell.csv` (1344 rows — the reproducible
  source of every number in this finding).
- **Config**: `conf/sweep/rag-held-out-v0.1.yaml`.
- **Held-out suite**: `pbs-agent-rag-held-v0.1` (12 tasks, disjoint-slug).
- **Baseline finding**: `docs/findings/F-006-rag-hybrid-wins-locals-need-kb.md`
  (EXP-003a/003b).
- **Load-bearing claims** recorded via EXP-030b finding-draft-claim trigger
  (2026-07-11): traces `ep4-20260711T190739Z-d84f` (dependence re-confirmed),
  `-0ee9` (effect-size correction / cloud-regression), `-b932` (contamination
  probe negative), `-9af6` (PARTIAL H1-pending verdict).

## Limitations & honest framing

- **`trust_level: raw`.** Single sweep, no independent re-run (ADR-008). The
  analysis is fully reproducible from `per-cell.csv`, which is the path to
  `validity_passed` once someone re-derives the gates from the CSV
  independently — but that has not happened, so `raw` stands.
- **No H1 claim.** The hybrid-beats-endpoints / alpha-matrix question is
  uncomputable on the agent path and is explicitly **not** made here. Anyone
  citing this finding for a "hybrid retrieval" conclusion is over-reading it.
- **Contamination KILL is not evaluable, only surrogate-negative.** The
  pre-registered within-model v0.1→held-out delta cannot be computed (the ft
  model has no v0.1 RAG leg). The negative read rests on the ft model's rank
  and the 0.000 without-kb floor, not on the designated metric. A clean
  resolution needs an ft run on `pbs-agent-rag-v0.1` (paired orig/held-out).
- **H2 FAIL is a mis-specification, not a substantive contamination signal.**
  The gate compares a blended 7-model cohort against a 5-model v0.1 cohort with
  different membership; the drop is entirely cloud-gpt-oss regression on harder
  topics. Per ADR-035 the corrected 0.619 is a *mixed-tier* cohort number and
  does not license any single-tier deployability claim.
- **Judge axis discarded** (illusion-of-progress non-discrimination, arXiv
  2504.01382 + parser-clamp bug). No judge-graded number
  is load-bearing; no verifier-stack (`lean_check`/`z3`/`sympy`/`hypothesis`)
  grading is involved, so no scoreboard math/symbolic/property tier applies.
- **Robustness**: the dependence re-confirmation (+0.649) and the cloud-only
  location of the H2 drop are robust to the caveats above — both read directly
  off programmatic `end_state` with CIs excluding 0.

## Recommendations

- **Amend F-006** (chain a separate Edit): re-confirm local-`kb_query`-dependence
  on held-out (+0.649), add the held-out evidence link, and record the
  corrected cohort-absolute with-kb effect-size (0.760 → 0.619, cloud-regression
  only). Do **not** drop F-006's shipped retrieval default or its EXP-003a
  hybrid claim.
- **Do NOT clear the audit-A4 tag wholesale.** The slug-memorization concern is
  retired for the *dependence* finding only; the hybrid-beats-endpoints headline
  was not re-tested (H1-pending).
- **Resolve H1** via the amendment's default: add per-cell retriever pinning
  (env knobs or per-cell tool-arg injection) then a 3-arm follow-up dispatch —
  or re-scope H1 to the EXP-003a retrieval-quality shape on held-out queries.
- **Open the two anomaly probes before any RAG deployability claim** (below).

## Followups (none committed yet)

- **F-006 Amendment** (dependence re-confirmed on held-out + corrected
  effect-size + evidence link).
- **EXP-020b / H1 resolution**: per-cell retriever pinning + 3-arm dispatch
  (hybrid / dense / sparse), the amendment's default.
- **Pre-registered probe: the cloud-`kb_query`-HURTS inversion** — all 3 cloud
  models score higher WITHOUT `kb_query` on held-out (CIs exclude 0). Root-cause
  (context-dilution? tool-call budget? retrieval noise on harder topics?) before
  any cloud-tier RAG deployability claim.
- **ft × v0.1 RAG run** to make the contamination KILL evaluable as pre-registered
  (paired orig/held-out delta), replacing the surrogate.
- **Judge re-score** of persisted trajectories with the fixed
  `run_judge(scale="one_to_five")` if judge quality on this suite ever becomes
  load-bearing (supersedes the original "non-discriminating judge" probe).

## Source artifacts

- EXP: `docs/exp/EXP-020-rag-held-out.md` (Results 2026-07-08; post-fix note 2026-07-10)
- Sweep: `RAG-HELD-OUT-001`, experiment_id 135 (db `lab`), pueue 49
- Analysis: `analysis/EXP-020-rag-held-out/{summary.md, per-cell.csv}` (1344 rows)
- Config: `conf/sweep/rag-held-out-v0.1.yaml`; suite `pbs-agent-rag-held-v0.1`
- Baseline: `docs/findings/F-006-rag-hybrid-wins-locals-need-kb.md`
- Claim traces: `ep4-20260711T190739Z-{d84f,0ee9,b932,9af6}`
