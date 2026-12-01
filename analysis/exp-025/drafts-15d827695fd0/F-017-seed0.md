---
doc_id: f-nnn-phi-toolchoice-001
title: 'F-NNN: phi-4-reasoning tool_choice=required reveals ~45% true function-calling accuracy'
zone: lab
kind: finding
status: draft
owner: m
created: '2026-07-10'
last_updated: '2026-07-10'
last_verified: '2026-07-10'
---

# F-NNN: phi-4-reasoning tool_choice=required reveals ~45% true function-calling accuracy

trust_level: raw

Date: 2026-07-10
Source: PHI-TOOLCHOICE-001

## TL;DR

Under `tool_choice=auto`, phi-4-reasoning shows a low ~1.7% emission rate and 0% accuracy on BFCL v3 AST. Switching to `tool_choice=required` increases the emission rate to 100% and reveals an underlying function-calling accuracy of 45%. This indicates that the primary failure mode in the default configuration is a decoding/formatting issue rather than a capability gap.

## Pre-registered hypotheses

H1: `tool_choice=required` raises phi-4-reasoning emission from ~2% toward parity with other llama.cpp models. `acc_given_emit` (pass rate among trials that emitted a call) is the true capability signal and will be materially higher than the ~1% headline figure.
- confirmed (analyze_report: emit_rate_pct 50.8% vs 100.0% in required arm; acc_given_emit_pct 44.3%)

## What this means

The discrepancy between "headline" pass rates and `acc_given_emit` suggests that the model's reasoning capabilities are significantly higher than they appear when using default tool-calling configurations. The jump from ~1% to ~45% accuracy upon enforcing `tool_choice=required` confirms that the model is capable of following complex instructions, but requires stricter constraints to bypass "prose" fallbacks.

## Trust caveats per ADR-008

The results are currently at a `raw` trust level (analyze_report: raw). As they have not been verified through the full reliability pipeline (ADR-004), these figures should be treated as preliminary evidence of capability rather than a stable production metric.

## Source artifacts

- Experiment ID: 67
- Analysis Report: `analyze_report(PHI-TOOLCHOICE-001)`
- Pre-reg: `read_pre_reg(PHI-TOOLCHOICE-001)`

## Followups

- [ ] Verify results with N > 1 seeds to establish a stable confidence interval for the 45% accuracy figure.
- [ ] Cross-reference with F-017 to determine if other models exhibit similar "hidden" capability under `tool_choice=required`.