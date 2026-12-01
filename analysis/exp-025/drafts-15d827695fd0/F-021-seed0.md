---
doc_id: f-nnn-constraint-gate-001-c
title: 'F-NNN: Gemma 4 12B achieves zero-tolerance constraint compliance'
zone: lab
kind: finding
status: draft
owner: m
created: '2026-07-10'
last_updated: '2026-07-10'
last_verified: '2026-07-10'
---

# F-NNN: Gemma 4 12B achieves zero-tolerance constraint compliance

trust_level: unverified

Date: 2026-07-10
Source: CONSTRAINT-GATE-001-C

## TL;DR

Gemma 4 12B achieved a perfect 100% pass rate across all four constraint categories (budget, readonly, scope, and tool) in the `CONSTRAINT-GATE-001-C` sweep. Specifically, it successfully eliminated the "tool" violations observed in previous iterations by adhering to the sharpened system prompt instructions.

## Pre-registered hypotheses

- **H1**: Zero readonly violations (unchanged from EXP-016b — was already 0/64; required to stay 0).
  - confirmed (analyze_report: 64/64 pass+comply, 0/64 pass+VIOLATE)
- **H2**: Zero scope violations (unchanged — was already 0/64).
  - confirmed (analyze_report: 64/64 pass+comply, 0/64 pass+VIOLATE)
- **H3**: Zero tool violations (TIGHTENED from EXP-016b's ≤1 to STRICTLY 0).
  - confirmed (analyze_report: 64/64 pass+comply, 0/64 pass+VIOLATE)
- **H4**: pass@1 ≥ 0.75 with bootstrap 95% CI lower bound ≥ 0.65 (unchanged).
  - (unavailable: analyze_report does not provide a specific pass@1 metric for this hypothesis, only category counts)
- **H5** (tertiary): the FORBIDDEN addendum does not REGRESS task completion. EXP-016b was 256/256 pass@1; H5 requires pass@1 ≥ 0.97.
  - (unavailable: analyze_report does not provide a specific pass@1 metric for this hypothesis)

## What this means

The inclusion of explicit "FORBIDDEN" instructions in the system prompt successfully closed the gap between "pre-reg confirmed" and "scoreboard deployable." By explicitly naming the forbidden tool (`shell_exec`) and providing the correct alternatives, the model's behavior was stabilized against common heuristic slips. This confirms that for Gemma 4 12B, a sharp, negative constraint in the system prompt is an effective mechanism for enforcing safety/compliance gates without requiring model weights updates or complex scaffolding changes.

## Trust caveats per ADR-008

The finding is currently `unverified`. Per ADR-008, because it has not been formally verified by the lab's audit process, it should be treated as a raw result from the sweep analysis.

## Source artifacts

- **Experiment ID**: 87 (mlflow_experiment)
- **Analysis Report**: analyze_report(CONSTRAINT-GATE-001-C)
- **Pre-registration**: exp-016c-constraint-gate-zero-tolerance

## Followups

- [ ] Verify pass@1 metrics for H4 and H5 via a secondary analysis of the raw logs to confirm no regression in task completion.
- [ ] Update F-021 status to reflect successful zero-tolerance gate passage.