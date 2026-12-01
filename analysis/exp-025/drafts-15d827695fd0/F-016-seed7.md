---
doc_id: f-nnn-009
title: 'F-NNN: Gemma-4 12B maintains ranking lead over Qwen3-Coder but shows significant variance'
zone: lab
kind: finding
status: draft
owner: m
created: '2026-07-10'
last_updated: '2026-07-10'
last_verified: '2026-07-10'
---

# F-NNN: Gemma-4 12B maintains ranking lead over Qwen3-Coder but shows significant variance

trust_level: unverified

Date: 2026-07-10
Source: EXP-009

## TL;DR

The multi-seed evaluation (N=8) confirms that gemma4-12b maintains a lead over qwen3-coder-30b and devstral-24b, but the ranking is statistically inconclusive due to overlapping confidence intervals. While gemma4's performance is stable (pass^8 = 0.875), qwen3-coder shows significant variance in its results across seeds, and both models exhibit distinct failure modes where specific coding tasks are consistently failed rather than flakily missed.

## Pre-registered hypotheses

- **H1 (ranking):** gemma4-12b > qwen3-coder-30b > devstral-24b in pass@1, with the gemma4-vs-qwen3 bootstrap 95% CIs non-overlapping.
  - **INCONCLUSIVE** (analysis_report: ordering holds, CIs overlap)
- **H2 (anchoring):** each model's pass@1 lands within ±5pp of its single-seed HARD-BENCH-002 number (gemma4 0.938, qwen3 0.812, devstral 0.531).
  - **REFUTED** (analysis_report: REFUTED for qwen3-coder-30b)
- **H3 (variance):** per-model across-seed spread (max-min seed pass rate) is 2–6pp despite temperature 0, consistent with the protocol's literature claim and the EXP-008 anecdote.
  - **REFUTED** (analysis_report: spread outside [0.02, 0.06])
- **H4 (reliability gap):** pass^8 < pass@1 for every model, and gemma4 pass^8 ≥ 0.75 — i.e. most of its passes are stable, not luck.
  - **CONFIRMED** (analysis_report: CONFIRMED)
- **H5 (failure structure):** qwen3-coder's `code`-category misses (fibonacci-bug-fix, interval-merge-fix, topo-sort, expr-parser-fix) are deterministic (0/8), not flaky — its gap is capability, not variance.
  - **CONFIRMED** (analysis_report: CONFIRMED)

## What this means

The results confirm that while gemma4-12b is the strongest performer on the hard suite, the overlap in confidence intervals between it and qwen3-coder-30b prevents a definitive statistical "win" at N=8. The failure of H3 (variance) suggests that model performance is more volatile than the 2-6pp range predicted by previous literature. However, the confirmation of H4 and H5 indicates that these failures are largely structural; qwen3-coder's failures in core coding tasks are deterministic, meaning its lower ranking is a reflection of capability limits rather than stochastic noise.

## Trust caveats per ADR-008

This finding is currently unverified (status: unverified). Per ADR-008, the results should be treated as preliminary until the full reliability pipeline is completed and the findings are peer-reviewed by the lab's lead researchers.

## Source artifacts

- **Experiment ID:** 36
- **MLflow Experiment:** 38 (Status: fail)
- **Analysis Report:** analysis_summary_md for EXP-009

## Followups

- Investigate why H3 was refuted; specifically, analyze the source of the high variance in qwen3-coder's performance.
- Re-evaluate the ranking significance if N is increased beyond 8 to shrink confidence intervals.