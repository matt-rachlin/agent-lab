---
doc_id: exp-035-stats-consultant-vs-baseline
title: 'EXP-035: STATS-CONSULT-001 — outer-generalist + inner stats_consultant (TIR) vs single-model baselines on pbs-stats-v0.1'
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
- composition
- stats
- tir
- math-reasoning
- adr-014
- pre-registered
depends_on:
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: runbook-math-reasoning-agent-shape
- kind: doc
  target: f-027-exp-030-v1-pipeline-underperforms-verifier-overcorrection
- kind: code
  target: packages/lab-bodies/src/lab/bodies/stats_consultant/
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/stats_consult.py
- kind: code
  target: packages/lab-sweep/src/lab/sweep/runner/composition_cell.py
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: exp-030-comp-composition-with-cloud-winners
- kind: doc
  target: f-015-judge-calibration
- kind: doc
  target: f-026-exp-029-cloud-bakeoff-preliminary
- kind: doc
  target: exp-036-prm-vs-outcome-only
- kind: code
  target: docs/exp/_data/pbs-stats-v0.1.yaml
- kind: code
  target: packages/lab-bodies/src/lab/bodies/stats_consultant
- kind: code
  target: packages/lab-eval/src/lab/eval/builtin
---

# EXP-035: STATS-CONSULT-001 — stats_consultant composition vs single-model baselines

Date created: 2026-06-17
Pre-registered: this commit
Status: planned

## Background

The math-reasoning-agent-shape runbook (`docs/runbooks/math-reasoning-agent-shape.md`)
documents the canonical lab pattern: an outer generalist orchestrator
delegates statistical sub-questions to an inner TIR specialist that
emits Python (scipy/numpy/statsmodels), runs it, and returns a
structured interpretation. The body
`lab.bodies.stats_consultant.consult` is shipped and wired into both
`composition_cell` (STAGE_REGISTRY) and `agent_as_tool`
(`lab.agent.tools.stats_consult`) as of the Wave 2A landing
(2026-06-17).

The hypothesis the runbook bets on — "outer generalist + inner stats
specialist beats either alone on stats-question tasks" — has not
been measured. The smoke test against EXP-029c cap-scan data
(`tests/integration/test_stats_consultant_smoke.py`) is a single
contrived sub-question; it doesn't measure generalization, doesn't
compare against a single-model baseline, and doesn't probe latency
or tool-call budget.

EXP-035 is the forcing function. It tests whether the
outer+inner composition shape produces a measurable lift on a
curated stats-question suite vs single-model arms with the same
total compute budget. This is also the first lab experiment whose
inner specialist runs a non-trivial Python-tool loop, so H2 (budget
discipline) is operationally important — a runaway tool-call loop
would invalidate the cost-axis claims in F-027 and elsewhere.

## Implementation prerequisites

The body and wiring are in tree. Remaining gaps:

- [x] `lab.bodies.stats_consultant.consult` — landed Wave 2A.
- [x] STAGE_REGISTRY entry — landed Wave 2A.
- [x] `agent_as_tool` wrapper at
      `packages/lab-agent/src/lab/agent/tools/stats_consult.py` — landed.
- [x] Task suite frozen at `docs/exp/_data/pbs-stats-v0.1.yaml`
      (14 hand-curated tasks; landed with this pre-reg commit).
- [ ] Scorer `llm_judge_stats_grounded` — rubric scorer with axes
      `test_correct` / `interpretation_correct` /
      `numerical_correct_substrings`. Mirror the
      `llm_judge_research_grounded` factory at
      `packages/lab-eval/src/lab/eval/builtin/`.
- [ ] Sweep YAML `conf/sweep/stats-consult-001.yaml` keyed to the
      three arms (Method §Arms below).
