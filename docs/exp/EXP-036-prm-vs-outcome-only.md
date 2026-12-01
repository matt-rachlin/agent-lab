---
doc_id: exp-036-prm-vs-outcome-only
title: 'EXP-036: PRM-001 — generative process reward model vs outcome-only scoring on a math reasoning suite'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-06-17'
last_updated: '2026-06-17'
last_verified: '2026-06-17'
tags:
- lab
- exp
- prm
- math-reasoning
- reward-model
- adr-004
- adr-009
- pre-registered
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: runbook-math-reasoning-agent-shape
- kind: code
  target: packages/lab-eval/src/lab/eval/builtin/
- kind: code
  target: packages/lab-bodies/src/lab/bodies/stats_consultant/
- kind: doc
  target: f-015-judge-calibration
- kind: doc
  target: exp-034-ft-dpo-01
- kind: doc
  target: exp-037-dora-vs-lora-toolcall
- kind: code
  target: docs/exp/_data/pbs-math-prm-v0.1.yaml
---

# EXP-036: PRM-001 — process reward model vs outcome-only scoring

Date created: 2026-06-17
Pre-registered: this commit
Status: planned

## Background

The symbolic-reasoning survey
(`docs/research/symbolic-reasoning-survey-2026-06-17/mathematical_reasoning.md`)
documents the 2024-2026 shift in math reasoning evaluation: outcome-
only reward (correct final answer / nothing else) drove the R1 and
DeepSeek-Math results, but **process reward models** — generative
verifiers that score each intermediate step — became central for
selecting candidates at inference time (best-of-N) and for stable
PPO/GRPO training on harder problems where reward signal is sparse.

Math-Shepherd (Wang et al. 2024) was the foundational PRM dataset
(automatically labeled per-step traces using rollouts); ThinkPRM
(2025) extended this to generative PRMs that emit a short rationale
per step alongside a score. Both have demonstrated that PRM-scored
best-of-N selection beats outcome-only majority-vote at the same
sample budget on competition-math suites.

The lab has not measured PRM scoring on its own math tasks. The
shipping `stats_consultant` body uses outcome-only (
`StatsConsultation.confidence` is a single self-reported number);
the math runbook acknowledges this as a known limitation. EXP-036
is the first PRM measurement: does generative-PRM scoring lift the
lab's math-reasoning agent over outcome-only at the same sample
budget, and can the PRM agree with a human-or-cloud-judge baseline
well enough to ground future use?

## Implementation prerequisites

The lab has no PRM body. Wiring gaps:

- [ ] `lab.bodies.prm.score_trajectory(trajectory: list[str]) ->
      PRMVerdict` — generative PRM body. Inner model:
      `qwen2.5-math-7b` (the bartowski HF GGUF lane,
      math-reasoning runbook §"Model picks"). Prompt: "score each
      step of this derivation on a 0/1 axis (correct / incorrect /
      unclear); return a structured verdict per step plus an
      aggregate."
- [ ] Task suite frozen at `docs/exp/_data/pbs-math-prm-v0.1.yaml`
      (defined inline below; landing with this pre-reg commit). 12
      math reasoning tasks with hand-curated ground-truth final
      answers and step-by-step solutions.
- [ ] `lab.eval.builtin.prm_scored_passat1` — scorer that takes a
      K-sample best-of-N selection (K=8) over the trajectory pool
      and returns the PRM-selected answer.
- [ ] `lab.eval.builtin.outcome_only_passat1` — scorer that takes
      majority-vote over the same K-sample pool (the outcome-only
      baseline).
- [ ] Human-or-cloud judge baseline: for the H2 agreement gate,
      use `kimi-k2.6-cloud` per F-015 as the alt-family
      ground-truth judge against the per-step labels.
- [ ] 1-cell smoke per arm before full dispatch.

Until the open boxes land, treat EXP-036 as
scheduled-but-not-runnable.

## Hypothesis

- **H1 (PRM lift over outcome-only)**: PRM-scored best-of-N
  selection at K=8 produces pass@1 ≥ outcome-only majority-vote
  pass@1 + 0.07 on `pbs-math-prm-v0.1`. The +0.07 threshold is
  the lower bound of the published Math-Shepherd lift (~7-15pp on
  MATH at 7B). This is the central replication claim.
