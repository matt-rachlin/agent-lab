---
doc_id: adr-004-reliability-discipline
title: 'ADR-004: N ≥ 8 seeds + pass^k as the reliability discipline'
zone: lab
kind: adr
status: active
owner: m
created: '2026-05-25'
last_updated: '2026-05-25'
last_verified: '2026-07-09'
tags:
- lab
- adr
depends_on:
- kind: doc
  target: f-002-reliability-pass-caret-k
---
# ADR-004: N ≥ 8 seeds + pass^k as the reliability discipline

Status: accepted
Date: 2026-05-25
Deciders: Matt Rachlin

## Context

The 2026 evaluation literature is unambiguous: single-seed `pass@1` reporting is malpractice. Variance is 2–6 percentage points at temperature 0 ([Bjarnason et al. 2026](https://hf.co/papers/2602.07150)). Sierra's `τ²-bench` introduced `pass^k` (probability all k attempts succeed) as the operational reliability metric.

Our own first reliability sweep ([F-002](../findings/F-002-reliability-pass-caret-k.md)) confirmed the principle with sharp local data: gemma3-12b and llama3.1-8b deterministically produced WRONG answers to `(47*8) − (12*19)` across all 8 seeds, while qwen3-14b (with reasoning) was correct 8/8. Single-seed reporting would have characterised these as random variance instead of systematic failure.

We need to commit to a default that prevents future-us from cutting this corner under time pressure.

## Decision

**The lab default is `N ≥ 8` seeds per (model, config, task) cell, with `pass^k` (k ∈ {1, 4, 8}) and a bootstrap 95% CI as the reported metrics.** Documented in [`protocols/reliability-sweep.md`](../protocols/reliability-sweep.md).

Specifically:

- Every EXP plan must state the seed count (≥ 8) and the exact seed list.
- Every finding must report N, the 95% CI, and the exact evaluator + config the number derives from.
- The default seed schedule is `[1, 2, 3, 4, 5, 6, 7, 8]`. No randomisation per cell.
- For higher discrimination needs (model differences within ~3pp), N=16 is allowed. For known-flaky cells, N=32 with an explicit reason in the plan.

The `lab.analyze.stats` module computes pass^k and bootstrap CIs automatically; `lab analyze report` includes them in the markdown output for any evaluator with `eval_results`.

## Consequences

- **Easier**: every sweep is an explicit reliability sweep. We never report a number we can't defend on variance grounds.
- **Harder**: every sweep costs 8× the compute of a single-seed sweep. For a 5-model × 20-task matrix that's 800 cells, not 100.
- **Risks**: for pass^8 to be meaningfully > 0, the model must succeed at least once on every cell. Otherwise the metric pegs at 0 and the reliability ratio looks worse than it is. Mitigation: pair pass^k with pass@1 always; a low pass^8 with high pass@1 means "good on average, flaky in worst case" — both numbers tell the story.

## Considered alternatives

- **N = 1 with confidence intervals via paired comparisons**. Rejected — variance is intrinsic to the run, not just to model differences. CIs from a single run are meaningless.
- **N = 3 as a "first pass"**. Rejected — pass^k for k=8 collapses; reliability ratio is undefined. Skipping straight to N=8 means we don't have to re-run the same matrix when we want the proper metric.
- **N = 8 but only sample a subset of tasks**. Acceptable, but tracked in the plan as a known scope limitation. Don't pretend a 5-task slice characterises general capability.

## Amendment 2026-06-17 — BH-FDR for multi-task / multi-model comparisons + contamination probe n=100

Two updates from the 2026-06-16 four-agent literature survey, both
covering methodology gaps:

### Multiple-comparison correction

For sweeps that compare K models on T tasks (or K configs on T
tasks), report Benjamini–Hochberg false-discovery-rate correction
across the K×T pair table when claiming any significant difference.
At K=5 models × T=16 tasks = 80 comparisons, Bonferroni-corrected
required N inflates approximately 2.11× (Resolution Diagnostics
arXiv:2605.30315). BH-FDR is less conservative than Bonferroni and
is the leaderboard default in 2025-26 practice. Either:

1. **Plan with FDR-corrected N* up-front** — multiply the unadjusted
   N=8 default by ~1.5–2× for typical 5×16 = 80-comparison sweeps;
   or
2. **Report FWE/FDR in the analyze pipeline** so the reader knows the
   raw N=8 is uncorrected.

The `lab.analyze.stats` module should report both raw and BH-adjusted
p-values when more than 10 comparisons are in play.

### Contamination probe n=100 minimum

The original audit A2 §F12 requirement (paired orig/perturbed eval
at n≥50 stratified by category) is raised to **n≥100 minimum** per
PaCoST EMNLP'24, which documents n<100 as unreliable. The
field-standard ideal is n=400 stratified, but 100 is the practical
floor for findings above importance 5.
