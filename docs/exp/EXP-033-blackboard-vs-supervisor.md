---
doc_id: exp-033-blackboard-vs-supervisor
title: 'EXP-033: blackboard vs supervisor head-to-head on lab task suite'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-06-17'
last_updated: '2026-07-14'
last_verified: '2026-06-17'
tags:
- lab
- exp
- blackboard
- supervisor
- composition
- adr-014
- pre-registered
depends_on:
- kind: doc
  target: adr-014-composition-multi-agent
- kind: code
  target: packages/lab-bodies/src/lab/bodies/blackboard/blackboard_body.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/supervisor/body.py
- kind: doc
  target: exp-018-comp-scout-synth-research
- kind: doc
  target: exp-032-heterogeneous-judge-panel
- kind: doc
  target: exp-034-ft-dpo-01
- kind: doc
  target: f-015-judge-calibration
- kind: doc
  target: exp-033-v3-supervisor-deep-eval
- kind: doc
  target: f-040-iterated-debate-dominated-by-equal-compute
- kind: code
  target: packages/lab-platform/src/lab/platform/stage_telemetry.py
- kind: code
  target: scripts/exp059_iterated_debate.py
---

# EXP-033: blackboard vs supervisor head-to-head

Date created: 2026-06-17
Pre-registered: this commit.
Status: planned (gated on EXP-029c cap-scan landing first; uses
local-tier-0 models only — no cap concern at runtime, but the
cap-scan informs which local model variants are stable for an N=8
multi-hour sweep).

## Background

The 2026-06-16 four-agent literature survey surfaced one of the
strongest published numerical claims in the agent composition
literature:

- **ICLR'26 blackboard architecture paper** (TBD authors, paper
  `arXiv:2602.18741`) reports a **13–57% improvement** of a
  blackboard-style composition over a hierarchical
  supervisor-dispatcher on multi-step research tasks. The paper's
  task suite is heavy (mostly QA + tool use); our `pbs-comp-research-v0.1`
  is in the same regime.

The lab implements both shapes:

- **Blackboard** (`lab.bodies.blackboard.blackboard_body`): all
  workers post intermediate facts to a shared blackboard; the
  controller polls the board and decides when to halt.
- **Supervisor** (`lab.bodies.supervisor.body`): controller
  decomposes the task into subtasks, dispatches each to a
  specialist, aggregates the returns.

