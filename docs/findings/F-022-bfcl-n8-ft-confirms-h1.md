---
doc_id: f-022-bfcl-n8-ft-confirms-h1
title: 'F-022: qwen3-4b-ft-toolcall BFCL N=8 confirms H1 (+18.6pp pass@1, +30.6pp pass^8 over base)'
zone: lab
kind: finding
status: active
owner: m
created: '2026-06-16'
last_updated: '2026-06-16'
last_verified: '2026-06-16'
tags:
- lab
- finding
- bfcl
- ft-toolcall
- qwen3
- exp-013
depends_on:
- kind: doc
  target: exp-013-r1-bfcl-n8
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: code
  target: packages/lab-eval/src/lab/eval/builtin/bfcl_ast_match.py
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-021-pre-reg-vs-scoreboard-verdicts
- kind: doc
  target: exp-013-r3-hard-n8
- kind: doc
  target: exp-013
importance: 6
---

# F-022: BFCL N=8 confirms ft-toolcall H1

trust_level: validity_passed

Date: 2026-06-16
Source: FT-EVAL-BFCL-001-N8 (pre-registered EXP-013-R1, plan_path=docs/exp/EXP-013-r1-bfcl-n8.md)

## TL;DR

EXP-013-R1's H1 ("ft >= base + 5pp on bfcl_ast_match") confirms at N=8 with substantial margin. Across 16,000 runs (1000 tasks × 8 seeds × 2 models, all completed):

| model | pass@1 | pass^8 | reliability_ratio | emit_rate | acc_given_emit |
|---|---|---|---|---|---|
| qwen3-4b (base) | 0.653 | 0.465 | 0.712 | 71.1% | 92.0% |
| qwen3-4b-ft-toolcall-q4-latest | 0.839 | 0.771 | 0.919 | 92.4% | 90.7% |
| **Δ (ft − base)** | **+0.186** | **+0.306** | **+0.207** | **+21.3pp** | **−1.3pp** |

The FT model wins on the reliability axis (pass^8) by an even larger margin (+30.6pp) than capability (+18.6pp pass@1) — the FT-induced gain is mostly a **stabilization** effect, not raw skill: per-task accuracy *given* the model emits a tool call is essentially unchanged (−1.3pp), but the FT model emits a call ~21pp more often. That matches the framing: BFCL's pass rate is bottlenecked on the **format/emission** decision; FT mostly fixes that decision.

## Pre-registered hypotheses (EXP-013-R1)

- **H1 (confirmed)**: `ft ≥ base + 0.05` on `bfcl_ast_match` overall pass@1. **Measured Δ = 0.186** ≫ 0.05 floor.
- **N**: 8 seeds × 1000 tasks × 2 models = 16,000 cells (ADR-004 reliability floor of N≥8 met).
- **trust_level**: `validity_passed` across 15,998/16,000 runs (the 2 `raw` runs are edge cases pending tier-bump per ADR-008).

## What this means

- **For deployability**: BFCL is one of three pre-registered ADR-009 reliability axes for the FT toolchain. With pass^8 = 0.771 the FT model **clears the ADR-004 N≥8 floor** but **falls short of the ADR-009 0.85 reliability floor**. Not deployable on BFCL alone yet.
- **For the FT recipe**: the emit-rate jump (71% → 92%) without a per-emission accuracy gain says the FT training surface is doing the right job — it teaches the model *when* to call a tool, not *how* to call one. The base model already knows how (acc_given_emit 92%); it just doesn't always emit.
- **For follow-on**: closing the remaining 8pp gap to the reliability floor likely needs either a model-size bump (qwen3-7b/14b) or a smarter emit-decision step — both follow-on EXPs worth considering.

## Trust caveats per ADR-008

- `validity_passed` is the operative trust level (no `verified` lift yet — the FT model has not yet been re-checked against an N=16 verified-lift gate).
- Per ADR-021 this is **pre-reg-confirmed** but NOT **scoreboard-deployable** (reliability axis below 0.85 floor).
- BFCL has no contamination concern for this FT model (the training mix excludes BFCL per the FT recipe), so the result is a real capability claim, not a memorization-ceiling.

## Source artifacts

- MLflow experiment: `FT-EVAL-BFCL-001-N8` (16000 runs, status=done, completed 2026-06-16T02:31:24-04)
- `lab analyze report FT-EVAL-BFCL-001-N8`
- pueue task: 173 (re-dispatch under the d9d8c5e ollama-resident-batch fix). Note: original task 145 produced the bulk of the data; 173 was a `--resume` no-op confirming idempotence.

## Followups

- Re-run with `verified` trust lift (ADR-008 transition gate) so this can ride the scoreboard.
- Author EXP for either model-size scaling (qwen3-7b/14b at the same recipe) or emit-decision augmentation.
