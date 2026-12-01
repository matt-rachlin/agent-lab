---
doc_id: f-nnn-exp-009
title: 'F-NNN: Gemma-4 12B maintains ranking but shows high variance in multi-seed runs'
zone: lab
kind: finding
status: draft
owner: m
created: '2026-07-10'
last_updated: '2026-07-10'
last_verified: '2026-07-10'
---

# F-NNN: Gemma-4 12b maintains ranking but shows high variance in multi-seed runs

trust_level: unverified

Date: 2026-07-10
Source: EXP-009

## TL;DR

The N=8 seed expansion confirms the ranking of gemma4-12b > qwen3-coder-30b > devstral-24b, but fails to establish statistically significant separation between gemma4 and qwen3 due to overlapping confidence intervals. While gemma4 shows high stability (pass^8 = 0.875), the variance in other models was higher than expected, and qwen3's performance deviated significantly from its single-seed baseline.

## Pre-registered hypotheses

- **H1 (ranking):** gemma4-12b > qwen3-coder-30b > devstral-24b in pass@1, with the gemma4-vs-qwen3 bootstrap 95% CIs non-overlapping.
  - **INCONCLUSIVE** (analyze_report: ordering holds, CIs overlap)
- **H2 (anchoring):** each model's pass@1 lands within ±5pp of its single-seed HARD-BENCH-002 number (gemma4 0.938, qwen3 0.812, devstral 0.531).
  - **REFUTED** (analyze_report: REFUTED for qwen3-coder-30b)
- **H3 (variance):** per-model across-seed spread (max−min seed pass rate) is 2–6pp despite temperature 0, consistent with the protocol's literature claim and the EXP-008 anecdote.
  - **REFUTED** (analyze_report: REFUTED (spread outside [0.02, 0.06]))
- **H4 (reliability gap):** pass^8 < pass@1 for every model, and gemma4 pass^8 ≥ 0.75 — i.e. most of its passes are stable, not luck.
  - **CONFIRMED** (analyze_report: CONFIRMED)
- **H5 (failure structure):** qwen3-coder's `code`-category misses (fibonacci-bug-fix, interval-merge-fix, topo-sort, expr-parser-fix) are deterministic (0/8), not flaky — its gap is capability, not variance.
  - **CONFIRMED** (analyze_report: CONFIRMED)

## What this means

The results confirm that gemma4-12b is the strongest performer on the hard suite, but the overlap in confidence intervals between it and qwen3-coder-30b suggests we cannot yet claim a statistically significant "gap" of superiority at N=8. The failure of H3 indicates that even at temperature 0, model behavior across seeds is more volatile than the 2-6pp range predicted by previous literature. However, the confirmation of H4 and H5 establishes that gemma4's performance is stable (not lucky) and that qwen3's failures are largely due to capability gaps rather than stochastic flakiness.

## Trust caveats per ADR-008

This finding is currently unverified and carries an ADR-008 trust caveat as it has not yet passed the internal verification pipeline.

## Source artifacts

- Experiment ID: 36 (experiment_db)
- MLflow Tracking: 38 (mlflow_experiment)
- Analysis Report: analyze_report(EXP-009)

## Followups

- Investigate why H3 was refuted; specifically, why the spread for devstral-24b (0.125) and qwen3-coder-30b (0.031) fell outside the expected [0.02, 0.06] range.
- Re-evaluate the ranking significance once a larger N or tighter CI bounds can be established to resolve the INCONCLUSIVE status of H1.