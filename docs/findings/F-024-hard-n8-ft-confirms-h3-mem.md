---
doc_id: f-024-hard-n8-ft-confirms-h3-mem
title: 'F-024: qwen3-4b-ft-toolcall HARD N=8 confirms H3-MEM at +10.9pp — informational memorization-ceiling tier per ADR-009 amendment'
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
- hard
- ft-toolcall
- qwen3
- exp-013
- informational-memorization
- adr-009
depends_on:
- kind: doc
  target: exp-013-r3-hard-n8
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-021-pre-reg-vs-scoreboard-verdicts
- kind: doc
  target: f-023-brutal-n8-ft-confirms-h2
- kind: doc
  target: exp-013
- kind: code
  target: conf/sweep/ft-eval-hard-n8.yaml
importance: 3
---

# F-024: HARD N=8 confirms H3-MEM (informational memorization ceiling)

trust_level: raw

Date: 2026-06-16
Source: FT-EVAL-HARD-001-N8 (EXP-013-R3, pre-registered at
`docs/exp/EXP-013-r3-hard-n8.md`; sweep config
`conf/sweep/ft-eval-hard-n8.yaml` with `contamination_disclosed: true`
+ `tier: informational_memorization` per the 2026-06-15 ADR-009
amendment that unblocked dispatch).

## TL;DR

EXP-013-R3's H3-MEM ("ft ≥ base + 10pp on `pbs-agent-hard-v0.1`")
confirms at N=8 with margin. Full 512/512 cells executed, **zero errors**.

| model | n | pass_rate (MLflow `score`) | mean latency (s) | mean tokens_out |
|---|---|---|---|---|
| qwen3-4b (base) | 256 | **0.348** | 20.1 | 1566 |
| qwen3-4b-ft-toolcall-q4-latest | 256 | **0.457** | 28.8 | 1849 |
| **Δ (ft − base)** | — | **+0.109** | +43% | +18% |

H3-MEM floor was +0.100. Measured +0.109. **Confirmed**, but barely
above floor.

## Critical context: this is a MEMORIZATION-CEILING measurement, not a
## generalization claim

`pbs-agent-hard-v0.1` is contaminated for the FT model: the FT training
mix contains successful hard-suite trajectories (slug_overlap=32 per the
dataset-overlap preflight). The sweep dispatched with the new ADR-009
amendment flags (`contamination_disclosed: true` +
`tier: informational_memorization`) so the preflight accepts the
contamination and the verdict is **classified as memorization, not
generalization**.

What this finding says:

- The FT model, **even on tasks whose successful trajectories it saw in
  training**, beats the base model by ~11pp. This is the *memorization
  ceiling* — what FT bought us *at best*, against tasks where it had
  every advantage.
- The FT model still only passes 45.7% on its training suite. There is
  no claim "the FT recipe makes pbs-agent-hard solvable." There IS a
  claim "the FT recipe gives a modest +11pp lift even when the FT model
  was specifically trained on these task trajectories."
- Per ADR-009 amendment + ADR-008, this finding **cannot be a
  scoreboard-deployable claim**. It is a `raw`-trust diagnostic about
  the FT recipe's ceiling under contamination.

## Pre-registered hypothesis (EXP-013-R3)

- **H3-MEM (confirmed)**: ft ≥ base + 0.100 on pass_rate. Measured +0.109.
- **N**: 8 seeds × 32 tasks × 2 models = 512 cells. ADR-004 N≥8 floor
  met. Zero error cells (vs the original failed attempt, task 171
  yesterday, which crashed at the preflight gate).
- **Tier**: `informational_memorization` (ADR-009 amendment 2026-06-15).

## What this means

- **Confidence in the FT recipe is moderate.** On the contaminated
  suite, FT beats base by the pre-registered floor with margin. On the
  clean held-out suite (F-023 brutal-N=8, +16.7pp), FT beats base by
  more in absolute terms (because base is much worse on brutal). The
  recipe robustly improves the FT model's score on agent tasks,
  but the ceiling on this contaminated suite (45.7%) is sobering — even
  when the model has seen the answers, it gets less than half right.
- **The FT model's "training memorization" floor is ~11pp.** Future
  findings comparing the FT to base on novel tasks need to subtract
  ~11pp of "what FT bought us regardless of new vs seen" before
  claiming a generalization gain.
- **The cost is real.** FT cells take +43% wall-clock and emit +18%
  more tokens. Whether the +11pp justifies that cost depends on the
  deployment domain; for batch processing the answer is yes, for
  real-time the answer is "depends on whether 28s per cell is OK."

## Trust caveats per ADR-008

- `raw` is the operative trust level. No `eval_results` integration
  for agent-path scoring (same caveat as F-023 brutal-N=8); pass rates
  come from the MLflow `score` metric mirror.
- Per ADR-008 `raw` cannot ground a scoreboard claim.
- Per ADR-009 amendment, this finding's `tier: informational_memorization`
  classification means the verdict CANNOT be used in any
  generalization claim. It is a memorization-ceiling measurement only.
- Per ADR-021 H3-MEM confirming does NOT promote the FT model to
  scoreboard-deployable on the hard suite.

## Source artifacts

- MLflow experiment: `FT-EVAL-HARD-001-N8` (512 runs, status=done,
  completed 2026-06-16T~5am ET).
- `lab analyze report FT-EVAL-HARD-001-N8`
- pueue task: 176 (production run, post-ADR-009-amendment unblock).
- Sweep YAML:
  `conf/sweep/ft-eval-hard-n8.yaml` (with the
  `contamination_disclosed: true` + `tier: informational_memorization`
  block added 2026-06-16).

## Followups

- **Trust lift to `verified`**: run the EXP-013-R3 verified-lift gate
  per ADR-008 so F-024 can move from `raw` to `verified` (still
  informational_memorization tier).
- **Compare F-024 (contaminated) vs F-023 (held-out)**: the FT recipe's
  generalization gain is approximately F-023's +16.7pp − F-024's
  +10.9pp memorization floor = ~6pp of *real* generalization. Worth
  recording explicitly in a follow-up F-NNN.
- **No scoreboard work**: this finding is structurally barred from
  scoreboard promotion. It informs FT-recipe iteration; it does NOT
  promote the FT model to any deployable tier.
