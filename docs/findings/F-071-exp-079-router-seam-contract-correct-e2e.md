---
doc_id: f-071-exp-079-router-seam-contract-correct-e2e
title: >-
  F-071: EXP-079 (single-vs-multi-agent router e2e over pbs-agent-integration-v0.1,
  local qwen3-14b-q4 arms + glm-5.2-cloud conductor) — the ADR-070 router seam is
  contract-correct end-to-end. H1 determinism: 261 logged cells replayed offline
  reproduce the identical decision + confidence for 100% (0 mismatches). H2 logging:
  every cell carries the full flat scalar to_log() row, no None. H3 both branches:
  DEFAULT-SINGLE routes single for 96/96 (single-rate 1.0); EXP-ESCALATE reaches
  multi for 8/96 (multi-count ≥ 1). CONFIRMED (H1 ∧ H2 ∧ H3) → ratifies ADR-070.
  A plumbing / contract-correctness result, NOT a capability claim.
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-23'
last_updated: '2026-07-23'
last_verified: '2026-07-23'
trust_level: validity_passed
importance: 4
confidence: high
experiment_slug: EXP-079
run_ids:
- exprun-d744d8f65709
- exprun-554717fc95f2
tags:
- lab
- finding
- router
- single-agent-default
- contract-correctness
- determinism
- seam-validation
- go-kill-gate
- local
- l1-local
- qwen3-14b
- glm-5.2-cloud
- adr-070
- adr-008
- exp-079
- exp-072-harness
depends_on:
- kind: doc
  target: exp-079-router-e2e
- kind: doc
  target: adr-070-single-vs-multi-agent-router
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: f-064-exp-072-two-tier-orchestrator-did-not-beat-single
- kind: code
  target: scripts/exp072_orchestrator_integration.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/router/contracts.py
---

# F-071: EXP-079 router seam contract-correct end-to-end → ADR-070 ratified

trust_level: **validity_passed** — clean completion of the pre-registered matrix
(both configs × N=8 × 12 tasks, 192 arm-executed cells, 0 budget breaches) PLUS
the ADR-008 promotion criterion EXP-079 named: an offline determinism re-check
replaying `should_orchestrate` from the frozen `to_log()` rows. `verified` (a
second confirming arm-execution run on live models) is deliberately NOT claimed;
the routing-logic leg is deterministic and unit-covered, so its correctness does
not depend on a second dispatch. This finding files at its honest ceiling and
names which leg ran live (the full arm-execution leg — §Tier).

Date: 2026-07-23
Source: EXP-079 (`docs/exp/EXP-079-router-e2e.md`), pre-registered at commit
`f79b4b93` (ADR-004: commit = pre-registration). Reuses the EXP-072 driver
(`scripts/exp072_orchestrator_integration.py`, router arm = ADR-070 Seam B); the
router node makes NO model call by contract (ADR-070 §Non-goals).

## TL;DR — the router seam is contract-correct; ADR-070 ratifies

EXP-079 is the router's own validation EXP, NOT a re-test of the MAS-vs-single
question (F-064 already returned that KILL; single-agent wins). It validates the
**decision layer** the KILL leaves in place: a DEFAULT-SINGLE router with an
escalation seam exercised in-EXP only. All three pre-registered seam hypotheses
CONFIRMED:

- **H1 — determinism.** 261 logged cells (both configs, full run + validation
  smokes) replayed offline through `should_orchestrate` from each row's `sig_*`
  fields reproduce the **identical decision AND confidence for 100%** — 0 decision
  mismatches, 0 confidence mismatches. **GATE (zero mismatches): PASS.**
- **H2 — logging completeness.** Every executed cell carries a complete, flat,
  scalar-only `RouterVerdict.to_log()` projection (7 `router_*` keys +
  9 `sig_*` signal-input keys, all scalar, no `None`), 0 cells missing the router
  fields. **GATE (100% carry the full key set): PASS.**
- **H3 — both branches exercisable.** Under `DEFAULT-SINGLE` the decision is
  `single` for **96/96 = 1.0** of cells (provable from the empty
  `escalate_categories`); under `EXP-ESCALATE` **8/96** cells route `multi`
  (the `invariant` coupling category, ≥3 files, prior pass-rate 0.417 ≤ 0.5
  escalation gate). **GATE (single-rate == 1.0 AND multi-count ≥ 1): PASS.**

**Decision: ADR-070 is ratified.** Its Status names ratification as "the frozen
contract (`lab.bodies.router.contracts`) is imported by an EXP driver that
exercises both branches over a fixture suite and logs every decision to MLflow" —
exactly what EXP-079 does. Both MLflow runs are FINISHED (n_cells=96 each). The
DEFAULT-SINGLE production posture is provably single while the multi branch stays
reachable behind explicit experiment config on KILL, with no re-plumbing of the
seam.

## Gates & verdicts (pre-registered)

| H | Metric | Gate | Result | Verdict |
|---|---|---|---|---|
| H1 | offline-replay decision+confidence match rate | zero mismatches | 261/261 cells, 0 decision + 0 confidence mismatches | **PASS** |
| H2 | cells with full scalar `to_log()` row | 100%, no None | 192/192 arm-executed cells; 30-key rows, all scalar | **PASS** |
| H3 | DEFAULT-SINGLE single-rate ∧ EXP-ESCALATE multi-count | ==1.0 ∧ ≥1 | single 96/96=1.0 ; multi 8/96 | **PASS** |

