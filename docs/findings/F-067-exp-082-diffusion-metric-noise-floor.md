---
doc_id: f-067-exp-082-diffusion-metric-noise-floor
title: >-
  F-067: EXP-082 (diffusion metric reliability, on-box L1, z-image-turbo vs
  sdxl-base as variance INSTRUMENTS) — over the FULL 1599/1600-cell design the
  between-seed noise is BELOW the model gap for both per-image metrics
  (vqascore sigma_seed=0.173 < gap=0.186; hpsv2 0.014 < 0.018) and the aggregate
  model-gap CI excludes zero even at N=1 seed — so you do NOT need 8 seeds to
  detect the aggregate gap. BUT a single-seed, single-prompt head-to-head still
  mis-ranks the two models ~16% of the time (both metrics), so per-comparison
  robustness still wants >=2-4 seeds and averaging across prompts. Corrected from
  a biased partial summary (829-cell resume tail) that reversed this headline.
  cmmd skipped.
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-20'
last_updated: '2026-07-21'
last_verified: '2026-07-21'
trust_level: validity_passed
importance: 7
confidence: medium
experiment_slug: EXP-082-METRIC-RELIABILITY
run_ids:
- exprun-eebe0fc32f01
tags:
- lab
- finding
- diffusion
- metric-reliability
- variance-decomposition
- noise-floor
- power-analysis
- single-seed-per-comparison-unreliable
- aggregate-gap-detectable-n1
- bootstrap
- ci-vs-n
- vqascore
- hpsv2
- cmmd-skipped
- l1-local
- adr-004
- adr-008
- adr-035
- pre-reg-deviation
- corrected
- campaign-diffusion-2026-07-15
- exp-082
depends_on:
- kind: doc
  target: exp-082-diffusion-metric-reliability
- kind: doc
  target: plan-diffusion-domain-expansion-2026-07-15
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: code
  target: scripts/exp082_metric_reliability.py
- kind: code
  target: scripts/remerge_summary.py
- kind: code
  target: conf/sweep/exp-082-metric-reliability.yaml
- kind: code
  target: packages/lab-eval/src/lab/eval/scorers/diffusion/suite.py
- kind: code
  target: packages/lab-eval/src/lab/tasks/diffusion.py
- kind: artifact
  target: analysis/exp-082/summary-merged.json
---

# F-067: EXP-082 diffusion metric reliability (full-design, corrected)

> ## ⚠ This finding was CORRECTED on 2026-07-21 — the body below is now the
> correct, full-design result. See §Correction history for the reversed headline
> and why the original numbers were wrong. The authoritative numbers throughout
> come from `analysis/exp-082/summary-merged.json` (full 1,599/1,600-cell design),
> **not** the biased partial `summary.json` (829-cell resume tail).

Date: 2026-07-20 (corrected 2026-07-21)
Source: EXP-082 (`docs/exp/EXP-082-diffusion-metric-reliability.md`),
pre-registered at commit (ADR-004: commit = pre-registration). Verdict computed
on-box from the **full merged** ExpRun trace via `scripts/remerge_summary.py --exp
exp-082` (committed `f6a81210`), which recomputes the driver's own aggregator over
the deduped complete trace set scoped to the current 8-seed design. Authoritative
numbers in `analysis/exp-082/summary-merged.json` (n_scored=1599, n_failed=0). This
finding cites that artifact; the headline scalars were independently re-derived from
the raw traces (see §Trust).

## TL;DR — the metric is MORE discriminating than the biased partial suggested

EXP-082 is a **measurement-reliability / variance-decomposition** study, not a model
ranking: z-image-turbo and sdxl-base are **instruments** supplying a known-real
quality gap against which the metric's between-seed noise floor is measured. The
object of study is the metric, not the models. Over the **full 1,599/1,600-cell
design**, for **both** per-image metrics the between-seed standard deviation
`sigma_seed` is **below** the model mean gap — vqascore `sigma_seed=0.173` vs
`gap=0.186`, hpsv2 `sigma_seed=0.014` vs `gap=0.018` (`sigma_seed_ge_gap = FALSE`
for both) — and the **aggregate model-gap 95% bootstrap CI excludes zero even at
N=1 seed** for both metrics. So you do **not** need 8 seeds to detect the aggregate
gap. **But** the per-single-comparison story is separate and still cautionary: a
one-seed, one-prompt A/B mis-ranks the two models **~16.1% (vqascore) / ~16.0%
(hpsv2)** of the time — ~1 flip in 6. Aggregate-over-100-prompts significance at N=1
and per-single-comparison reliability are **two different things** and both are true
here. Corrected guidance: average across prompts (the aggregate gap is real at one
seed), but prefer **>=2-4 seeds** for a per-comparison head-to-head, not the "average
>=8 seeds or it's noise" rule the original (biased-partial) headline demanded.

