---
doc_id: exp-079-router-e2e
title: 'EXP-079: single-vs-multi-agent router e2e — should_orchestrate over the
  pbs-agent-integration-v0.1 suite under two RouterConfigs (DEFAULT-SINGLE + an
  escalating in-EXP config), N=8, both branches exercised, every decision logged'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-07-15'
last_updated: '2026-07-23'
last_verified: '2026-07-23'
tags:
- lab
- exp
- router
- single-vs-multi-agent
- default-single
- adr-070
- exp-072
- determinism
- logging-completeness
- campaign-2026-07-14
- dispatch-gated
depends_on:
- kind: doc
  target: adr-070-single-vs-multi-agent-router
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: exp-072-orchestrator-vs-single-agent-integration
- kind: doc
  target: f-030-mas-economics-posture
- kind: doc
  target: plan-audit-remediation-campaign-2026-07-14
- kind: code
  target: packages/lab-bodies/src/lab/bodies/router/contracts.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/router/router_body.py
- kind: code
  target: scripts/exp072_orchestrator_integration.py
---

# EXP-079: single-vs-multi-agent router e2e over pbs-agent-integration-v0.1

Date created: 2026-07-15
Status: **done — CONFIRMED (H1 ∧ H2 ∧ H3), 2026-07-23.** Pre-registered at commit
`f79b4b93`; run 2026-07-23 (both configs × N=8 × 12 tasks, 192 arm-executed cells).

## Result (2026-07-23) — CONFIRMED; ADR-070 ratified

The full pre-registered matrix ran on live models (single arm `qwen3-14b-q4`;
8 escalated cells' conductor `glm-5.2-cloud`). All three seam hypotheses PASS:

- **H1 determinism** — 261 logged cells replayed offline through
  `should_orchestrate` from their `sig_*` fields reproduce the identical decision
  AND confidence for 100% (0 decision + 0 confidence mismatches). GATE (zero
  mismatches): **PASS**.
- **H2 logging completeness** — every cell carries the full flat scalar
  `RouterVerdict.to_log()` row (7 `router_*` + 9 `sig_*` keys, all scalar, no
  `None`). GATE (100% full key set): **PASS**.
- **H3 both branches** — DEFAULT-SINGLE `single` for 96/96 = 1.0; EXP-ESCALATE
  `multi` for 8/96 (`invariant` category). GATE (single-rate == 1.0 ∧
  multi-count ≥ 1): **PASS**.

Runs of record: ExpRun `d744d8f65709` (default, 96 cells, MLflow `616b907cec3d`),
`554717fc95f2` (experiment, 96 cells, MLflow `e54d1ebbcec7`); traces under
`analysis/exp-079/`. All 192 arm executions passed the hidden gate, 0 budget
breaches. Do NOT read the MLflow `verified_rate` (null field; the driver emits no
`verified` key — F-064/F-032 trap). Finding:
`docs/findings/F-071-exp-079-router-seam-contract-correct-e2e.md` (trust
`validity_passed`, importance 4). **ADR-070 ratified** (its Status ratification
clause is satisfied).

## Question

Does the ADR-070 router seam behave to contract end-to-end over a real fixture
suite? Specifically: (1) is `should_orchestrate` deterministic when replayed
offline from the logged signals; (2) is every routing decision fully logged
(`RouterVerdict.to_log()` for every cell, so the decision is reconstructable);
and (3) are BOTH branches exercisable over the same suite — the DEFAULT-SINGLE
config always selecting `single`, and an explicit escalating config able to
select `multi` — so the multi branch stays reachable behind experiment config
after EXP-072's KILL, without re-plumbing the seam.

This is the router's own validation EXP, the e2e shape ADR-070 §"End-to-end EXP
shape" specifies. It is NOT a re-test of the MAS-vs-single question (EXP-072
already returned that: multi−single = −0.333, CI95 [−0.333,−0.333], a decisive
KILL — single-agent wins). It validates the *decision layer* the KILL leaves in
place: a default-single router with an escalation seam exercised in-EXP only.

## Method

### Tier declaration (ADR-035)

| field | value |
|---|---|
| **primary_layer** | `local` (L1) for the arms; the router decision itself is `L0` (pure logic, no model call) |
| **rationale_for_not_L1** | n/a — the routed arms run under the EXP-072 harness (single arm = local maintainer body; multi arm = the 2-tier scaffold). The router node makes NO model call by contract (ADR-070 §Non-goals). |
| **rationale_for_not_L2** | n/a — the decision layer is deterministic pure logic; only the dispatched arm may reach a cloud conductor, inherited from EXP-072's config. |

