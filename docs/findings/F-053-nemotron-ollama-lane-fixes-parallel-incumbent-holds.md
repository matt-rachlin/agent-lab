---
doc_id: f-053-nemotron-ollama-lane-fixes-parallel-incumbent-holds
title: 'F-053: EXP-071 Arm A (BFCL v3 AST, N=8) — the Ollama renderer lane fixes
  nemotron-nano-9B-v2 parallel tool-calling: pooled parallel categories 0.8175
  [0.7775, 0.855] vs the llama-server lane''s exact 0.000 ceiling, lane delta
  +0.8175 [+0.78, +0.855] — a serving-LANE property, same weights (H2 DECISIVE
  PASS). But the local incumbent holds: qwen3-14b-q4 0.940 [0.924, 0.956] overall
  vs best-Nemotron 0.870 [0.846, 0.893], paired delta -0.070 [-0.099, -0.043]
  (H1 DID NOT PASS — formally inconclusive; plain reading: qwen stays the lab
  tool-calling default). Contamination probes clear both subject lanes
  (n=100 stratified). Caveat: the Ollama lane REGRESSES multiple 11.5 pp'
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-11'
last_updated: '2026-07-11'
last_verified: '2026-07-11'
trust_level: validity_passed
importance: 6
tags:
- lab
- finding
- bfcl
- tool-calling
- function-calling
- nemotron
- serving-lane
- hybrid-mamba
- contamination-probe
- l1-local
- exp-071
- adr-004
- adr-008
depends_on:
- kind: doc
  target: exp-071-nemotron-toolcall-battery
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: f-011-bfcl-v3-external-benchmark
- kind: code
  target: conf/sweep/exp-071-nemotron-toolcall-battery.yaml
- kind: code
  target: conf/sweep/exp-071-nemotron-agent-hard.yaml
- kind: code
  target: conf/serving/litellm-config.yaml
- kind: code
  target: scripts/bfcl_perturbed_twin.py
- kind: artifact
  target: analysis/EXP-071/summary.md
- kind: artifact
  target: analysis/EXP-071/analysis.json
- kind: artifact
  target: analysis/EXP-071/per-cell.csv
- kind: artifact
  target: analysis/contamination/bfcl-twin-nemotron-9b-ollama-n100.json
- kind: artifact
  target: analysis/contamination/bfcl-twin-nemotron-4b-official-n100.json
---

# F-053: the Ollama lane fixes Nemotron parallel tool-calling (H2 pass); the incumbent holds (H1 no-pass) — qwen3-14b-q4 stays the tool-calling default

trust_level: validity_passed — basis stated in §Trust below (ADR-008 ladder;
the verification battery is owed and named; NOT citable as `verified`).

Date: 2026-07-11
Source: EXP-071 Arm A (`EXP-071-BFCL`), pre-registered at commit `4247d2f`,
analyzed 2026-07-11 00:15 EDT immediately after pueue 160 completed.

## TL;DR

Two-sided result from one N=8 battery (5 models × 100 stratified BFCL v3 AST
tasks × 8 seeds = 4,000 cells, deterministic `bfcl_ast_match` v1.0, no LLM
judge anywhere):

1. **H2 DECISIVE PASS — the parallel-tool-call fix is a serving-LANE property,
   same weights.** `nemotron-nano-9b-v2-ollama` scores **0.8175 [0.7775,
   0.855]** pooled over parallel + parallel_multiple (50 tasks × 8 seeds),
   vs the llama-server `--jinja` lane's **exact 0.000** on both parallel
   categories, replicated at N=8. Paired lane delta **+0.8175 [+0.78,
   +0.855]**. Both H2 gate legs cleared with room (gate: pooled ≥0.60 /
   CI-lo ≥0.40; delta ≥+0.30 / CI-lo >0). The 12 transport-error cells are
   counted as FAIL in the primary number (0.843 excluding them — H2 passes
   either way). The prior single-seed signals replicate exactly:
   AB-NEMOTRON-NANO2-BFCL-001's 0.000 ceiling and SANITY-NEMOTRON-OLLAMA's
   ~0.8 parallel.