EXP-033 tests whether the ICLR'26 finding replicates on the lab's
task suite **with local-tier-0 models only** (the lab's
deployable-agent regime, not the paper's cloud-tier).

## Hypotheses (pre-registered)

- **H1** (replication): blackboard pass-rate on
  `pbs-comp-research-v0.1` is greater than supervisor pass-rate by
  ≥ 13% (lower bound of the paper's reported range). Paired-bootstrap
  CI for the difference excludes 0.
- **H2** (lab-specific): the gap is smaller in the lab regime than
  the paper reports — `0% < (pass_blackboard - pass_supervisor) <
  13%` is a plausible alternative, given the paper's tasks were
  more demanding. We pre-register that we expect a *direction*
  match (blackboard ≥ supervisor) regardless of magnitude.
- **H3** (negative): if blackboard *underperforms* supervisor by
  > 5% (with CI excluding 0), the lab will publish that finding as
  a non-replication. This is the falsification arm.

## Method

### Task suite

`pbs-comp-research-v0.1` — same suite EXP-018 and EXP-032 use.
16 tasks × N=8 seeds × 2 arms = 256 cells.

### Models

Each arm dispatches to its constituent bodies. Both arms use the
**same underlying model** for the workers: `glm-4-9b-q4_K_M`
(local Ollama tier-0). This isolates the *composition shape* as
the independent variable.

- **Arm A (supervisor):** `supervisor` body with 3 specialists
  (researcher, fact-checker, summarizer) — all on glm-4-9b-q4.
- **Arm B (blackboard):** `blackboard` body with the same 3
  worker roles posting to a shared board; controller is
  glm-4-9b-q4.

### Scoring

`llm_judge_research_grounded` (the EXP-018 evaluator). Same
threshold (0.7). Family-diverse judge to avoid the F-015 same-family
bias against the local glm worker (e.g., judge with kimi-k2.6-cloud).

### Sample size + statistics

N=8 seeds × 16 tasks = 128 paired observations per arm. Paired-bootstrap
CI for `pass_blackboard - pass_supervisor` at 10k bootstraps. BH-FDR
over the 3 hypotheses at q=0.05.

### Pre-registered exclusions

- Cells where the LiteLLM proxy returns 5xx → re-run once with same
  seed; if still 5xx, exclude.
- Cells where the worker model OOMs → exclude (this is a model-
  capability artifact, not a composition-shape artifact).
- Trajectory > 30 turns → cell scored as failure (avoid infinite
  loops dominating the pass-rate).

## Out of scope

- Cross-model comparison (glm-4 vs llama-3 workers) — separate exp.
- Cost-per-pass (local models cost $0 in dollars; the HAL frame
  doesn't apply — see runbook-cost-gated-tier-authority §"What
  the lab has decided we won't gate").
- Mixed-model compositions (one glm worker, one llama worker) — a
  future EXP-034 if H1/H2 land cleanly.

## Implementation prerequisites

- [x] `blackboard` body shipped (commit P11c).
- [x] `supervisor` body shipped (commit P10.14).
- [x] `llm_judge_research_grounded` evaluator shipped (EXP-018
  Phase 4).
- [ ] Sweep YAML for EXP-033 (TBD — analogous to
  `comp-research-verify-v1.yaml` but with arms keyed to the new
  bodies' factory entries).
- [ ] 1-task smoke for each arm before full dispatch.
- [ ] Confirm the family-diverse judge configuration is callable
  end-to-end (judge = kimi-k2.6-cloud).

## Expected duration

128 cells × 2 arms ≈ 256 cells × ~90 s/cell ≈ 6.5 hours wall-clock
on the local GPU. Stagger via pueue gpu group to keep one cell at
a time.

## Naming + slug

Slug: `COMP-BB-VS-SUP-001`. Experiment doc lives at
`docs/exp/EXP-033-blackboard-vs-supervisor.md`.

## Amendment 2026-07-14 — equal-compute control arm + per-stage token telemetry (campaign 2b.11; pre-result)

Per ADR-021 this is a **pre-result amendment**: neither v1 nor the v3
amendment (`EXP-033-v3-supervisor-deep-eval`) has run a cell, so amending is
permitted. All registered content above is untouched; this section only ADDS.
The additions apply to whichever design dispatches (v1 2-arm or v3 4-arm).

### 1. Equal-compute single-agent control arm (the F-040 burden-of-proof)

F-040 showed the lab's strongest composition-vs-single-agent result to date:
`iterated_debate` was **dominated by a 7-attempt OR-aggregated single-agent
control at the same compute budget** (EXP-059). Without that control, EXP-033
can only show blackboard-vs-supervisor — not whether EITHER composition beats
what the same compute buys as a plain single agent. Added arm:

- **Arm EC — equal-compute single-agent control**: the single `researcher`
  body, **7 independent attempts per cell** (attempt seeds varied), cell
  passes iff **≥1 attempt** clears the judge threshold (0.7, same
  `llm_judge_research_grounded` scoring) — OR-aggregation, implemented
  exactly per EXP-059's `_run_equal_compute_cell(n_attempts=7)` in
  `scripts/exp059_iterated_debate.py` (F-040's 7-attempt OR-aggregated
  control pattern). Same worker model as the composition arms at each tier;
  16 tasks × N=8 seeds per tier = +128 cells per tier.
- **New hypothesis H-EC (gates the composition value-add claim):** a
  composition arm may claim value-add ONLY if it beats Arm EC by ≥ 0.05
  absolute pass-rate with the paired-bootstrap 95% CI excluding 0.
  Pre-registered expectation (the F-040 prior): neither composition arm
  clears this bar. If neither does, the finding reports the composition
  question as answered against composition at equal compute — the same shape
  as F-040's negative.

### 2. Per-stage token telemetry (frozen contract, campaign lane 2b.8)

Every arm's driver records per-stage token telemetry through the **frozen**
`lab.platform.stage_telemetry` contract
(`tests/unit/platform/test_stage_telemetry_contract.py` pins the names):

- `StageTokens(stage_name, tokens_in, tokens_out, model, calls, wall_s)` per
  stage (controller / worker roles / judge / each EC attempt);
- cell aggregate `CellStageTokens(stages, tokens_in_total, tokens_out_total,
  calls_total, wall_s_total, partial)`;
- MLflow metrics under the frozen naming convention `stage.<stage_name>.<field>`
  for `STAGE_METRIC_FIELDS = (tokens_in, tokens_out, calls, wall_s)` plus the
  `stage.total.<field>` rows (`STAGE_METRIC_PREFIX = "stage."`,
  `STAGE_TOTAL_KEY = "total"`).

Telemetry also makes the equal-compute claim CHECKABLE rather than assumed:
the analysis reports Arm EC's `stage.total.tokens_out` against each
composition arm's mean. If the control lands outside **0.7×–1.3×** of a
composition arm's total output tokens, the finding must carry a named
compute-matching caveat for that comparison (attempt-count matching per
F-040 is the design; token telemetry is the audit of it).

### Bookkeeping

- No result exists; hypotheses H1–H3 (v1) / H1–H5 (v3) are unchanged. H-EC
  is additive. BH-FDR already declared (v1 §Sample size; v3 §Statistical
  analysis) now spans the added hypothesis as well — still well under the
  >10-hypothesis threshold.
- Sweep YAML(s) gain an `equal_compute_control` arm; per-stage telemetry
  fields land in `ExpRun.params`/MLflow per the contract above.
- Contamination posture, stated for the record: **not FT — contamination
  probe N/A**. EXP-033 trains nothing (the DPO string in this doc is only the
  `exp-034-ft-dpo-01` followup reference); `pbs-comp-research-v0.1` is a
  lab-authored sealed suite, never in any training mix.