### Design

For every (task, seed) cell over the `pbs-agent-integration-v0.1` suite the
driver:

1. Builds `RoutingSignals` from the task via
   `lab.bodies.router.signals_from_task_spec(TaskSpec, token_estimate=B,
   prior_pass_rate=<prior single-arm rate for this task/category>)`.
2. Calls `route(strategy="orchestration", signals=..., router_config=CFG,
   single_arm=run_single_arm, multi_arm=run_multi_arm, ...)` — the seam under
   test — under each of two configs (below).
3. Logs `RouterVerdict.to_log()` (a flat scalar dict) alongside the arm actually
   executed and its agent-invisible `integration_pytest` pass signal, so the
   routed decision can be scored post-hoc against realized per-arm pass rates
   (would the routed arm have won?).

### Configs (both branches, ADR-070 §"End-to-end EXP shape")

| config | `escalate_categories` | expected decision | branch exercised |
|---|---|---|---|
| `DEFAULT-SINGLE` (deployed / KILL default) | `frozenset()` (empty) | always `single` | single arm |
| `EXP-ESCALATE` (in-EXP only) | a non-empty set naming the suite's coupling categories, `escalate_below_pass_rate` set from EXP-072's single-arm rates | `multi` where the gate holds | multi arm |

The `EXP-ESCALATE` config is the mechanism that keeps the multi branch reachable
behind explicit experiment config on KILL; it is NEVER a deployed config. Because
EXP-072 KILLed, `EXP-ESCALATE` is a synthetic escalation config authored to
exercise the seam, not a calibrated one — the multi arm's realized pass rate is
expected to LOSE (that is the KILL result), which is exactly why the router's
*deployed* default routes every one of these cells to single.

### Matrix

- 12 suite tasks × **N=8 seeds** × 2 configs = up to 192 routing decisions.
  Every decision is logged; the arm is executed per the routed branch. Under
  `DEFAULT-SINGLE` all cells run the single arm; under `EXP-ESCALATE` the cells
  whose category/evidence gate holds run the multi arm.
- Equal-compute budget B and the >20% budget-breach void criterion are inherited
  from EXP-072 (`DEFAULT_TOKEN_BUDGET`).
- The e2e arm execution is DISPATCH-GATED (needs a live conductor model + the
  ADR-039 container). The routing-logic surface (determinism + logging
  completeness + branch reachability) is fully covered offline by the unit seam
  tests (`tests/unit/bodies/test_router_orchestration_seam.py` +
  `test_router_contracts.py`) and re-asserted here from the logged signals.

### Reliability discipline (ADR-004)

- **N = 8 seeds** per (task, config) cell.
- The router decision is deterministic, so per-seed variance in the *decision*
  is zero by contract (asserted, H1); the seeds carry the *arm* stochasticity
  used for the would-have-won post-hoc scoring.

## Hypothesis

Three seam-level predictions (no capability / performance claim):

- **H1 — determinism.** Replaying `should_orchestrate` offline from each logged
  `to_log()` signal row reproduces the identical decision, confidence, and
  reasons for 100% of cells.
  **H1 GATE:** zero mismatches across all logged cells.
- **H2 — logging completeness.** Every executed cell has a complete
  `RouterVerdict.to_log()` row (all 14 keys, all scalar, no `None`).
  **H2 GATE:** 100% of cells carry the full key set.
- **H3 — both branches exercisable.** Under `DEFAULT-SINGLE`, decision is
  `single` for 100% of cells (the KILL doctrine, provable from the empty
  `escalate_categories`); under `EXP-ESCALATE`, at least one cell routes `multi`
  (the seam is reachable).
  **H3 GATE:** `DEFAULT-SINGLE` single-rate == 1.0 AND `EXP-ESCALATE` multi-count
  ≥ 1.

3 hypotheses — no BH-FDR/multiplicity control owed (house threshold: >10).

## Contamination posture

Not applicable — this EXP trains nothing and evaluates no FT model. The routed
arms reuse the EXP-072 harness and its agent-invisible `integration_pytest`
gate; the router node makes no model call, so there is no eval/train overlap
surface at the decision layer.

## Trust lifecycle (ADR-008)