## Headline numbers (full design: 1,599 cells = 100 prompts x 8 seeds x 2 models, 1 failed)

From `analysis/exp-082/summary-merged.json`:

| metric | sigma_seed | model gap | sigma_seed >= gap | single-seed per-comparison false-order | N where aggregate gap-CI excludes 0 |
|---|---|---|---|---|---|
| **vqascore** | **0.173** | 0.186 | **FALSE** | **0.1615 (~16.1%)** | **1** (excludes 0 at every N from 1 up) |
| **hpsv2** | **0.014** | 0.018 | **FALSE** | **0.1602 (~16.0%)** | **1** (excludes 0 at every N from 1 up) |

Variance decomposition (method-of-moments components; `sigma2_seed` is the mean
within-cell between-seed variance, `sigma_seed = sqrt(sigma2_seed)`):

- **vqascore** — grand mean 0.833; `sigma2_model`=0.0172, `sigma2_prompt`=0.0216,
  `sigma2_seed`=0.0299. Decomposed: model **25.1%**, prompt **31.4%**, seed
  **43.5%**. Seed jitter is still the largest single component of *per-image*
  variance, but `sigma_seed`=0.173 lands just **below** the model gap of 0.186.
  Model means: z-image-turbo 0.925 vs sdxl-base 0.740 (gap 0.186).
- **hpsv2** — grand mean 0.294; `sigma2_model`=1.55e-4, `sigma2_prompt`=6.46e-4,
  `sigma2_seed`=1.97e-4. Decomposed: model **15.5%**, prompt **64.8%**, seed
  **19.8%**. `sigma_seed`=0.014 is below the gap of 0.018. Model means:
  z-image-turbo 0.3026 vs sdxl-base 0.2851 (gap 0.0176).

CI-width-vs-N (95% bootstrap, 1000 resamples over the seed axis), aggregate
model-gap `|z-image-turbo − sdxl-base|` averaged over the 100-prompt suite:

| N seeds | vqascore gap-CI | excl 0 | hpsv2 gap-CI | excl 0 |
|---|---|---|---|---|
| 1 | [0.139, 0.234] | **yes** | [0.0139, 0.0213] | **yes** |
| 2 | [0.153, 0.217] | **yes** | [0.0150, 0.0201] | **yes** |
| 4 | [0.163, 0.209] | **yes** | [0.0157, 0.0194] | **yes** |
| 8 | [0.171, 0.202] | **yes** | [0.0163, 0.0188] | **yes** |
| 16* | [0.174, 0.198] | yes | [0.0167, 0.0184] | yes |

\*Only **8 seeds were actually generated** (see §Pre-reg deviation). The N=16 row
is a **with-replacement bootstrap projection** from the 8 available seeds — the
honest *measured* endpoint of both curves is N=8. Every row's CI already excludes
zero, so the deviation costs nothing for the aggregate-gap conclusion here; it only
limits how tightly `sigma_seed` itself is pinned (8 draws, not 16).

### The two claims are not contradictory

- **Aggregate gap detectable at N=1.** The gap-CI is over the *mean gap across the
  100-prompt suite* at a fixed single seed. Averaging over 100 prompts collapses the
  per-image seed jitter, so even one seed's suite-mean gap is far from zero and its
  bootstrap CI excludes zero. This is the "you don't need 8 seeds for the aggregate"
  result.
- **Per-single-comparison flip ~16%.** The false-order rate is over individual
  `(prompt, seed)` comparisons vs that prompt's own true (seed-averaged) ranking.
  On a single prompt at a single seed the two models are mis-ordered ~1 in 6. This
  is the surviving caution for one-shot head-to-heads.

Both are properties of the same data; they measure different things (a suite-level
mean vs a per-comparison ordering), so there is no tension.

## Hypotheses & verdicts (pre-registered), recomputed over the full design

