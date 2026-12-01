---
doc_id: exp-065a-composition-bodies-reasoning-benchmark
title: 'EXP-065a: reasoning/composition body cluster — light-pass capability benchmark'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-07-05'
last_updated: '2026-07-10'
last_verified: '2026-07-05'
tags:
- lab
- exp
- agent
- composition
- reliability
- pass-caret-k
- portfolio-benchmark
depends_on:
- kind: doc
  target: adr-055-body-lifecycle-archival-policy
- kind: code
  target: scripts/exp065a_composition_bodies_benchmark.py
---
# EXP-065a: reasoning/composition body cluster — light-pass capability benchmark

Date created: 2026-07-05
Status: results landed 2026-07-05 (see § Results)
Pre-registered: this commit (ADR-004, reduced N — see § Method).

## Question

Phase A of the portfolio review (ADR-055) archived 17 bodies by static
inspection. The remaining 40 need real capability evidence before any
further keep/archive call. This EXP covers the first, largest cluster:
8 general-purpose reasoning/composition bodies that share one call shape
(a natural-language `question`/`task` in, a reasoned `final_answer` out) —
`blackboard_researcher`, `chain_of_verification`, `plan_then_execute`,
`reflective_writer`, `mixture_of_agents`, `iterated_debate`, `supervisor`,
`chain_of_agents`.

Unlike `web_operator`'s eval, these bodies don't read the web — they
compose multiple LLM calls (debate, mixture, decompose/dispatch, draft/
critique/revise) to reason toward an answer. A "sensible test" here is
closed-form reasoning problems with an objectively correct, checkable
answer — not retrieval, not citation.

## Method

**Suite** (5 items, deterministic, no retrieval needed, no contamination
risk since correctness is checkable by construction, not by recall):

| id | question | gold |
|---|---|---|
| arithmetic | "A store has 84 apples. They sell 27 in the morning and 19 in the afternoon. How many apples are left?" | 38 |
| logic_order | "Alice is taller than Bob. Bob is taller than Carol. Who is the shortest?" | Carol |
| day_of_week | "If today is Wednesday, what day of the week will it be in 10 days?" | Saturday |
| fraction_compare | "Which is larger: 7/8 or 5/6? Answer with the larger fraction." | 7/8 |
| trick_question | "A farmer has 17 sheep. All but 9 die. How many are left?" | 9 |

**Adapters** map each body's actual signature to `(question) -> answer_text`:
`blackboard_research(question=...)`, `chain_of_verification(question=...)`,
`plan_then_execute(task=...)`, `reflective_write(task=...)` (note:
`.final_draft`, not `.final_answer`), `mixture_of_agents(prompt=...,
proposer_models=[3 cross-family cloud models])`, `iterated_debate(question,
config=DebateConfig(num_debaters=2), debater_models=[2 cross-family cloud
models])`, `supervise(task=..., specialists={"general": <a plain
lab_completion-backed callable>})`, `chain_of_agents(question=...,
source_text=<the question itself, since there's no separate source doc for
these closed-form problems>)`.

**Grading**: substring match (case-insensitive) against the gold answer(s)
in the body's final answer text. **Stats**: `lab.analyze.stats.pass_at_1` +
`bootstrap_ci` (the existing, shared module — previous EXPs in this lab,
including my own EXP-061 series, reimplemented this inline; using the
canonical one this time) computed per body across all cells, plus
`pass_hat_k` (fraction of the 5 questions where ALL seeds passed) per body.

**Depth**: N=3 seeds (light pass, per the portfolio-review plan) × 5
questions × 8 bodies = 120 cells. `text-only-litellm-with-lab.yaml`
container spec (the lab's standard profile for LiteLLM-completion-only
experiments with lab code + Redis access — no bespoke spec needed).

## Hypotheses

- **H1 (per-body signal, not a pass/fail gate at this N):** report pass@1
  + bootstrap CI per body. No fixed threshold — the point of this pass is
  establishing which bodies show real signal vs which fail on
  closed-form reasoning entirely (a stronger red flag than "never
  benchmarked").
- **H2 (outlier detection):** any body scoring nears-zero across all 5
  questions at light N is a strong archive candidate for Phase C review,
  regardless of code volume or composition-pattern novelty.
- **H3:** bodies with an internal critique/revision/verification step
  (`chain_of_verification`, `reflective_writer`, `iterated_debate`) should
  not systematically underperform simpler ones (`chain_of_agents`,
  `plan_then_execute`) on closed-form problems — if they do, that's a
  concrete, worth-investigating regression in the composition pattern
  itself, not just a portfolio-curation data point.

## Results

Dispatched 2026-07-05. 120 cells, 6 errors (5%, all `ReadTimeout` from
running alongside 7 sibling Phase-B clusters concurrently — see EXP-065b/d/e/g
for the cases where concurrent dispatch materially changed a verdict; here the
error rate was low enough not to warrant a rerun).

| body | pass@1 | 95% CI | pass^k (k=5) |
|---|---|---|---|
| iterated_debate | 1.00 | [1.00, 1.00] | 1.00 |
| mixture_of_agents | 1.00 | [1.00, 1.00] | 1.00 |
| reflective_writer | 1.00 | [1.00, 1.00] | 1.00 |
| chain_of_verification | 0.87 | [0.67, 1.00] | 0.80 |
| chain_of_agents | 0.80 | [0.60, 1.00] | 0.80 |
| blackboard_researcher | 0.60 | [0.33, 0.80] | 0.40 |
| plan_then_execute | 0.53 | [0.27, 0.73] | 0.40 |
| supervisor | 0.40 | [0.13, 0.67] | 0.40 |

**H1** — clear per-body spread from 1.00 down to 0.40; no body is a
near-zero outlier, so H2's archive-flag doesn't trigger for this cluster.
**H3** (verification/critique-step bodies shouldn't systematically
underperform) — not confirmed: `chain_of_verification` and
`reflective_writer` are among the top performers, but `supervisor`
(decompose/dispatch, no internal critique) is the weakest body in the
cluster, and `plan_then_execute` (plan/execute/synthesize, no critique)
is second-weakest. The pattern is closer to "single-turn or
debate/voting compositions do better than sequential-decomposition
compositions on closed-form arithmetic/logic" than a critique-step
effect — worth a closer look before Phase C if `supervisor` or
`plan_then_execute` land near an archive boundary.

Status flip 2026-07-08: results recorded in F-043 (see findings index).