Runs enter `raw` → `validity_passed` on clean completion + an offline
determinism re-check from the frozen `to_log()` rows. `verified` requires a
second confirming run of the arm-execution leg on live models; the routing-logic
leg is deterministic and unit-covered, so its correctness does not depend on the
dispatch. The finding files at its honest ceiling and says which leg ran live.

## Scoreboard contribution (ADR-009)

Not a scoreboard row. The result ratifies ADR-070 (per its Status: "Ratified
when the frozen contract is imported by an EXP driver that exercises both
branches over a fixture suite and logs every decision to MLflow") and feeds the
DEFAULT-SINGLE doctrine's audit trail.

## Success / failure criteria

- **CONFIRMED (H1 ∧ H2 ∧ H3)**: the router seam is contract-correct end-to-end;
  ADR-070 ratifies; the multi branch is demonstrably reachable behind explicit
  config while the deployed default stays provably single. Finding files at
  importance ≤5 (a plumbing/contract-correctness result, not a capability claim).
- **H1 fails**: a non-determinism leak (clock/RNG/ordering) in
  `should_orchestrate` or `to_log()` — a contract break; halt and fix before any
  routed dispatch is trusted.
- **H2 fails**: a decision executed without a complete log row — the audit
  guarantee is broken; fix the logging seam.
- **H3 fails**: either the deployed default escaped to `multi` (a doctrine
  violation — highest severity) or the escalating config could not reach `multi`
  (the seam is dead and the next campaign cannot re-test without re-plumbing).

## Kill criteria

- **Budget-breach void** (inherited from EXP-072): >20% of executed cells breach
  B → the arm-execution leg's equal-compute comparison is VOID; the routing-logic
  legs (H1/H2/H3) still stand since they do not depend on arm pass rates.
- **Determinism mismatch** on any cell → immediate halt (H1 is a hard contract).
- **Wall-clock > 2× estimate** on the dispatched arm leg → kill and diagnose
  (the routing-logic leg is sub-second and not subject to this).

## Dispatch dependencies (must clear before the arm-execution leg)

1. Pre-reg committed + registered (slug `EXP-079`).
2. EXP-072 readout available for the `EXP-ESCALATE` config's
   `escalate_below_pass_rate` (KILL: the synthetic escalation config is used;
   no calibrated value exists by construction).
3. A live conductor model + ADR-039 container for the real arm execution (the
   same preconditions EXP-072's arms carry).
4. The routing-logic leg (H1/H2/H3 offline) has NO dispatch dependency — it runs
   from the seam + the logged signals directly.

## Out of scope

- Re-testing MAS-vs-single (EXP-072 answered it: KILL). This EXP validates the
  decision layer, not the arms' relative capability.
- Any calibrated non-empty `escalate_categories` in a DEPLOYED config — on KILL
  that stays empty everywhere but the in-EXP config (ADR-070 §Decision).
- A learned/bandit routing policy (ADR-070 non-goal v0).

## Reproduction

```bash
lab exp register docs/exp/EXP-079-router-e2e.md
# routing-logic leg (offline, no dispatch): determinism + logging + branches
/data/lab/code/.venv/bin/python -m pytest \
  tests/unit/bodies/test_router_orchestration_seam.py \
  tests/unit/bodies/test_router_contracts.py \
  tests/unit/scripts/test_exp072_router_arm.py -q
# arm-execution leg (dispatch-gated) — Seam B is the `--arms router` mode of the
# EXP-072 driver (NOT a separate script); both branches over the suite, N=8:
lab-dispatch scripts/exp072_orchestrator_integration.py -- \
  --arms router --router-config default \
  --seeds 0 1 2 3 4 5 6 7 --conductor-model glm-5.2-cloud
lab-dispatch scripts/exp072_orchestrator_integration.py -- \
  --arms router --router-config experiment --router-escalate-category invariant \
  --router-prior-pass-rate 0.417 --router-escalate-below-pass-rate 0.5 \
  --seeds 0 1 2 3 4 5 6 7 --conductor-model glm-5.2-cloud
```

## Followups gated on this result

- CONFIRMED → ADR-070 flips `proposed` → `accepted`; the seam is the ratified
  single surface calibration moves.
- A future GO campaign (a second confirming MAS win) re-uses `EXP-ESCALATE` as
  the calibration target and promotes an evidenced escalation prototype — no
  seam re-plumbing needed (the whole point of keeping multi reachable on KILL).