| H | Gate | Result (full design) | Verdict |
|---|---|---|---|
| **H1** — single-seed comparisons are noise (original HEADLINE): `sigma_seed >= |gap|` for vqascore AND gap-CI includes 0 at N in {1,2,4} and excludes 0 only at N=8 | `sigma_seed` (0.173) < gap (0.186) → `sigma_seed_ge_gap` **FALSE**; gap-CI **excludes 0 at every N from 1 up** (never includes 0) | **REFUTED** — the pre-registered noise-floor hypothesis does NOT hold over the full design. The metric is *more* discriminating than hypothesized: the aggregate gap is CI-separable at N=1, not first at N=8. The one surviving caution (per-comparison ~16% flip) is a nuance below the pre-reg gate, not the gate itself. |
| **H2** — CMMD stable at n=800 | `sign-concordance tau >= 0.90 AND CV <= 0.10` | **not measured** (cmmd skipped) | **UNTESTED** — see §CMMD gap |
| **H3** — FID unstable (exploratory contrast) | `FID tau < CMMD tau` | **not measured** (depends on H2 reference) | **UNTESTED** |

The original load-bearing headline ("single-seed comparisons are unreliable →
average >=8 seeds") is **refuted for the aggregate gap** and **replaced** by the
corrected, more nuanced guidance below.

## What this means for the diffusion track (load-bearing, corrected)

1. **You do NOT need 8 seeds to detect the aggregate model gap.** For both metrics
   the suite-mean gap-CI excludes zero at N=1. A diffusion EXP that averages a metric
   over the 100-prompt suite can claim the aggregate difference from a single seed
   (for a gap this size). This *reverses* the original finding's "average >=8 seeds
   or report nothing" rule for the aggregate case.
2. **A single-seed, single-prompt head-to-head is unreliable (~16% flip, both
   metrics).** For any per-comparison ranking — one prompt, one seed — the two models
   are mis-ordered ~1 time in 6, and these two models have a *large, deliberately
   chosen* quality gap, so closer pairs flip more. For per-comparison robustness use
   **>=2-4 seeds** and/or average across prompts; do not decide a head-to-head on one
   seed of one prompt.
3. **`sigma_seed < gap` for both metrics.** The typical seed-to-seed wobble of a
   *single image's* score is smaller than the mean quality difference — the metrics
   carry real signal per image, just noisy enough that one draw mis-orders ~16% of
   the time. This is the CI-interpretation reference EXP-080 / EXP-081 read: prefer
   suite-averaged aggregate gaps; treat single per-image comparisons as noisy.

## CMMD gap — H2/H3 untested (unchanged)

`cmmd` was **skipped**: `status=skipped, reason="CLIP embedding unavailable for
both models"`. The CLIP-L/14-336 reference set (dispatch dependency #4) was never
vendored to `~/.cache/huggingface-diffusion`, and the declared relative-CMMD
fallback was not run either. Consequences:

- **H2 (CMMD stable at n=800) and H3 (FID contrast) are UNTESTED.** The choice of
  CMMD over FID for small-sample distributional ranking on this box remains
  *un-validated by measurement* — it stands on the survey argument only.
- Any future diffusion finding making a **distributional / realism-ranking** claim
  has **no measured minimum-n** yet. This is the primary open follow-up.

State this as a gap, not a null: CMMD was not exercised, so nothing is known about
its stability here either way.

## Pre-reg deviation — seeds trimmed 16 -> 8 (user-authorised)

The pre-reg specified **N=16 seeds** (double the ADR-004 floor). The run was
**trimmed to N=8** (seeds 0..7), user-authorised 2026-07-20 ("trim the seed count so
it finishes") after three consecutive 3,200-image attempts died to box freezes and
this driver had no resume path at the time (resume was added afterward and the final
run used it). Documented in the config header + commit `5fcaa415`.

- **Still ADR-004-compliant.** N=8 is exactly the ADR-004 floor; no
  written-justification debt.
- **What it costs now.** The aggregate-gap conclusion is unaffected — every CI row
  excludes zero, including the measured N=8 endpoint. The only residual cost is that
  `sigma_seed` is estimated from 8 rather than 16 draws → slightly wider uncertainty
  on the noise-floor estimate itself, and the N=16 CI row is a bootstrap projection,
  not measured data.

## Tier (ADR-035)

`tier=local` (L1). Both instrument models generate on the local RTX 3080 Ti
(z-image-turbo 8 steps, sdxl-base 25 steps at 1024x1024); vqascore
(Qwen2.5-VL-3B) and hpsv2 score on-box. The reliability claim is intrinsically an
on-box-measurement claim — no cloud arm. This finding grounds L1 diffusion CIs only.

## Trust (ADR-008) — `validity_passed` (over the FULL design this time)

Promoted `raw -> validity_passed` on 2026-07-21, on the **full 1,599/1,600-cell
design** — explicitly NOT the 829-cell subset that the earlier (reverted) promotion
rested on (see §Correction history).

- **Local, pre-registered, clean-completion** (1,599 of 1,600 design cells have an
  `ok` record; the sole gap is one genuinely-failed cell, z-image-turbo /
  scene-fd32a61b / seed 2, corrupted PNG), bootstrap CIs on every reported statistic.
- **Independent re-analysis over the full design (the concrete `raw ->
  validity_passed` step).** Rebuilt the `scored[model][prompt][seed]` table directly
  from the raw `analysis/exp-082/trace-*.jsonl` files (deduped by (model, prompt,
  seed), scoped to design seeds 0..7), and reimplemented the variance decomposition,
  the model-gap-vs-`sigma_seed` comparison, and the single-seed false-order rate from
  first principles — **not** importing `scripts/exp082_metric_reliability.py`. Every
  headline scalar reproduced `summary-merged.json` to float precision: cell count
  1599; vqascore `sigma_seed`=0.172956, `false_order`=0.161452, gap=0.18554; hpsv2
  `sigma_seed`=0.014041, `false_order`=0.160200, gap=0.01758; model means bit-exact
  for both. `sigma_seed_ge_gap=FALSE` for both. No discrepancy found.
- **Reproducible by utility.** `summary-merged.json` is itself regenerable from the
  frozen traces via the committed `scripts/remerge_summary.py --exp exp-082 --write`
  (`f6a81210`), a pure, GPU-free re-aggregation. Two independent paths (the utility
  and the from-scratch re-derivation above) agree.
- **No MLflow run (noted, not blocking).** ExpRun logged `mlflow not importable (No
  module named 'mlflow')` under `.venv-diffusion`, so there is no scoreboard row /
  MLflow run id — only the on-disk artifacts and frozen traces. Per ADR-008 the
  validity bar is eval-validity / reproducibility of the analysis, not scoreboard
  presence, so a file-based, independently reproduced full-design result clears it.

## Contamination check

**Not required / N/A.** EXP-082 trains no model — it is a metric-variance study over
generated images; there is no train/eval overlap surface. The 2026-06-17 FT
contamination amendment binds FT EXPs only. Variance/stability statistics are
invariant to whether a prompt appeared in any pretraining mix.
`contamination_check: not-required`.

## Scoreboard (ADR-009)

**No model row.** EXP-082 contributes a **methodology artifact** — the diffusion
power-analysis table (variance components + CI-vs-N curves) — cited by later
diffusion findings to justify their N and CI interpretation, not scored.

## Limitations

1. **N=8, not 16** — measured CI-vs-N curve ends at N=8; the N=16 row is a bootstrap
   projection. `sigma_seed` estimated from 8 draws (§Pre-reg deviation).
2. **No MLflow / no scoreboard row** — file-based evidence only (§Trust).
3. **CMMD/FID untested** — no measured minimum-n for distributional claims (§CMMD gap).
4. **Two models, one gap** — the noise floor is characterised against a single
   (large) quality gap; the per-comparison flip rate for closer pairs is inferred to
   be worse than ~16%, not directly measured.
5. **Per-comparison false-order is a suite-wide average** — ~16% is over all
   (prompt, seed) comparisons; individual prompts vary (some prompts flip far more).

## Recommendations (corrected)

1. **Average diffusion metrics over the prompt suite; the aggregate gap is claimable
   at N=1** for a gap this size — do not gate the aggregate on >=8 seeds.
2. **For a per-comparison head-to-head, use >=2-4 seeds** and/or average across
   prompts; never decide a one-prompt ranking on a single seed (~16% flip).
3. **Wire the CI-vs-N curves into EXP-080 / EXP-081 analysis** as the power reference
   (the artifact's stated purpose).
4. **Restore the 16-seed run** when a long GPU window is safe (resume path now
   exists) to tighten `sigma_seed` and replace the projected N=16 row with data.
5. **Vendor the CLIP-L/14-336 reference set and re-run CMMD (H2/H3)** before any
   distributional / realism-ranking diffusion claim is made.
6. **Always re-merge resumed runs** (`scripts/remerge_summary.py`) before citing a
   summary from a resumed sweep — the driver's `analyze()` covers only the final
   invocation's in-memory cells (this finding's original error; §Correction history).

## Followups (named, none committed)

1. **N=16 restore run** — resumable now; tightens the noise floor and replaces the
   projected N=16 CI row with measured data.
2. **CMMD reference vendoring + H2/H3 measurement** — unblocks distributional
   diffusion claims (minimum-n for CMMD).
3. **Per-prompt false-order distribution** — characterise which prompt categories
   flip most under a single seed (the ~16% is a suite average).
4. Flip EXP-082 doc status `planned -> done` and register the run in the DB
   experiments table.

## Correction history

- **2026-07-20 — original finding (WRONG headline).** Written around
  `analysis/exp-082/summary.json`, which reported vqascore `sigma_seed=0.217 >=
  gap=0.191` and hpsv2 `0.017 >= 0.008` (`sigma_seed_ge_gap = True` for both),
  vqascore gap-CI **never** excluding zero through N=8, and a "single-seed diffusion
  comparisons are noise → average >=8 seeds" headline.
- **The error: a resume/`analyze()` artifact.** `summary.json` was written by the
  final *resumed* invocation of the sweep. The driver's `analyze()` summarizes only
  the cells the current process holds in memory (`records`), and resume skips
  already-done cells — so the summary covered only the **829-cell final-resume tail**
  (105 of 200 model×prompt combos, a non-random subset), not the full 1,600-cell
  design. The reported statistics were computed over that biased partial.
- **Caught by the re-merge utility.** `scripts/exp082_metric_reliability.py`'s
  per-cell data all survived across the run dir's `trace-*.jsonl` files.
  `merged_cells()` + `scripts/remerge_summary.py` (committed `f6a81210`) fed the full
  deduped record set (scoped to the current 8-seed design) back through the driver's
  own aggregator, producing `summary-merged.json` over all 1,599 completed cells.
- **The headline REVERSED.** Over the full design `sigma_seed < gap` for both metrics
  (`sigma_seed_ge_gap = FALSE`), the aggregate gap-CI excludes zero at **every** N
  including N=1, and the single-seed per-comparison false-order settled at ~16.1% /
  ~16.0% (vs the partial's 15.6% / 6.3%). The partial had over-estimated `sigma_seed`
  and mis-stated the gap-CI-vs-N curve because its 105-of-200 combo subset was
  seed-imbalanced (3 combos at N=1 or N=6).
- **Trust whiplash.** The original finding was briefly promoted `raw ->
  validity_passed` on 2026-07-21 via an "independent re-analysis" that faithfully
  reproduced `summary.json` — but reproduced the **829-cell subset**, not the design,
  so it certified a reproducible-but-unrepresentative number. On discovery it was
  **reverted to `raw`**, and this rewrite re-establishes `validity_passed` over the
  **full 1,599/1,600-cell design** (see §Trust).

## Promotion history

- 2026-07-21: raw -> validity_passed (by Matt Rachlin) — independent re-analysis
  reproduced `summary.json` over the 829-cell resume tail. **REVERTED same day** —
  the reproduced set was a biased subset, not the full design.
- 2026-07-21: reverted to raw pending a full-design rewrite.
- 2026-07-21: raw -> validity_passed (rewrite) — corrected numbers from
  `summary-merged.json` over the full 1,599/1,600-cell design, independently
  re-derived from the raw traces to float precision (§Trust). This time the
  reproduction is over the whole design, not a subset.

## Source artifacts

- EXP: `docs/exp/EXP-082-diffusion-metric-reliability.md` (pre-reg = commit).
- Driver: `scripts/exp082_metric_reliability.py` (under `.venv-diffusion`, detached
  `systemd-run`; resume path added after the deviation).
- Re-merge utility: `scripts/remerge_summary.py` (`f6a81210`) — recomputes the
  summary over the full deduped trace set scoped to the current design.
- Config: `conf/sweep/exp-082-metric-reliability.yaml` — header documents the 16->8
  seed deviation; deviation commit `5fcaa415`.
- Suite: `lab-internal-100-v1` (`INTERNAL_SUITE`, `lab.tasks.diffusion`, 100
  prompts); scorers `VQAScoreScorer` v1.0-qwen2.5-vl-3b, `HPSv2Scorer` v2.1.
- Run-of-record: ExpRun `eebe0fc32f01` (final resumed run). Full design is merged
  across all `analysis/exp-082/trace-*.jsonl`; checkpoint
  `checkpoint-eebe0fc32f01.json`.
- **Authoritative numbers: `analysis/exp-082/summary-merged.json`** (full design,
  n_scored=1599, n_failed=0). The biased partial `analysis/exp-082/summary.json`
  (829-cell resume tail) is SUPERSEDED and retained only for the correction record.
- **MLflow: NONE** — ExpRun logged `mlflow not importable`. No MLflow run id exists.
- Cross-links: `docs/exp/EXP-082-*`, diffusion plan
  `plan-diffusion-domain-expansion-2026-07-15`, `docs/adr/ADR-004-*` (N>=8 floor),
  `docs/adr/ADR-008-*` (trust ladder), `docs/adr/ADR-035-*` (tier=local).
</content>
</invoke>
