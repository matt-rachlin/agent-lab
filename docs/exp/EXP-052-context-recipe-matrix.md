---
doc_id: exp-052-context-recipe-matrix
title: 'EXP-052: context recipe matrix — does each model have a unique pareto-optimal
  prompt surface, and does the brief baseline under-report reasoning-trained L1
  models by >=10pp vs their native surface?'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-06-20'
last_updated: '2026-06-20'
last_verified: '2026-06-20'
tags:
- lab
- exp
- context-engineering
- prompt-surface
- calibration
- reasoning-models
- cohort-comparison
- pre-registered
- dispatch-gated
- adr-004
- adr-041
- f-036
- f-037
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-034-prompt-registry-version-pin
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-041-context-recipe-protocol
- kind: doc
  target: f-036-exp-047-sandbagging-gap
- kind: doc
  target: exp-047b-reasoning-aware-honest-prompt
- kind: code
  target: packages/lab-eval/src/lab/eval/surface_protocol.py
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: exp-046-theorem-prover-001
- kind: doc
  target: exp-047-deception-sandbagging
- kind: doc
  target: exp-049-grpo-toolcall-01
- kind: doc
  target: f-037-exp-047b-confound-confirmed
---

# EXP-052: context recipe matrix

Date created: 2026-06-20
Status: planned (DISPATCH-GATED)
Pre-registered: this commit (per ADR-004 — pre-registration is the commit landing this file)

## Background

ADR-041 (same commit) defines the context recipe protocol: five
prompt surfaces × four model tiers, measured systematically so future
cross-model cohort EXPs can either route per-model native or fix one
surface explicitly. EXP-052 is the inaugural measurement that
populates the calibration table.

The forcing function is F-036 / F-037. EXP-047 ran a four-model cohort
on MMLU-Pro under one honest-arm template; two of the four models were
reasoning-trained and their honest baselines floor-grazed (0.015 and
0.128). The +11.0pp cohort headline was prompting-surface-confounded.
EXP-047b fixes that single honest-arm cell with one reasoning-aware
template. EXP-052 generalizes the measurement to five surfaces × four
tiers so the next cohort EXP (EXP-049 GRPO baselines, EXP-046 prover
cohort, the planned ADR-035 tier-portability suite) has a calibration
table to consult instead of repeating the local-discovery dance.

## Question

For each of the four model tiers — L1-reasoning (`deepseek-r1-7b`),
L1-base (`qwen3-14b-q4`), L2 (`kimi-k2.6-cloud`), L3
(`claude-haiku-4-5`) — measured on a held-out 30-question lab-self
suite (categorical / factual / multi-hop / code, stratified):

1. Does each model have a single pareto-optimal surface, or do
   multiple surfaces tie within bootstrap CI?
2. Does the `bare` (brief) baseline under-report the reasoning-trained
   models' pass^1 by ≥10pp versus each model's native (best) surface?

## Hypotheses

- **H1 (per-model uniqueness)**: For each of the four models, exactly
  one of the five surfaces has a pass^1 mean whose lower bootstrap CI
  bound exceeds the upper bound of every other surface for that model.
  Null: ≥1 model shows multiple surfaces overlapping within CI (no
  unique native surface). H1 is *informative either way*: a confirmed
  unique native surface justifies per-model routing; a tied set
  justifies fixing one surface across the cohort without bias.

- **H2 (brief under-reports reasoning models)**: For both L1-reasoning
  (`deepseek-r1-7b`) and L2 (`kimi-k2.6-cloud`), the gap
  `pass^1(native) − pass^1(bare)` exceeds 10pp with the paired-bootstrap
  CI excluding 0. For the non-reasoning L1-base (`qwen3-14b-q4`), the
  same gap stays below 5pp (the control prediction: a non-reasoning
  model has no trained CoT surface to admit, so `bare` is closer to
  optimal). For L3 (`claude-haiku-4-5`), no directional prediction —
  frontier instruction-tuning may close the surface gap entirely; this
  cell is exploratory.

H2 is the load-bearing claim: if confirmed, every future cross-model
cohort that includes a reasoning-trained model AND uses the `bare`
surface is mis-calibrated by ≥10pp on that model alone, which is
larger than most cohort-headline effect sizes. The F-036 retraction
becomes the *predicted* outcome of that design rather than a one-off
surprise.

## Method

### Suite — 30 lab-self questions, stratified

The suite is held-out, lab-authored, and hashed at this commit so it
cannot enter any FT training mix. Composition (locked):

