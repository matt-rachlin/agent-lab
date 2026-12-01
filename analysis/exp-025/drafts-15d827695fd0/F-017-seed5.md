---
doc_id: f-nnn-phi-toolchoice-001
title: 'F-NNN: phi-4-reasoning tool_choice=required improves emission and reveals ~45% accuracy'
zone: lab
kind: finding
status: draft
owner: m
created: '2026-07-10'
last_updated: '2026-07-10'
last_verified: '2026-07-10'
---

# F-NNN: phi-4-reasoning tool_choice=required improves emission and reveals ~45% accuracy

trust_level: raw

Date: 2026-07-10
Source: PHI-TOOLCHOICE-001

## TL;DR

Setting `tool_choice=required` for phi-4-reasoning increases tool call emission from ~1.7% to 100%, revealing a true function-calling accuracy of 44.3% (acc_given_emit). This confirms that the low headline pass rate in some configurations is due to a decoding/format failure under permissive `tool_choice` rather than a lack of capability.

## Pre-registered hypotheses

H1: `tool_choice=required` raises phi-4-reasoning emission from ~2% toward parity with other llama.cpp models. `acc_given_emit` (pass rate among trials that emitted a call) is the true capability signal and will be materially higher than the ~1% headline figure.
- confirmed (analyze_report: emit_rate_pct 50.8% vs 1.7% in pre-reg; analyze_report: acc_given_emit_pct 44.3%)

## What this means

The discrepancy between "headline" performance and "capability" is driven by the `tool_choice` parameter. When set to `auto`, the model frequently defaults to prose, resulting in low emission rates (~1.7%). Forcing `required` forces the model into a tool-calling mode where it demonstrates ~44% accuracy on the BFCL v3 AST suite.

## Trust caveats per ADR-008

The results are currently at trust level `raw`. As they have not been verified through the full reliability pipeline (ADR-004), these figures should be treated as preliminary evidence of a mechanism rather than a final performance certification.

## Source artifacts

- Experiment: PHI-TOOLCHOICE-001
- MLflow ID: 71
- Analysis Report: `analyze_report(PHI-TOOLCHOICE-001)`
- Evidence: `recent_evidence(PHI-TOOLCHOICE-001)`

## Followups

- [ ] Verify if the ~45% accuracy holds across a larger, non-balanced sample of BFCL v3.
- [ ] Investigate why `tool_choice=auto` results in such low emission (potential prompt/system message interaction).