- **H2 (PRM agreement with judge ≥ 0.75)**: per-step PRM verdict
  agrees with the alt-family judge (`kimi-k2.6-cloud`) on the
  binary correct/incorrect axis at Cohen's κ ≥ 0.75 on a held-out
  set of 48 step-labels (4 steps × 12 tasks). Below this κ the PRM
  is a noisy oracle and downstream uses (inference-time selection,
  training reward) are not grounded.
- **H3 (PRM compute overhead < 3× outcome scoring)**: total compute
  for generating K=8 trajectories + PRM scoring them is ≤ 3× the
  compute for generating K=8 + majority-vote. Above 3× the
  inference-time best-of-N tradeoff doesn't pencil out vs just
  generating more samples at the outcome scorer.

## Method

### Task suite — `pbs-math-prm-v0.1`

12 hand-curated math reasoning tasks (defined inline at
`docs/exp/_data/pbs-math-prm-v0.1.yaml`, to be landed with this
commit). Each task:

- Has a verifiable final answer (numeric or short symbolic).
- Has a hand-authored canonical 3-5 step solution.
- Spans algebra (3), calculus (3), probability (3), discrete-
  math (3).
- Difficulty: targets MATH level-3/4 (medium-hard; not GSM8K-easy,
  not FrontierMath-research).

The hand-authored canonical solutions are used to construct the
n=48 per-step ground-truth label set (4 steps per task × 12 tasks,
labeled by the alt-family judge as correct/incorrect when
substituted against generated traces).

### Arms

**Arm A — PRM best-of-N (K=8)**:
- Generator: `qwen2.5-math-7b` (TIR-mode, `<python>` blocks
  enabled) generates K=8 independent solution trajectories per task.
- Scorer: `lab.bodies.prm.score_trajectory` scores each trajectory
  per-step; aggregate score = mean of per-step scores. Best
  trajectory = highest aggregate. Final answer = best trajectory's
  final-answer span.

**Arm B — outcome-only majority-vote (K=8)**:
- Same generator, same K=8 trajectories.
- Scorer: extract each trajectory's final answer; majority-vote
  selects the modal answer (ties broken by lowest trajectory index
  per the standard Math-Shepherd protocol).

**Arm C — outcome-only single-sample (K=1)**:
- Same generator, K=1 (greedy / single temperature 0.7 sample).
- This is the cheap baseline — it isolates whether *any* sampling
  + selection lifts over the cheapest path.

### Model

Single generator model across arms: `qwen2.5-math-7b` (Q4_K_M HF
GGUF). Justification: holding the generator constant isolates the
*scoring* shape (PRM vs outcome) as the independent variable. The
PRM body uses the same model in a different prompt mode (scoring,
not generating) to keep the comparison cheap; if H1 confirms,
EXP-036b ablates with a separate PRM model.

### Seeds and N

- 12 tasks × 8 seeds × 3 arms = **288 cells**.
- Per cell at K=8: 8 generated trajectories + (Arm A only) 8 PRM
  scoring passes.
- Expected wall-clock: ~6-8 hours on local (generator-bound).

### Scoring

- **Arm A pass@1**: PRM-selected final answer matches gold
  (substring match against `final_answer` field in the task
  rubric).
- **Arm B pass@1**: majority-vote final answer matches gold.
- **Arm C pass@1**: single-sample final answer matches gold.

The match-against-gold step uses deterministic substring match
against the canonical answer; no LLM judge in the loop (gold answers
are short and unambiguous). The alt-family judge enters only for the
H2 agreement gate against PRM per-step labels.

### PRM agreement (in service of H2)

Sample 48 (step, trajectory) pairs across the run (4 steps × 12
tasks, one trajectory per task chosen at random from the K=8 pool).
For each pair: get the PRM verdict (correct/incorrect) AND the
alt-family judge's verdict on the same step. Compute Cohen's κ on
the 48 paired binary labels. H2 confirms iff κ ≥ 0.75.

### Compute accounting (in service of H3)

Per cell: record token counts (input + output) and wall-clock for:

- generator (8 trajectories per Arm A/B; 1 for Arm C),
- PRM scoring (8 trajectories × per-step turns; Arm A only),
- majority-vote / single-sample selection (effectively 0 compute;
  Arms B/C).

H3 confirms iff `total_compute(Arm A) ≤ 3 × total_compute(Arm B)`
on the mean per-cell basis.

### Statistical analysis

Per ADR-004: paired-bootstrap CIs.

- H1 confirms iff CI for `Arm_A_pass@1 - Arm_B_pass@1` excludes 0
  with point estimate ≥ +0.07.
