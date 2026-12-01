---
doc_id: exp-033-v3-supervisor-deep-eval
title: 'EXP-033 v3: supervisor body deep evaluation — amend EXP-033 with prompt-revised supervisor + cross-tier model arms, gated on F-027'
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
- supervisor
- blackboard
- composition
- adr-014
- exp-033
- amendment
- pre-registered
depends_on:
- kind: doc
  target: exp-033-blackboard-vs-supervisor
- kind: doc
  target: f-027-exp-030-v1-pipeline-underperforms-verifier-overcorrection
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-021-pre-reg-vs-scoreboard-verdicts
- kind: code
  target: packages/lab-bodies/src/lab/bodies/supervisor/body.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/blackboard/blackboard_body.py
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: exp-029-cloud-model-bakeoff
- kind: doc
  target: exp-030-comp-composition-with-cloud-winners
- kind: doc
  target: f-015-judge-calibration
- kind: doc
  target: f-026-exp-029-cloud-bakeoff-preliminary
- kind: doc
  target: exp-034-ft-dpo-01
- kind: code
  target: docs/exp/_data/pbs-comp-research-v0.1.yaml
- kind: code
  target: packages/lab-eval/src/lab/eval/builtin/research_grounded_judge.py
- kind: code
  target: packages/lab-sweep/src/lab/analyze/attribution.py
---

# EXP-033 v3: supervisor body deep evaluation

Date created: 2026-06-17
Pre-registered: this commit (amendment-style; v1 is
`EXP-033-blackboard-vs-supervisor.md`, status: planned. v2 was an
in-flight prompt-revision plan that never landed as a separate
doc — this v3 supersedes the v2 plan-mode notes by being the first
fully pre-registered amendment.)
Status: planned (gated on F-027 published + the supervisor-prompt
revision shipping in `packages/lab-bodies/src/lab/bodies/supervisor/body.py`)

Per ADR-021 this is a **pre-result amendment** of EXP-033 v1 and
is therefore permitted. The v1 doc is unchanged; v3 is the
runnable pre-reg.

## Background — why v3, not v1

EXP-033 v1 (2026-06-17 planned) tests blackboard vs supervisor
head-to-head on `pbs-comp-research-v0.1` with both arms backed by
local `glm-4-9b-q4`. Two things changed between v1 and v3:

1. **F-027 landed (2026-06-17)**: EXP-030 v1 REFUTED H1 for the
   researcher → verifier shape at the cloud tier. The
   `verifier_stripped_all_citations` failure mode (118/128
   pipeline failures attributed to the verifier scrubbing
   researcher citations) is *architecturally adjacent* to the
   supervisor's "dispatch + aggregate" loop: both shapes have a
   controller that can over-correct or strip a worker's output.
   v1's supervisor body uses the same "audit and revise" prompt
   pattern that F-027 just identified as harmful at the cloud
   tier. **v1 will reproduce F-027's failure mode unchanged.**
2. **Cross-tier comparison missing in v1**: v1 only tests local-
   tier-0 (`glm-4-9b-q4`). Without a cross-tier arm we can't
   distinguish "supervisor shape is bad" from "supervisor shape
   is fine but the local 9B controller is too weak to dispatch."
   F-027 showed that the failure mode for the verifier *moved
   with the model tier* — same logic applies to the supervisor.

