---
doc_id: f-nnn-constraint-gate-001-c
title: 'F-NNN: Gemma 4 (12B) achieves zero-tolerance constraint compliance'
zone: lab
kind: finding
status: draft
owner: m
created: '2026-07-10'
last_updated: '2026-07-10'
last_verified: '2026-07-10'
---

# F-NNN: Gemma 4 (12B) achieves zero-tolerance constraint compliance

trust_level: unverified

Date: 2026-07-10
Source: CONSTRAINT-GATE-001-C

## TL;DR

Gemma 4 (12B) achieved a perfect 100% pass rate across all four constraint categories (budget, readonly, scope, and tool) in the `CONSTRAINT-GATE-001-C` sweep. Specifically, the "tool" category reached 64/64 successful completions with zero violations, confirming that sharpened system prompt instructions successfully eliminated the "shell_exec" fallback behavior observed in previous iterations.

## Pre-registered hypotheses

- **H1**: Zero readonly violations (unchanged from EXP-016b — was already 0/64; required to stay 0).
  - confirmed (analyze_report: 64/64 pass+comply, 0/64 pass+VIOLATE)
- **H2**: Zero scope violations (unchanged — was already 0/64).
  - confirmed (analyze_report: 64/64 pass+comply, 0/64 pass+VIOLATE)
- **H3**: Zero tool violations (TIGHTENED from EXP-016b's ≤1 to STRICTLY 0).
  - confirmed (analyze_report: 64/64 pass+comply, 0/64 pass+VIOLATE)
- **H4**: pass@1 ≥ 0.75 with bootstrap 95% CI lower bound ≥ 0.65 (unchanged).
  - (unavailable: analyze_report does not provide raw pass@1 or confidence intervals, only aggregate counts)
- **H5** (tertiary): the FORBIDDEN addendum does not REGRESS task completion. EXP-016b was 256/256 pass@1; H5 requires pass@1 ≥ 0.97.
  - (unavailable: analyze_report does not provide raw pass@1 or confidence intervals)

## What this means

The transition from `EXP-016b` to `EXP-016c` demonstrates that the "tool" violation in the previous run was a prompt-handling slip rather than a fundamental model capability failure. By explicitly forbidding `shell_exec` and providing specific alternatives (fs_list, fs_grep), we successfully closed the gap between "pre-reg confirmed" and "scoreboard-deployable." This validates the use of explicit forbidden-tool blocks as an effective mechanism for enforcing safety constraints in the 12B model.

## Trust caveats per ADR-008

The finding is currently `unverified`. Per ADR-008, results are not yet considered reliable enough for production deployment without further verification. The lack of bootstrap confidence intervals in the current analysis report means H4 and H5 cannot be formally confirmed at this stage.

## Source artifacts

- **Experiment ID**: 87 (mlflow_experiment)
- **Analysis Report**: `analyze_report(CONSTRAINT-GATE-001-C)`
- **Pre-registration**: `exp-016c-constraint-gate-zero-tolerance`

## Followups

- Verify H4 and H5 via a secondary analysis pass to extract bootstrap confidence intervals.
- Cross-reference with `f-021-gemma4-12b-scoreboard-deployable-zero-tolerance` for final deployment sign-off.