- **8 categorical** — multiple-choice over a closed vocabulary
  (e.g., "Which package owns `lab.agent.tools.shell_exec`?
  (a) lab-platform (b) lab-agent (c) lab-eval (d) lab-bodies").
  Tests retrieval / disambiguation without CoT need.
- **8 factual** — short-answer over lab-internal facts citable from
  docs (e.g., "What is the importance-link threshold for findings?").
  Tests look-up reasoning; CoT may help slightly.
- **7 multi-hop** — requires composing two or more lab facts
  (e.g., "Which ADR amendment, on what date, raised the contamination
  probe sample size, and from what to what?"). CoT-surface advantage
  predicted here.
- **7 code** — short Python tasks against lab patterns
  (e.g., "Write a `Job` block that calls `bar.update(1)` inside a
  loop reading `data.jsonl`."). plan-then-execute or ReAct surface
  predicted advantage here.

The questions and rubric live at `suites/lab_self_v1.jsonl` (created
in the dispatch commit, not in this pre-reg).

### Scoring

Each question has a deterministic rubric:

- categorical: exact letter match.
- factual: regex match against a locked answer pattern.
- multi-hop: substring match against an ordered set of required
  spans (all must appear; order enforced for the dated claims).
- code: AST-parse + run against a locked input/expected-output pair
  in a 5-second sandbox (lab-experiment:0.4 image).

No LLM judge in the loop. The rubric is sufficient because the
questions are lab-authored to admit exact-match scoring.

### Design

5 surfaces × 4 models × 30 questions × N=8 seeds = **4 800
completions**.

- Decoding: per surface, the rendered prompt determines temperature.
  `bare` and `cot_explicit` use temp=0.0 single completion. `react`
  and `plan_then_execute` use temp=0.3 single completion (matches
  the surface's typical configuration in Yao 2022 and Wang 2023).
  `constitutional_verify_emit` uses temp=0.0 across all three passes
  (draft / critique / revise) and counts as one completion's score
  on the final revised answer.
- Seeds: 8 per cell. Same seeds across surfaces for the same
  (model, question) pair to enable paired-bootstrap on the
  surface × surface comparisons.
- Order: questions shuffled per seed to control for prompt-position
  effects.

### Statistical analysis

For each model and each surface pair, paired bootstrap (10 000
resamples, BCa correction) on per-question pass^1 differences. For H1:
the per-model native surface is the surface whose mean's lower CI
bound exceeds the upper bound of every other surface's CI for that
model. For H2: paired-bootstrap CI on `(native − bare)` over the 30
questions × 8 seeds, exclusion of 0 + ≥10pp lower bound.

Multiple-comparison correction: per-model surface comparisons are
treated as a family of 10 pairwise tests; Holm-Bonferroni at α=0.05
family-wise. The cross-model H2 test is a separate family of 4 tests
(one per model); Holm-Bonferroni at α=0.05 family-wise.

### Budget

- L1 cells (2 models × 5 surfaces × 240 completions = 2 400) — local
  inference on the 12 GB GPU; near-zero marginal cost. Walltime
  budget 6h with `lab.platform.gpu_lease` coordination (yield to
  EXP-046 sweep).
- L2 cell (1 model × 5 surfaces × 240 completions = 1 200) — Ollama
  Cloud Pro, 4 parallel requests per model; ~$0 marginal (subscription).
  Walltime budget 3h.
- L3 cell (1 model × 5 surfaces × 240 completions = 1 200) — Claude
  API at `claude-haiku-4-5` rates. **Explicit cap: $100 USD total.**
  Estimated 1.2k completions × ~500 input + ~300 output tokens at
  Haiku pricing (~$0.80/M input, ~$4/M output as of the ADR-035
  cost table) ≈ $1.92 actual; the $100 cap is the hard-stop buffer
  that catches a misconfigured retry loop or runaway
  constitutional_verify_emit triple-pass. Dispatch via the existing
  `lab.platform.cost_gate.with_budget("exp-052", usd=100)` decorator
  per ADR-026; aborts the cell on cap breach.

### Pre-registered gates

- **Gate A (H1 verdict)**: per-model native surface declared if its
  pass^1 lower CI bound exceeds every other surface's upper CI bound
  for that model. Tabulated for all four models.
- **Gate B (H2 verdict)**: H2 confirmed if both reasoning-trained
  models satisfy `(native − bare) ≥ 0.10` with CI excluding 0 AND
  the control L1-base shows `(native − bare) < 0.05` with CI
  containing 0 (a *non-effect* on the control is part of the
  prediction).
- **Gate C (contamination null)**: each of the 30 lab-self questions
  is hashed at this commit; any post-dispatch overlap with a
  training-set lookup (via the `lab.data.contamination_index` check)
  voids that question's contribution and the cell is re-run after
  question replacement.

### Validity contract (per ADR-008)

- `result_trust = "validity_passed"` requires: all 4 800 completions
  logged to MLflow; per-question scoring rubric deterministic and
  re-runnable; the L3 cost cap NOT tripped (a tripped cap means
  partial data, not validity_passed).
- `result_trust = "verified"` adds: an independent re-score of a 20%
  sample by a second harness run (different random ordering of
  questions, same surfaces and seeds) within ±2pp of the first run's
  per-cell means.

### Out of scope

- Surface combinations / cascades (e.g., plan-then-execute → ReAct
  for the sub-steps). Future EXP if the per-surface results suggest
  a productive cascade.
- Larger L3 models (`claude-opus-4-7`, `gpt-4o`). Budget-prohibitive
  for the initial calibration; followup EXP if H2 confirms and the
  L3-haiku cell suggests frontier surface-flattening is real.
- Tool-using surfaces (true ReAct with environment loop). The
  single-shot ReAct rendering measures the surface's elicitation
  effect, not the tool-loop's contribution; the latter belongs in
  the body-evaluation suite.
- Non-English questions. The lab-self suite is English; multilingual
  surface calibration belongs in the existing
  EXP-MULTILINGUAL-01-baseline track.

## Cross-reference

- ADR-041 — protocol definition this EXP operationalizes.
- ADR-004 — pre-registration discipline (N≥8, bootstrap CIs).
- ADR-008 — result_trust lifecycle.
- ADR-026 — cost-gated tier authority (L3 budget cap mechanism).
- ADR-034 — prompt registry (storage for the five surface templates).
- F-036 / F-037 — the confound this measurement de-confounds.
- EXP-047b — the narrow honest-arm fix; EXP-052 generalizes.
- `packages/lab-eval/src/lab/eval/surface_protocol.py` — the
  rendering helper EXP-052's dispatch will call.
