---
doc_id: exp-d5-rebaseline-2026-06
title: 'EXP-D5-rebaseline-2026-06: D5 BFCL baseline re-record under stratified sampling'
zone: lab
kind: pre-registration
status: active
owner: m
created: '2026-06-15'
last_updated: '2026-07-08'
last_verified: '2026-06-15'
tags:
- lab
- exp
- bfcl
- d5-baseline
- adr-009
- audit-p7.12
depends_on:
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-004-reliability-discipline
- kind: code
  target: conf/sweep/d5-baseline-bfcl.yaml
- kind: code
  target: conf/sweep/d5-gemma-cap.yaml
- kind: code
  target: scripts/bfcl_perturbed_twin.py
---

# EXP-D5-rebaseline-2026-06: re-record D5 BFCL floors under stratified sampling

Date created: 2026-06-15
Pre-registered: this commit
Pre-reg status: executed 2026-07-08; results below (see § Results 2026-07-08)

## Background

P4.1 + audit A2 §F9 found D5-BASELINE-BFCL-001 and D5-BASELINE-BFCL-GEMMA4-001
(`conf/sweep/d5-baseline-bfcl.yaml`, `conf/sweep/d5-gemma-cap.yaml`) sample
the 32-task BFCL slug list by enumerating the first eight ids per category
(`simple_0..simple_104`, etc.). BFCL ids are difficulty-correlated within
category; sequential-by-id selection is easy-item-biased. The floors derived
from these sweeps therefore over-state baseline capability.

EXP-D5-rebaseline-2026-06 re-records the D5 floors using
`lab.sweep.samplers.stratified_per_category(per_category=8, seed=7)` — a
deterministic sha256-keyed shuffle that matches the discipline already used
by `scripts/bfcl_perturbed_twin.py`.

## Hypothesis

- **H1 (shift):** D5 floors shift by ≥3pp on at least one of
  {simple, multiple, parallel, parallel_multiple} categories vs. the
  sequential-by-id baseline.
- **H2 (preservation):** post-stratified floors are still cleared by
  gemma4-12b at ≥85% (preserving ADR-009 tier-1 floor under the corrected
  baseline). H2 is the load-bearing claim for whether D5 has to be re-tiered.

## Pre-reg note: ADR-009 ratchet exception

ADR-009 §Tier ratchet (line 56) specifies floors are "ratcheted UP only,
human-minted, like baselines." Re-recording with the corrected sampler
will likely shift some floors DOWNWARD — that violates the ratchet rule
mechanically but is a one-time correction of a sampling defect, not a
re-fit of capability under drift.

Document this as **ADR-009 §Ratchet exception (2026-06-15 audit P7.12)**:
once-only carve-out for the stratified rebaseline. Subsequent ratchet
moves resume the standard up-only rule. The exception MUST be linked
from any finding that cites the re-recorded floors.

## Method

1. Enumerate all available BFCL slugs per category (live `bfcl-v3-ast`
   suite registry).
2. Call `stratified_per_category(slugs_by_category, per_category=8,
   seed=7)` to produce the 32-task list.