- [ ] 1-cell smoke per arm before full dispatch.
- [ ] `MathConsult` agent-type added to `composition_attribution`
      (from the math-reasoning runbook's open box) so the
      `attrib=stats_consultant` rule fires distinctly.

Until the open boxes are filled, EXP-035 is
scheduled-but-not-runnable.

## Hypothesis

- **H1 (consultant lift)**: composition arm (outer generalist + inner
  stats_consultant) pass@1 on `pbs-stats-v0.1` is ≥
  single-model-generalist baseline + 0.05 (absolute pass-rate). This
  is the runbook's central claim, made testable.
- **H2 (tool-call budget discipline)**: the inner stats_consultant
  consumes ≤ `max_tool_calls=8` tool calls per consultation in
  ≥ 95% of cells. Runaway loops would invalidate the cost-axis
  story and would surface as an operational gate failure.
- **H3 (latency overhead)**: composition arm wall-clock per cell is
  ≤ 2× single-model-generalist baseline. The runbook's selling point
  is *reliability* over speed, but a 2× ceiling is the deployable
  threshold; beyond that, generalists with direct `python_exec` are
  the better shape regardless of accuracy.
- **H4 (TIR-specialist beats generalist alone)**: composition arm
  pass@1 ≥ stats-specialist-alone-baseline + 0.03. If the inner
  specialist alone matches the composition, the outer generalist is
  not earning its keep — pivot to specialist-as-deployable.

## Method

### Task suite — `pbs-stats-v0.1`

14 hand-curated tasks at `docs/exp/_data/pbs-stats-v0.1.yaml`,
frozen at this pre-reg commit. Each task:

- Requires a statistical *decision* (which test, which arguments,
  how to interpret) rather than just executing a formula.
- Has a verifiable correct test choice + qualitative interpretation
  + numerical answer.
- Categories: test-selection (4), api-configuration (1),
  power-analysis (1), multiple-comparisons (2), bootstrap (1),
  effect-size (1), interpretation (1), post-hoc (1),
  assumption-check (1), methodology (1).

Rubric per task: `{test_correct: [...], interpretation_correct:
[...], numerical_correct_substrings: [...]}`. Scoring is the
intersection (all three axes must hit) for pass@1. The scorer
(`llm_judge_stats_grounded`, to be authored) uses a family-diverse
judge — `kimi-k2.6-cloud` per F-015 — to avoid same-family bias when
the generalist arm is a cloud GLM family.

### Arms

**Arm A — composition (outer generalist + inner stats_consultant)**:
- Outer: `glm-5.1-cloud` generalist via `agent_as_tool` wrapper.
  Tools: `{stats_consult, python_exec}`. The outer body decides
  whether to delegate to `stats_consult` or solve directly.
- Inner: `lab.bodies.stats_consultant.consult` with
  `model=qwen2.5-math-7b` (Q4_K_M HF GGUF lane per the
  math-reasoning runbook), `mode="auto"`, `max_tool_calls=8`,
  `timeout=60`.
- Composition via `agent_as_tool` (the runbook's Pattern B).

**Arm B — generalist baseline**:
- One LAR with `glm-5.1-cloud`, tools = `{python_exec}` (no
  `stats_consult`). Same tool budget as Arm A's *outer*
  (`max_turns=8`, `tool_budget=10`). Same model. The baseline
  has the same compute affordances but no specialist to delegate
  to.

**Arm C — stats-specialist alone**:
- One LAR with the inner specialist's model
  (`qwen2.5-math-7b`) called via the same `consult()` body
  *directly* against the task (no outer orchestrator). This is
  the H4 ablation arm — does the outer generalist earn its
  keep, or could the specialist solve the suite alone?

### Model picks

Outer (Arm A): `glm-5.1-cloud` — the F-026 cloud-bakeoff winner
for grounded-research, presumed to also be the strongest
generalist orchestrator at the lab's cloud-tier-1.
Inner (Arm A) + Arm C: `qwen2.5-math-7b` (the bartowski HF GGUF
lane). Justification: the math-reasoning runbook documents this as
the only local 7B math lane that accepts the tool schema and
reliably emits parseable `<python>` blocks under prompt-mode TIR.

### Seeds and N

- 14 tasks × 8 seeds × 3 arms = **336 cells**.
- Expected wall-clock: ~5-6 hours on local for Arm C, ~1-2 hours
  for Arms A/B (cloud-bound).
- Total expected: ~8 hours.
- Tier classification: Arms A/B route through tier-1 per ADR-026
  (cloud actor `exp035`, per-day cap $30 — smaller than EXP-030's
  $50 because only 2 of 3 arms are cloud-bound).

### Budget discipline (in service of H2)

The inner `stats_consultant.consult()` already caps
`max_tool_calls=8`. The runner records per-consultation tool-call
counts via `StatsConsultation.mode` + the `python_consult` tool
event stream. H2 fails if > 5% of inner consultations hit the cap
of 8 tool calls without producing a `StatsConsultation` with
non-empty `result`.

### Latency budget (in service of H3)

Per-cell wall-clock recorded in MLflow. H3 fails if the median
Arm A cell wall-clock exceeds 2× the median Arm B wall-clock.

### Scoring

`llm_judge_stats_grounded` (to be authored, mirroring
`llm_judge_research_grounded`):

- All three axes (test, interpretation, numerical) must match.
- Judge: `kimi-k2.6-cloud` (alt-family per F-015 to avoid GLM
  judging GLM in Arm A).
- Pass threshold: 0.7 across axes.

### Statistical analysis

Per ADR-004: paired-bootstrap CI on pass@1 differences. H1
confirms iff `Arm_A - Arm_B` CI excludes 0 with point estimate
≥ +0.05. H4 confirms iff `Arm_A - Arm_C` CI excludes 0 with point
estimate ≥ +0.03. Multiple-comparison correction across
{H1, H4}: BH-FDR at q=0.05.

## Success / failure criteria

- **CONFIRMED**: H1 + H2 + H3 + H4 all pass. → the stats_consultant
  composition is the lab's first deployable statistical-reasoning
  agent shape. F-NNN documents the recipe; runbook moves from
  "shape proposal" to "validated pattern."
- **PARTIAL via H4 fail**: H1 passes but specialist-alone (Arm C)
  matches the composition. → finding documents that the outer
  generalist's contribution is null on this suite; deployable is
  the specialist alone (cheaper, simpler).
- **PARTIAL via H3 fail**: lift exists but latency > 2× baseline.
  → finding documents the latency tax; the shape ships only for
  high-stakes statistical decisions (sweep verdicts, finding
  authoring) where latency is amortized.
- **REFUTED via H1 fail**: composition does not lift over single-
  model baseline. → the runbook's central claim is wrong at this
  suite/model combination. F-NNN documents the negative result;
  EXP-035b retries with a different inner-model pick (deepseek-r1-7b
  or mathstral-7b) before declaring the pattern dead.

## Kill criteria

- **Tool-call runaway**: > 20% of inner consultations hit the
  `max_tool_calls=8` cap in the first 56 cells (one arm × all
  tasks × first 4 seeds). → halt, inspect the loop; the body
  has a TIR-protocol bug.
- **Wall-clock > 16 hours** (2× expected budget): kill, investigate.
- **Cost overrun > 3× expected token budget** on Arms A/B: kill,
  investigate (likely generalist orchestrator doing unbounded
  delegations).
- **Spend-cap violation** on the `exp035` cloud actor: hard halt.
- **0/56 first-56 cells pass on Arm A**: the composition is broken
  end-to-end (wiring or rubric mismatch). Stop and amend.

## Out of scope

- **Comparison against cloud math models**. `o1-style` or
  `gpt-oss-120b` math performance is not the bar; this exp is
  about *the composition shape*, not "which model is best at math."
- **Multi-step inferential chains**. `pbs-stats-v0.1` tasks are
  single-decision; chains (bootstrap → CI → power → "rerun N?")
  are EXP-036 if H1 lands.
- **Symbolic CAS integration**. SymPy + Wolfram are out — the
  inner specialist uses scipy/numpy/statsmodels only.
- **Cost as a GATED axis**. Reported, not gated. ADR-009
  scoreboard discipline applies to *accuracy* gates only here.

## Followups gated on this result

- **CONFIRMED → F-NNN + stats_consultant gets the deployable label**
  for outer+inner statistical reasoning. EXP-036 chains the shape
  to multi-step decisions (the runbook's "should-I-rerun" pattern).
- **CONFIRMED + H4 lift large** → the outer-generalist + inner-
  specialist shape extends to the math_consult / sql_consult / code_consult
  bodies (lab.bodies.* extensions) per the runbook's
  generalization claim.
- **REFUTED via H1** → publish negative result; the runbook gets
  a "validated against EXP-035, did not replicate" note.

## Files

- `docs/exp/_data/pbs-stats-v0.1.yaml` — frozen task suite
- `packages/lab-bodies/src/lab/bodies/stats_consultant/` — inner specialist
- `packages/lab-agent/src/lab/agent/tools/stats_consult.py` —
  agent_as_tool wrapper
- `packages/lab-sweep/src/lab/sweep/runner/composition_cell.py` —
  STAGE_REGISTRY entry
- `packages/lab-eval/src/lab/eval/builtin/` — scorer to be authored
- `conf/sweep/stats-consult-001.yaml` — sweep config (to be authored)
- `docs/runbooks/math-reasoning-agent-shape.md` — context document