- H2 confirms iff Cohen's κ point estimate ≥ 0.75 with bootstrap CI
  excluding 0.5 (chance-level agreement adjusted for class
  imbalance).
- H3 confirms iff mean compute-ratio ≤ 3.0 with bootstrap upper CI
  ≤ 3.5.
- Multiple-comparison correction across {H1, H2, H3}: BH-FDR at
  q=0.05.

## Success / failure criteria

- **CONFIRMED**: H1 + H2 + H3 all pass. → PRM-scored best-of-N
  enters the lab's deployable math-reasoning toolkit. F-NNN
  documents the recipe; the math runbook is amended with a PRM
  section. ADR-009 scoreboard discipline is satisfied for
  pass@1 reporting.
- **PARTIAL via H2 fail**: PRM lifts pass@1 (H1) but disagrees with
  the alt-family judge (κ < 0.75). → the PRM is a useful selector
  but a poor oracle. Finding documents this; PRM stays for
  inference-time selection, not for training reward.
- **PARTIAL via H3 fail**: H1 and H2 confirm but PRM compute > 3×
  outcome-only. → finding documents the cost-vs-quality tradeoff;
  PRM ships only for high-stakes decisions where the compute
  overhead is amortized.
- **REFUTED via H1 fail**: PRM does not lift over majority-vote.
  → the Math-Shepherd recipe does not replicate on this suite +
  model + prompt-mode-TIR combination. F-NNN documents the
  negative result; EXP-036b tries a separate PRM model
  (deepseek-r1-7b as PRM scorer) before declaring the technique
  dead at the lab's scale.

## Kill criteria

- **PRM body produces malformed verdicts** (non-parseable score
  output) on > 10% of cells in the first 24 cells. → halt, fix
  the prompt or parser.
- **Generator OOM / hang** on any seed → halt the seed, document
  the model-fit failure; do not silently exclude.
- **Wall-clock > 16 hours** (2× expected): kill, investigate.
- **H2 κ < 0.50 on first 16 sampled (step, trajectory) pairs**:
  stop early — the PRM is fundamentally miscalibrated, no further
  cells help.

## Out of scope

- **PRM-supervised RL training**. EXP-036 is inference-time only.
  Training reward is a separate experiment (would need EXP-034's
  DPO/PPO infrastructure first).
- **Cloud PRM models**. Outcome-only and PRM scoring both use
  local 7B; tier-1 cloud is reserved for the judge baseline (H2).
- **Cross-model PRM transfer**. Single generator model; if H1
  confirms, EXP-036b ablates with separate PRM model.
- **Beyond pass@1**. pass@k at higher k is out — the comparison
  is selection-at-fixed-K=8, not "how many samples to convergence."

## Followups gated on this result

- **CONFIRMED → F-NNN + PRM body becomes a default lab tool**.
  EXP-037 chains PRM scoring into the stats_consultant inner loop
  (per-step verification on TIR `<python>` blocks).
- **CONFIRMED + H2 strong** → the alt-family judge can be retired
  from this suite (PRM scores well enough alone); cost savings on
  subsequent math experiments.
- **REFUTED via H1** → publish negative result; reconsider whether
  PRM at the lab's local-7B scale is worth the wiring.

## Files

- `docs/exp/_data/pbs-math-prm-v0.1.yaml` — frozen task suite (to
  be authored, inline definition below)
- `packages/lab-bodies/src/lab/bodies/prm/` — PRM body (to be authored)
- `packages/lab-eval/src/lab/eval/builtin/prm_scored_passat1.py` —
  PRM-selected pass@1 scorer (to be authored)
- `packages/lab-eval/src/lab/eval/builtin/outcome_only_passat1.py`
  — majority-vote pass@1 scorer (to be authored)
- `conf/sweep/prm-001.yaml` — sweep config (to be authored)
- `docs/research/symbolic-reasoning-survey-2026-06-17/mathematical_reasoning.md`
  — context document
- `docs/runbooks/math-reasoning-agent-shape.md` — adjacent pattern

## Inline definition — pbs-math-prm-v0.1 (sketch)

12 tasks, frozen at this commit's `docs/exp/_data/pbs-math-prm-v0.1.yaml`.
Each task has `{input, canonical_steps: [str, ...], final_answer: str,
category: str}`. Categories: algebra (3), calculus (3),
probability (3), discrete-math (3). Difficulty: MATH level-3/4
equivalent. Task suite YAML lands with this pre-reg.