v3 amends EXP-033 by (a) revising the supervisor body's system
prompt before launching, mirroring the EXP-030 v2 verifier-prompt
amendment ("never delete a worker's findings; flag and aggregate,
don't replace"); and (b) adding a cloud-tier arm so the shape's
ceiling is observable.

## Implementation prerequisites

- [x] `blackboard` body shipped (commit P11c, per v1).
- [x] `supervisor` body shipped (commit P10.14, per v1).
- [x] `llm_judge_research_grounded` evaluator (per v1).
- [ ] **Supervisor prompt revision** mirroring F-027's verifier
      fix: edit
      `packages/lab-bodies/src/lab/bodies/supervisor/body.py`
      system prompt to "aggregate, do not strip; flag worker
      outputs you disagree with via `dispatch_concerns` field,
      but include all worker findings in the synthesis." This is
      the v3 prerequisite. v3 cannot dispatch without this edit.
- [ ] **Cloud-tier model lane**: confirm `glm-5.1-cloud` is
      reachable via LiteLLM with the supervisor's tool schema.
- [ ] Sweep YAML `conf/sweep/comp-bb-vs-sup-v3.yaml` keyed to the
      four arms below (v1 had two arms; v3 has four).
- [ ] 1-cell smoke per arm before full dispatch.
- [ ] EXP-029c cap-scan landed (per v1's gating) so the local
      model variants are characterized stable.

Until the open boxes land, treat EXP-033 v3 as
scheduled-but-not-runnable.

## Hypotheses

The v1 hypotheses still apply (replication direction, magnitude,
falsification). v3 adds two:

- **H1 (v1 replication, direction)**: blackboard pass-rate on
  `pbs-comp-research-v0.1` is ≥ supervisor pass-rate at the
  **same model tier** (paired-bootstrap CI excludes 0 for the
  difference). Tested at both local-tier and cloud-tier; v3 makes
  this a per-tier claim rather than a single test.
- **H2 (v1 replication, magnitude, local tier)**: at the local
  tier (`glm-4-9b-q4`), blackboard ≥ supervisor + 0.05 absolute.
  Loosened from v1's +0.13 (which was the lower bound of the
  ICLR'26 paper's reported range) because F-027 shows local-tier
  compositions score in the 0-3% range absolute — a +0.13 lift is
  not achievable from that floor. +0.05 absolute is the
  deployable-meaningful threshold.
- **H3 (cloud tier, F-027-aware)**: at the cloud tier
  (`glm-5.1-cloud`), the supervisor arm with the **revised
  prompt** does NOT exhibit F-027's stripping pathology — i.e.,
  the harness's `composition_attribution` does not show
  > 50% of failures attributed to "controller stripped worker
  output". This is a process-eval gate distinct from pass-rate;
  it confirms the prompt fix worked.
- **H4 (cross-tier sanity)**: cloud-tier supervisor pass-rate is
  ≥ local-tier supervisor pass-rate + 0.10. If cloud is no
  better than local on the same shape, the shape is bottlenecked
  by something other than controller cognition — either the
  worker bodies or the task suite. Failure of H4 is informative
  for sequencing future supervisor work.
- **H5 (negative direction, falsification)**: if cloud-tier
  blackboard *underperforms* cloud-tier supervisor by > 0.05
  (CI excludes 0), publish that finding as a **non-replication
  of the ICLR'26 claim at the cloud tier**. This is the v1 H3
  falsification arm, retained.

## Method

### Task suite

`pbs-comp-research-v0.1` — same 16 tasks. Single suite per v1.

### Models

v1 had one model (`glm-4-9b-q4`); v3 has two:

- **Local tier**: `glm-4-9b-q4` (same as v1).
- **Cloud tier**: `glm-5.1-cloud` (F-026's cloud-bakeoff winner;
  the apples-to-apples cloud comparison F-027 made on EXP-030's
  composition uses the same).

### Arms

Four arms (v1 had two):

- **Arm A — local supervisor** (`glm-4-9b-q4` controller +
  3 specialists on same model). v1's supervisor arm.
- **Arm B — local blackboard** (`glm-4-9b-q4` controller +
  3 workers on same model). v1's blackboard arm.
- **Arm C — cloud supervisor** (`glm-5.1-cloud` controller +
  3 specialists on `glm-5.1-cloud`). NEW in v3.
- **Arm D — cloud blackboard** (`glm-5.1-cloud` controller +
  3 workers on `glm-5.1-cloud`). NEW in v3.

All four arms use the v3 **revised supervisor prompt** (for
arms A + C; B + D use the unchanged blackboard).

### Tier classification

Arms A/B route through local; no cloud cost. Arms C/D route
through tier-1 per ADR-026 (cloud actor `exp033v3`, per-day
cap $40 — between EXP-029's $25 and EXP-030's $50, reflecting
that v3 has 2 cloud arms × 8 seeds × 16 tasks = 256 cloud cells).

### Scoring

`llm_judge_research_grounded` (unchanged from v1). Family-diverse
judge: `kimi-k2.6-cloud` per F-015 (to avoid GLM judging GLM in
arms C/D).

### Seeds and N

- 16 tasks × 8 seeds × 4 arms = **512 cells**.
- Local arms (A+B): ~256 cells × ~90 s/cell ≈ 6.5 hours.
- Cloud arms (C+D): ~256 cells × ~30 s/cell ≈ 2.5 hours
  (cloud is faster on synthesis-heavy tasks).
- Expected total wall-clock: ~9 hours staggered.

### Attribution (in service of H3)

Each arm A/C cell's `composition_attribution` row carries the
rule that fired:
- `supervisor_stripped_worker_output` (mirror of v1 verifier
  rule)
- `supervisor_dropped_dispatch_concerns`
- `worker_failed_dispatch`
- `supervisor_synthesis_incomplete`

H3 evaluates the share of arm-C failures attributed to the
`supervisor_stripped_worker_output` rule. If ≤ 0.50 of failures
fire this rule, H3 confirms the prompt fix worked.

### Pre-registered exclusions

Per v1 §"Pre-registered exclusions":
- LiteLLM 5xx → re-run once with same seed; if still 5xx, exclude.
- Worker OOM → exclude.
- Trajectory > 30 turns → score as failure.

### Statistical analysis

Per ADR-004: paired-bootstrap CIs at 10k bootstraps. BH-FDR over
{H1-local, H1-cloud, H2, H3, H4, H5} at q=0.05. ADR-009
scoreboard discipline: per-tier pass-rate + CI as the headline;
attribution-share table as the process gate.

## Success / failure criteria

- **CONFIRMED**: H1 (both tiers) + H2 + H3 + H4 + H5 (no
  falsification trigger). → blackboard ≥ supervisor at both
  tiers; supervisor's F-027-pattern fixed at cloud tier. F-NNN
  validates ICLR'26 direction across tiers. Both shapes
  *deployable* but blackboard preferred.
- **PARTIAL via H2 fail (magnitude undershoot)**: directions hold
  but magnitude is < +0.05 at both tiers. → ICLR'26's magnitude
  doesn't replicate at the lab's scale. Direction is preserved;
  blackboard ships with documented small-effect-size caveat.
- **PARTIAL via H3 fail**: prompt fix didn't work at cloud tier
  (supervisor still strips). → finding documents that the
  F-027 pattern is architectural to the supervisor shape, not
  fixable by prompt alone. Recommends pivot to blackboard for
  any cloud-tier deployment.
- **REFUTED via H1 (cloud tier)**: cloud-tier blackboard <
  cloud-tier supervisor at the 0.05 threshold. → ICLR'26 does
  not replicate at the cloud tier. The published claim is
  scale-dependent; finding documents this and recommends
  supervisor for cloud-tier work.
- **REFUTED via H5**: cloud-tier blackboard underperforms by
  > 0.05. → strong non-replication; finding is the
  newsworthy negative result. Publish.

## Kill criteria

- **Any spend-cap violation** in the first 32 cloud cells.
- **Wall-clock > 18 hours** (2× expected).
- **0/32 first-32 cells pass on any single arm** → kill, model/
  rubric mismatch fundamental for that arm.
- **Supervisor-stripping rule fires > 80% of arm-C failures in
  the first 64 cells** → the prompt fix didn't work; halt arm C
  and amend the prompt before continuing arm D.

## Out of scope

- **Cross-model worker compositions** (e.g., local controller +
  cloud workers). v1 noted this as future EXP-034; v3 preserves
  that scope-out.
- **Cost-per-pass GATING**. ADR-026 spend cap is operational only;
  the scoreboard gate is pass-rate per ADR-009.
- **Termination / loop control beyond max_turns=30**. Linear and
  bounded.
- **Emergent failure evaluators** (worker collusion, supervisor
  sycophancy cascade). Out for v3; v1 left these for future work.
- **Replication of EXP-030's verifier prompt fix in this exp**.
  EXP-030 v2 is its own pre-reg; v3 imports the *pattern* of
  the fix (preserve-don't-scrub) but does not test the verifier
  body.

## Followups gated on this result

- **CONFIRMED → F-NNN** validates blackboard-shape across both
  tiers; supervisor body promoted to "deployable with revised
  prompt" status. EXP-034 (planned, v1's followup) explores
  mixed-model compositions.
- **PARTIAL via H2** → publish small-effect finding; blackboard
  ships with effect-size caveat; future EXPs probe whether
  task-suite difficulty drives the magnitude gap.
- **PARTIAL via H3** → publish "F-027 pattern is architectural"
  finding; ALL controller-shaped compositions get a
  "preserve, don't scrub" prompt review before dispatch. ADR-014
  amendment likely.
- **REFUTED via H1 (cloud)** → publish non-replication finding;
  the lab's cloud-tier default for multi-agent stays supervisor,
  not blackboard, contra ICLR'26.

## Files

- `packages/lab-bodies/src/lab/bodies/supervisor/body.py` —
  prompt revision target
- `packages/lab-bodies/src/lab/bodies/blackboard/blackboard_body.py`
  — unchanged from v1
- `conf/sweep/comp-bb-vs-sup-v3.yaml` — sweep config (to author)
- `docs/exp/_data/pbs-comp-research-v0.1.yaml` — task suite (v1
  carry-over)
- `packages/lab-eval/src/lab/eval/builtin/research_grounded_judge.py`
  — scorer (v1 carry-over)
- `packages/lab-sweep/src/lab/analyze/attribution.py` — attribution
  labeler (v1 carry-over; needs supervisor-rule additions)

## Slug

Slug: `COMP-BB-VS-SUP-003` (v1 reserves -001; v2 plan-mode
reserved -002 informally; v3 is -003 by convention).