2. **H1 DID NOT PASS — the local incumbent holds.** `qwen3-14b-q4` overall
   **0.940 [0.924, 0.956]** vs best-Nemotron (`nemotron-nano-9b-v2-ollama`)
   **0.870 [0.846, 0.893]**; paired-by-(task, seed) delta **−0.070 [−0.099,
   −0.043]** — qwen reliably better by 7.0 pp (CI excludes 0). Formally
   **INCONCLUSIVE** per the pre-registered trichotomy: the refutation clause
   required the CI entirely below −0.05 and the CI-upper misses it by 0.7 pp.
   The plain reading: no Nemotron enters the scoreboard candidate slot from
   Arm A, and **qwen3-14b-q4 stays the lab's tool-calling default**.

**The lane fix is not free**: the Ollama renderer **regresses `multiple`
11.5 pp** (0.885 vs the llama-server lane's 1.000, same weights) — lane
choice trades categories, and the deployment pin must say so (see
Recommendations).

**Contamination probes PASS both subject lanes** (paired orig/perturbed,
n=100 stratified by category): 9B-ollama drop +3.0 pp, 4B-official −5.0 pp
(twin HIGHER) — neither near the 10 pp flag gate. No importance cap applies.

Bonus delivered regardless of the H1 outcome: the **first-ever BFCL number
for `nemotron-3-nano-4b-official`** — 0.711 overall, with a perfect 1.000 on
`multiple` (200/200) against 0.44/0.48 on the parallel categories.

## Source & method

- **Source EXP**: `docs/exp/EXP-071-nemotron-toolcall-battery.md`, pre-registered
  at commit `4247d2f` (ADR-004: commit = pre-registration). Sweep config
  `conf/sweep/exp-071-nemotron-toolcall-battery.yaml` (slug `EXP-071-BFCL`;
  the 100-task stratified slug list — 25/category via
  `stratified_per_category(per_category=25, seed=71)` — is frozen verbatim
  in the YAML).
- **Matrix as run**: 5 models × 100 tasks × 8 seeds = 4,000 cells; greedy-1024
  single_turn (temperature=0.0, top_p=1.0, max_tokens=1024 — comparable to
  EXP-005/SANITY, NOT to D5's max_tokens=4096). Decoding surfaces pinned per
  model per the pre-reg (Nemotron reasoning-ON, qwen `think: false` — ADR-041 /
  F-037 discipline: each model at its calibrated surface).
- **Drop ledger** (pre-authorized smoke-gate re-scope, 2026-07-10, recorded in
  the sweep YAML + the EXP doc; 8 → 5 models):
  - `nemotron-nano-9b-v2-q6-ollama` — runner crash ("unexpected EOF") on any
    tools-schema request, both substrates. H3 (hybrid-Mamba latency,
    exploratory) therefore **NOT EVALUABLE**.
  - `deepseek-r1-7b` — 0/4 parse at smoke (the pre-reg's named risk;
    pre-authorized drop).
  - `qwen3-4b-ft-toolcall-q4-latest` — 3/4 parse < 80% smoke floor,
    deterministic fail on `simple_395`; a regression vs FT-EVAL-BFCL-001-N8
    that is owed its own followup.
- **Convention**: pass@1 = mean over task×seed cells, 95% bootstrap CI
  (10,000 resamples, percentile, rng seed 71); pass^8 = fraction of tasks
  passing all 8 seeds; paired deltas paired by (task, seed). PRIMARY scoring
  counts the 12 transport-error cells as FAIL (the 500s are a lane property).
- **Evaluator**: `bfcl_ast_match` v1.0 — deterministic AST equality
  (Phase 17.5 vendored grader). No LLM judge, so no verifier-tool tier
  mapping applies (ADR-029/036/037/038 N/A).
- **Tier (ADR-035)**: a **`tier=local` (L1)** verdict end-to-end — the entire
  cohort is 12 GB-fitting local models on the Ollama / llama-swap lanes. One
  substrate exception, measured and negligible: 756 of the 4B-official's 800
  cells ran on a since-terminated RunPod 4090 (ollama pinned 0.30.7, same
  weights digest); the 44-cell local resume agrees exactly with the pod-era
  greedy outcome on 43/44 matched tasks (see Surprises §5). All other 4 lanes
  ran locally end-to-end.
- **Provenance**: pueue tasks 143 (killed 15:38 EDT 2026-07-10 for the RunPod
  loss; 1,732 cells persisted) + 160 (per-cell resume, 2,268 cells, Done
  00:11 EDT 2026-07-11). ExpRun incremental persistence worked as designed;
  container image hash stable (`cc1c365e19cb…`). Repo state during sweep:
  git_sha `4848ab6` (dirty tree flagged in manifests). MLflow experiment
  **134** (`EXP-071-BFCL`); per-cell run ids in
  `analysis/EXP-071/per-cell.csv` (`mlflow_run_id` column).

## Gates & verdicts (4,000 cells, N=8)

| H | Gate (pre-registered) | Result | Verdict |
|---|---|---|---|
| H1 | best-Nemotron ≥ 0.85 overall AND paired delta vs qwen3-14b-q4 CI-upper ≥ 0; refuted iff CI entirely < −0.05 | best = `nemotron-nano-9b-v2-ollama` 0.870 [0.846, 0.893] (floor met); paired delta **−0.070 [−0.099, −0.043]** (CI-upper < 0, but not entirely < −0.05) | **DID NOT PASS — formally INCONCLUSIVE**. Practically: qwen reliably better by 7.0 pp; the miss of "refuted" is by 0.7 pp of CI-upper |
| H2 | pooled parallel cats pass@1 ≥ 0.60 with CI-lo ≥ 0.40 AND lane delta vs llama-server ≥ +0.30 with CI-lo > 0 | pooled **0.8175 [0.7775, 0.855]** (0.843 excl. the 12 error cells); lane delta **+0.8175 [+0.78, +0.855]** (llama-server = 0.000 exactly, both parallel cats, N=8) | **PASS** |
| H3 | exploratory Q6-lane latency vs qwen3-14b-q4 | subject lane dropped at smoke (runner crash, both substrates) | **NOT EVALUABLE** |
| H4 | Arm B (`pbs-agent-hard-v0.1`) | staged on this readout; pre-authorized 9B-slot swap applies (see Recommendations) | **PENDING** |
| Contamination | flagged iff orig→perturbed drop > 10 pp with 95% CI excluding zero | 9B-ollama +3.0 pp; 4B-official −5.0 pp (twin higher) | **PASS both — no flag, no importance cap** |

## Headline numbers

Per-arm overall (pass@1 over 800 cells/model; bootstrap CI; pass^8):

| Model | N cells | Err | pass@1 | 95% CI | pass^8 | median lat (ms) |
|---|---|---|---|---|---|---|
| qwen3-14b-q4 (anchor) | 800 | 0 | **0.940** | [0.924, 0.956] | 0.940 | 6497 |
| gemma4-12b (anchor) | 800 | 0 | 0.915 | [0.895, 0.934] | 0.910 | 9849 |
| nemotron-nano-9b-v2-ollama | 800 | 12 | 0.870 | [0.846, 0.893] | 0.860 | 5083 |
| nemotron-3-nano-4b-official | 800 | 0 | 0.711 | [0.680, 0.741] | 0.710 | 1422 |
| nemotron-nano-9b-v2 (llama-server) | 800 | 0 | 0.489 | [0.454, 0.523] | 0.485¹ | 8976 |

¹ pass^8 over 99 tasks — `multiple_61` excluded for this model (seed-8 cell
`done` but no `eval_results` row; the single missing eval of the sweep).

H2 lane comparison — **same model, two serving lanes**:

| Category | Ollama lane | llama-server lane |
|---|---|---|
| simple | 0.960 | 0.960 |
| multiple | 0.885 | **1.000** |
| parallel | **0.835** | 0.000 |
| parallel_multiple | **0.800** | 0.000 |

Key paired deltas (A − B, paired by task×seed, all CIs exclude 0):

| A − B | Mean delta | 95% CI |
|---|---|---|
| nemotron-nano-9b-v2-ollama − qwen3-14b-q4 | −0.070 | [−0.099, −0.043] |
| gemma4-12b − qwen3-14b-q4 | −0.025 | [−0.048, −0.003] |
| nemotron-nano-9b-v2-ollama − nemotron-nano-9b-v2 (lane pair, overall) | +0.381 | [+0.342, +0.419] |
| nemotron-3-nano-4b-official − qwen3-14b-q4 | −0.229 | [−0.261, −0.196] |

Both anchors beat every Nemotron, and gemma4-12b is itself reliably below
qwen3-14b-q4 in-sweep. Full per-category and 10-way pairwise tables:
`analysis/EXP-071/summary.md` + `analysis/EXP-071/analysis.json`.

## Contamination probes (2026-06-17 amendment — both subject lanes PASS)

Paired orig/perturbed twins via `scripts/bfcl_perturbed_twin.py`
(function/argument-rename strategy), **n=100 stratified by category**
(25/category — meets the amendment's n≥100 floor), run after Arm A and
before this finding was drafted, per the pre-reg.

| field | 9B lane | 4B lane |
|---|---|---|
| suite | bfcl-v3-ast (perturbed twin) | bfcl-v3-ast (perturbed twin) |
| model | `nemotron-nano-9b-v2-ollama` | `nemotron-3-nano-4b-official` |
| strategy | paired orig/perturbed rename twins | paired orig/perturbed rename twins |
| n | 100 (25/category) | 100 (25/category) |
| orig → twin | 0.83 → 0.80 | 0.66 → 0.71 |
| drop | **+3.0 pp** | **−5.0 pp (twin HIGHER)** |
| drop 95% CI² | [−4.0, +10.0] pp | [−13.0, +2.0] pp |
| gate (>10 pp AND CI excl. 0) | **PASS — not flagged** | **PASS — not flagged** |
| artifact | `analysis/contamination/bfcl-twin-nemotron-9b-ollama-n100.json` | `analysis/contamination/bfcl-twin-nemotron-4b-official-n100.json` |

² The probe JSONs record point rates and per-row paired outcomes; the CIs
here were computed for this finding from those rows (paired orig−twin
bootstrap, 10,000 resamples, percentile, rng seed 71 — same convention as
the sweep analysis). Neither CI excludes zero and neither point drop is
near the 10 pp gate.

**Probe-list amendment (named deviation)**: the pre-reg declared the probe
pair as Q6 + 4B-official — the two lanes a deployment decision would pin at
pre-reg time. Q6 dropped at smoke, so the probe ran on
`nemotron-nano-9b-v2-ollama` (the lane that actually carries the H2 headline
and any deployment pin) + `nemotron-3-nano-4b-official`. This substitution
covers both lanes this finding makes claims about; the pre-reg's intent
(probe the headline Nemotron lanes) is met.

The incumbents' contamination posture is on record (F-019) and is cited,
not re-run, per the pre-reg.

## Surprises carried from the analysis (load-bearing ones)

1. **The Ollama renderer regresses `multiple` 11.5 pp** (0.885 vs the
   llama-server lane's 1.000, same weights). The lane fix trades categories:
   Ollama lane for parallel workloads, llama-server lane perfect on
   single-response multi-option selection. A deployment pin must carry this
   caveat (see Recommendations).
2. **12 deterministic-ish 500s on the H2 subject lane, confined to 2 parallel
   tasks**: `parallel_multiple_26` 500s on all 8 seeds, `parallel_167` on
   seeds 5-8 — all `nemotron-nano-9b-v2-ollama`, all "500 Internal Server
   Error" from the serving path. Same family as the Q6 "unexpected EOF on
   tools schema" smoke kill: **the Ollama-lane renderer crashes on specific
   schemas**. Counted as fails in the primary numbers (pooled parallel
   0.8175; 0.843 excluding them — H2 passes either way), and a live
   reliability caveat for any pin of this lane.
3. **First-ever BFCL number for `nemotron-3-nano-4b-official`: 0.711** —
   perfect 1.000 on `multiple` (200/200) yet 0.44/0.48 on the parallel
   categories, and `simple` (0.925) < `multiple`. Fastest model in the
   cohort (median 1,422 ms/cell, 7.4 ms/tok-out).
4. **pass^8 ≈ pass@1 for every model** — greedy-1024 at temp 0 is
   near-deterministic across seeds; per-task determinism was effectively
   total. Consistency check, not a flaw (ADR-004 N=8 satisfied); the seed
   axis bought robustness-to-nothing on this suite at this decoding surface.
5. **Substrate confound measured and negligible (4B-official only)**: 756
   cells on the since-terminated RunPod 4090, 44 on the local 3080 Ti after
   teardown (both ollama 0.30.7, same weights digest; litellm repoint
   `91687c6`, restore `f231cbc`). Matched-task check: **43/44 local cells
   agree exactly** with the pod-era greedy outcome (single disagreement:
   `simple_267` seed 8). The naive era split (0.72 vs 0.52) is pure task-mix
   bias in the resume set, not a GPU effect.
6. **`pre_registered` flag is false on all 4,000 rows** despite the committed
   pre-reg (`4247d2f`) — register-row vs sweep-runner flag plumbing bug;
   bookkeeping followup named below. Pre-registration itself is proven by
   the commit + register row.
7. **Scoreboard mirror wrote tier fails** and the pueue task exited
   `Failed: 1` despite a complete 4,000-cell matrix — the F-032
   operational-gap pattern; cell-level data is authoritative here.

## Relationship to prior findings

- **F-011 (the incumbent's prior): consistent, not contradicted.** F-011
  measured qwen3-14b-q4 at **0.910** on the full-1000 BFCL v3 AST suite;
  this sweep measures **0.940** on the 100-task stratified sample (fresh
  seed 71). Per the pre-reg's confounder section, historical numbers are
  consistency checks and never gate inputs — the 3 pp difference is
  task-sampling, and all H-gates used in-sweep paired comparisons only.
  F-011's bottom line ("lab tool-use default stays qwen3-14b-q4") is
  **re-confirmed** by H1's outcome.
- **AB-NEMOTRON-NANO2-BFCL-001 / SANITY-NEMOTRON-OLLAMA (single-seed
  priors): replicated at N=8.** The llama-server 0.000 parallel ceiling and
  the Ollama-lane ~0.8 parallel both harden cleanly (0.000 exactly; 0.835 /
  0.800).
- **F-037 lineage**: decoding surfaces were pinned per model per the
  calibration discipline; no cross-model surface uniformity was imposed
  (each model at its deployment-relevant surface).

## Evidence links

- **Pre-reg**: `docs/exp/EXP-071-nemotron-toolcall-battery.md`, commit
  `4247d2f` (drop ledger recorded in the doc + sweep YAML).
- **Sweep**: slug `EXP-071-BFCL`,
  `conf/sweep/exp-071-nemotron-toolcall-battery.yaml` (frozen 100-slug list);
  pueue 143 + 160; repo git_sha during sweep `4848ab6`; container image
  `cc1c365e19cb…` stable across both tasks.
- **MLflow**: experiment **134** (`EXP-071-BFCL`,
  http://localhost:5050/#/experiments/134); per-cell run ids in
  `analysis/EXP-071/per-cell.csv` (`mlflow_run_id` column, 4,000 rows).
- **Analysis**: `analysis/EXP-071/summary.md` (headline + per-category +
  pairwise + surprises), `analysis/EXP-071/analysis.json` (H1/H2 gate blocks,
  H3 latency table, substrate split), `analysis/EXP-071/per-cell.csv`.
- **Contamination probes**:
  `analysis/contamination/bfcl-twin-nemotron-9b-ollama-n100.json`,
  `analysis/contamination/bfcl-twin-nemotron-4b-official-n100.json`.
- **Cell trust composition**: 3,987 `validity_passed`, 13 `raw` (the 12
  transport-error cells + the one missing-eval cell).

## Trust (ADR-008) — why `validity_passed`, and why not higher

**This finding publishes at `trust_level: validity_passed`.** Basis, per the
ADR-008 ladder (`raw → validity_passed → reliability_confirmed →
verification_attempted → verified → finding`):

- **`validity_passed` is earned, not asserted**: 3,987/4,000 cells passed the
  eval-validity gate (non-empty completion, parseable tool-call attempt, no
  transport error) on a deterministic grader with no LLM judge; the 13
  non-passing cells are enumerated and counted as fails in the primary
  numbers. The measurement is of the models-on-lanes, not the harness — and
  the H2 effect additionally replicates two out-of-sample single-seed priors.
- **Pre-registration is proven** by commit `4247d2f` + the register row. The
  `pre_registered=false` flag on the rows is a documented plumbing bug
  (Surprise §6); per ADR-008 that flag gates the rungs ABOVE
  `validity_passed`, so it does not affect this level — but it must be fixed
  before any promotion.
- **Why not higher**: the ADR-008 verification battery (spot re-run of ≥3
  cells per model matching recorded scores — the EXP's own trust section)
  has NOT run; `reliability_confirmed` additionally requires a held-out
  split reproducing the effect. N=8 + clean contamination probes support
  robustness but do not mint either rung. Per the pre-reg's own trust
  section, only `verified` runs are citable — so this finding is
  **decision-grade for nothing above its level**: it grounds the Arm B
  staging swap and the lane-pin caveat (operational decisions), and it does
  NOT place any model on the scoreboard. The verification battery is the
  named promotion path (Followups §1).

Importance **6**: a deployment-relevant lane discovery (H2, decisive, N=8)
plus an incumbent confirmation (H1), contamination-cleared, first-ever 4B
numbers — but no scoreboard movement and no default change. The ≥7
evidence-link rule is not triggered; evidence links are carried anyway.

## Recommendations

1. **`qwen3-14b-q4` stays the lab's tool-calling default.** H1's plain
   reading: reliably better than the best Nemotron by 7.0 pp overall, better
   or equal on 3 of 4 categories, zero transport errors. No Nemotron enters
   the ADR-009 scoreboard candidate slot from Arm A.
2. **Arm B staging (pre-authorized swap — executing the pre-reg's rule, not
   a deviation)**: the 9B slot in `conf/sweep/exp-071-nemotron-agent-hard.yaml`
   swaps `nemotron-nano-9b-v2-q6-ollama` → **`nemotron-nano-9b-v2-ollama`**
   (Q6 dropped at smoke; Q4-Ollama is best-by-Arm-A). The pre-reg required
   noting the swap in the finding — this is that note. H4 may still earn the
   9B lane a harness-side slot.
3. **litellm lane-pin caveat (`conf/serving/litellm-config.yaml`)**: amend
   the `nemotron-nano-9b-v2*` lane comments to record that the Ollama lane
   is REQUIRED for any parallel-tool workload (llama-server = 0.000 exactly)
   but **costs 11.5 pp on `multiple`** (0.885 vs 1.000, same weights) and
   carries a known renderer-crash family (500s on 2 of 50 parallel tasks;
   same family as the Q6 EOF). Lane choice is workload-dependent; neither
   lane dominates.
4. **Fix the `pre_registered` flag plumbing** before any EXP-071 row is
   proposed for promotion — ADR-008 caps non-pre-registered results at
   `validity_passed`, and the rows currently misreport a registered EXP.

## Followups (named, none committed)

1. **Verification battery** (spot re-run ≥3 cells/model vs recorded scores)
   — the promotion path past `validity_passed` for this finding's numbers.
2. **`pre_registered` flag plumbing bug** — register row vs sweep-runner
   flag (all 4,000 rows false despite commit `4247d2f`).
3. **`qwen3-4b-ft-toolcall-q4-latest` smoke regression** vs
   FT-EVAL-BFCL-001-N8 (3/4 parse, deterministic fail on `simple_395`) —
   owed its own diagnosis; the FT incumbent was silently dropped from this
   battery.
4. **Ollama renderer schema-crash family** — `parallel_multiple_26` (8/8
   seeds), `parallel_167` (seeds 5-8), Q6 "unexpected EOF": minimal repro +
   upstream issue; this is the reliability tax on the recommended lane.
5. **Arm B dispatch** (H4) with the swapped model list.
6. **Long-context hybrid-Mamba efficiency EXP** — H3 was never evaluated
   (Q6 dropped); the short-context proxy is gone, so the real KV/latency
   claim needs its own EXP if it still matters.
7. **Scoreboard-mirror tier-fail operational gap** (F-032 pattern) — the
   mirror wrote tier fails against a complete matrix.

## Source artifacts

- EXP: `docs/exp/EXP-071-nemotron-toolcall-battery.md` (pre-reg `4247d2f`)
- Sweep: `conf/sweep/exp-071-nemotron-toolcall-battery.yaml`
  (slug `EXP-071-BFCL`); pueue 143 + 160; git_sha `4848ab6`
- Analysis: `analysis/EXP-071/{summary.md, analysis.json, per-cell.csv}`
- MLflow: experiment 134; per-cell run ids in `per-cell.csv`
- Contamination:
  `analysis/contamination/bfcl-twin-nemotron-{9b-ollama,4b-official}-n100.json`
- Arm B config (swap target): `conf/sweep/exp-071-nemotron-agent-hard.yaml`
- Serving lanes: `conf/serving/litellm-config.yaml`
- Prior finding re-confirmed: `docs/findings/F-011-bfcl-v3-external-benchmark.md`