3. Update the two D5 sweep YAMLs' `slugs:` block atomically with the
   output of step 2 (one commit; pre-reg references that commit's SHA).
4. Re-run `qwen3-4b-ft-toolcall-q4-latest` and `gemma4-12b` against the
   new task list at N=16 seeds (same as the original D5 sweeps).
5. Compare per-category pass@1 means against the sequential-by-id
   baseline; emit a `diff` table for inclusion in the finding writeup.

## Success / failure criteria (decisions gated on this result)

- If **H1 confirms (≥3pp shift)** AND **H2 confirms (≥85% pass)**: the
  D5 floors move down by the measured amount and the corrected numbers
  become the scoreboard baseline. The original D5 floors are retired.
- If **H1 disconfirms (<3pp shift on all categories)**: original D5
  floors stand; the rebaseline is documented as "sampler-defect-not-
  load-bearing" and closed.
- If **H2 disconfirms**: gemma4 falls below tier-1; trigger an ADR-009
  amendment, NOT just a tier demotion (an ADR-009 §3 review).

## Kill criteria

- Serving failure / suite-registry drift (BFCL slugs missing at
  dispatch): stop, do not partial-publish.
- Wall-clock >2× the historical D5 baseline run for the same model:
  kill; likely serving regression.
- (Added at dispatch time 2026-07-08, before any cell ran — see
  amendment below.)

## Out of scope

- Any change to the underlying BFCL data itself.
- Re-tiering of non-D5 models against the new floors. That's a separate
  pass once these numbers land.
- Changing the sampler seed away from 7.

## Amendment — 2026-07-08 (dispatch-day registrar conformance)

Mechanical fixes so `lab exp register`'s required-section validator
accepts the plan; no hypothesis, task-list, model, seed, or decision
change:

- `Hypotheses` → `Hypothesis`; `Decisions gated on this result`
  retitled `Success / failure criteria (decisions gated on this
  result)`.
- `Kill criteria` section added (the doc had none) — operational
  kills only, written before any cell ran.
- Registered as TWO sweep slugs against this one plan per the
  Method's two paired sweeps: `D5-REBASELINE-BFCL-001`
  (`conf/sweep/d5-rebaseline-bfcl-strat.yaml`, qwen3-4b-ft) and
  `D5-REBASELINE-GEMMA-CAP-001`
  (`conf/sweep/d5-rebaseline-gemma-cap-strat.yaml`, gemma4-12b).
  Both configs carry the identical stratified 8/8/8/8 slug list
  (seed=7), generated 2026-07-08 per Method step 2-3.

## Results — 2026-07-08

Both sweeps executed 2026-07-08 (pueue 47 / 48), 512/512 cells each, 0
errors, mechanical `bfcl_ast_match` grading, all cells `validity_passed`
via the inline `bfcl_validity` gate. Dispatch commit `3bf41ee`. Full
tables + per-cell CSV: `analysis/EXP-D5-rebaseline-2026-06/summary.md`.

| H | Gate | Measured | Verdict |
|---|---|---|---|
| H1 (shift) | ≥3pp shift on ≥1 category | qwen `multiple` −12.5pp; gemma `simple` +12.5pp, `parallel` +12.5pp, `parallel_multiple` −13.3pp | **CONFIRMED (point estimate)** — no delta CI excludes 0 (see caveat) |
| H2 (preservation) | gemma4-12b ≥85% post-stratified | **0.8750** (448/512), Wilson 95% [0.844, 0.901] | **CONFIRMED** |

**Consequence (pre-registered, H1 ∧ H2):** corrected numbers become the
scoreboard baseline; original D5 floors retired.

- qwen3-4b-ft-toolcall BFCL floor: 0.8613 → **0.8438** (−1.8pp, downward
  — covered by the ADR-009 §Ratchet exception above)
- gemma4-12b BFCL floor: 0.8457 → **0.8750** (+2.9pp, upward)

**Caveats recorded with the verdict:**

1. **The easy-item-bias hypothesis (audit P7.12) is NOT supported beyond
   CI overlap.** Overall deltas are −1.8pp (qwen, down) and +2.9pp
   (gemma, UP — opposite direction); every per-category delta's
   task-cluster bootstrap CI (B=1000, 95%) straddles 0. The per-category
   shifts that trip H1 are consistent with n=8 task-resampling variance,
   not a systematic easy bias. The sequential floors were not measurably
   inflated. H1's ≥3pp gate sits below the 12.5pp/task measurement
   resolution — a gate-design lesson for the finding.
2. **Seed axis degenerate under greedy:** 32/32 tasks per sweep fully
   deterministic across 16 seeds; effective N is 8 tasks/category.
3. **Cross-date drift confound:** of 3 tasks present in both samples,
   qwen flipped `parallel_103` 16/16 → 0/16 ('substance A' vs required
   'A'), so part of the old-vs-new delta is 24-day serving/model drift.
4. **Scoreboard tier standing unchanged:** no tier-threshold crossing
   (both models clear tier-1 capability 0.75 on BFCL); `TIERS` numeric
   floors untouched; live board rows unaffected (verified-only board,
   these cells are `validity_passed`). Follow-up owed: refresh the
   cohort-anchor comment in
   `packages/lab-sweep/src/lab/analyze/scoreboard.py` L52-56.

Evidence: DB `experiments` 133/134 (`psql -d lab`), MLflow experiments
116/117 (512 runs each), `analysis/EXP-D5-rebaseline-2026-06/`
(summary.md + per-cell.csv, 2048 rows across all four sweeps).