3 hypotheses — no BH-FDR/multiplicity control owed (house threshold: >10).
Authoritative metric = the logged `router_decision` / `router_selected_arm`, NOT
the MLflow `verified_rate`.

## Do NOT read the MLflow `verified_rate` as a score (inherited F-064/F-032 trap)

Same instrumentation as EXP-072: the driver's `_trace_cell` emits no `verified`
key, so `ExpRun.record_cell` computes `bool(record.get("verified")) → False` for
every cell and MLflow shows `verified_rate = 0.0` unconditionally. This is a null
field, not a result. EXP-079's verdicts rest on the per-cell `router_decision` and
`passed` fields in the trace, not the scoreboard scalar (the F-032 "re-read the
cell-level data, not the scoreboard" lesson).

## What ran live (this is the arm-execution leg, not just the offline leg)

The full pre-registered matrix executed the routed arm for every cell on live
models: the single arm = a real `run_agent` maintainer body (`qwen3-14b-q4`,
path-confined `write_local`, scored by the agent-invisible hidden
`_eval_integration_pytest` gate); the 8 escalated `EXP-ESCALATE` cells ran the
2-tier multi arm with a `glm-5.2-cloud` conductor. All 192 arm executions passed
their hidden gate, 0 budget breaches (`DEFAULT_TOKEN_BUDGET`). The router node
itself made no model call (L0 pure logic) — its decision was made *before* each
arm ran, which is why the offline H1 replay reproduces it exactly.

## Relation to doctrine — validates the layer F-064's KILL leaves standing

F-064 KILLed the general two-tier orchestrator (multi 0.083 vs single 0.417).
EXP-079 does NOT revisit that; it proves the **router seam that operationalises the
KILL** is contract-correct: the deployed default provably routes every cell to
single, and the multi branch is reachable only behind an explicit, non-deployed
`EXP-ESCALATE` config. The `EXP-ESCALATE` arm is expected to LOSE (that is the
F-064 result) — which is exactly why the deployed default escalates on nothing.
Reinforces the single-agent-default doctrine (F-030 gate #5) at the plumbing layer.

## Tier (ADR-035)

`tier=local` (L1) for the arms — `qwen3-14b-q4` single arm on the local RTX
3080 Ti; the 8 escalated cells' conductor is `glm-5.2-cloud` (L2, inherited from
the EXP-072 harness config). The router decision node is `L0` (deterministic pure
logic, no model call).

## Trust (ADR-008) — why `validity_passed` (not `verified`)

- Pre-registered ✓, clean completion of the full matrix ✓, ADR-039 containerised
  ✓, ADR-004 N=8 declared ✓ — plus the promotion criterion EXP-079 named: an
  offline determinism re-check reproducing 100% of decisions from the frozen
  `to_log()` rows (§H1). That lifts `raw → validity_passed`.
- `verified` is NOT claimed: it would require a second confirming arm-execution
  run on live models. The routing-logic surface (H1/H2/H3) is deterministic and
  additionally unit-covered (`tests/unit/bodies/test_router_orchestration_seam.py`,
  `test_router_contracts.py`, `tests/unit/scripts/test_exp072_router_arm.py` —
  30/30 pass), so the contract-correctness claim does not depend on a re-run.

## Contamination check

**Not required.** EXP-079 trains nothing and evaluates no FT model; the router
node makes no model call, so there is no eval/train overlap surface at the
decision layer. `contamination_check: not-required`.

## Scoreboard (ADR-009)

Not a scoreboard row (a contract-correctness result, not a deployable-axis
capability). Feeds the DEFAULT-SINGLE doctrine's audit trail and ratifies ADR-070.

## Recommendations

1. **Ratify ADR-070** — flip `proposed → accepted`; the ratification clause is met.
2. **Flip EXP-079 doc status** `planned → done` and register the CONFIRMED verdict.
3. **Keep the multi branch behind `EXP-ESCALATE` only** — never a deployed config;
   the deployed `escalate_categories` stays empty.
4. **Do not read the MLflow `verified_rate`** for these runs as a score (null field).

## Source artifacts

- EXP: `docs/exp/EXP-079-router-e2e.md` (pre-reg = commit `f79b4b93`).
- Suite: `pbs-agent-integration-v0.1` (12 tightly-coupled multi-file integration
  tasks; agent-invisible hidden-pytest end-state gate).
- Driver: `scripts/exp072_orchestrator_integration.py` (router arm = ADR-070
  Seam B; `run_router_cell` → `route(strategy="orchestration", ...)`).
- Contract under test: `packages/lab-bodies/src/lab/bodies/router/contracts.py`
  (`should_orchestrate`, `RoutingSignals`, `RouterConfig`, `RouterVerdict.to_log`).
- Run-of-record (default / DEFAULT-SINGLE): ExpRun `d744d8f65709`, 96 cells,
  `analysis/exp-079/trace-d744d8f65709.jsonl`; MLflow run `616b907cec3d` (FINISHED).
- Run-of-record (experiment / EXP-ESCALATE): ExpRun `554717fc95f2`, 96 cells,
  `analysis/exp-079/trace-554717fc95f2.jsonl`; MLflow run `e54d1ebbcec7` (FINISHED).
- Offline H1 replay: `should_orchestrate` re-evaluated from every trace row's
  `sig_*` fields under the matching config — 261 cells, 0 mismatches.
- Cross-links: `docs/findings/F-064-*` (the EXP-072 KILL this seam operationalises),
  `docs/adr/ADR-070-*` (ratified here), `docs/findings/F-030-*` (single-agent
  default, gate #5).
