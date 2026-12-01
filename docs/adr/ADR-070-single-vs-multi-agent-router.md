---
doc_id: adr-070-single-vs-multi-agent-router
title: 'ADR-070: Single-vs-multi-agent router — a thin, calibratable DEFAULT-SINGLE decision layer at the lab.bodies.router seam'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-14'
last_updated: '2026-07-23'
last_verified: '2026-07-23'
tags: [lab, adr, router, multi-agent, composition, default-single, cost-awareness, exp-072, nygard]
depends_on:
- kind: doc
  target: lab-charter
- kind: doc
  target: f-030-mas-economics-posture
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-050-hierarchical-orchestration-cloud-tier
- kind: doc
  target: adr-049-harness-design-discipline
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: exp-072-orchestrator-vs-single-agent-integration
- kind: code
  target: packages/lab-bodies/src/lab/bodies/router/contracts.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/router/router_body.py
- kind: code
  target: packages/lab-platform/src/lab/platform/composition.py
---

# ADR-070: Single-vs-multi-agent router

## Status

Accepted (2026-07-23). Originally proposed 2026-07-14, **gated on EXP-072's
GO/KILL readout** (pre-reg
`docs/exp/EXP-072-orchestrator-vs-single-agent-integration.md`). This ADR
defines the seam and the DEFAULT-SINGLE doctrine independent of that outcome;
the two outcomes differ only in how far the multi branch is allowed to travel
outside an experiment (see §Decision → *EXP-072 gate*).

**Ratification met (2026-07-23, EXP-079 / F-071).** The ratification criterion —
"the frozen contract (`lab.bodies.router.contracts`) is imported by an EXP driver
that exercises both branches over a fixture suite and logs every decision to
MLflow" — is satisfied by EXP-079 (`docs/exp/EXP-079-router-e2e.md`, CONFIRMED
H1 ∧ H2 ∧ H3): DEFAULT-SINGLE routes `single` for 96/96 cells (single-rate 1.0);
EXP-ESCALATE reaches `multi` for 8/96; every decision carries the full scalar
`RouterVerdict.to_log()` row; an offline replay of `should_orchestrate` from the
logged rows reproduces 100% of decisions (261 cells, 0 mismatches); both runs
logged to MLflow (ExpRun `d744d8f65709` default, `554717fc95f2` experiment). See
`docs/findings/F-071-exp-079-router-seam-contract-correct-e2e.md`.

**Layers-to-shipped disposition (2026-07-16, Decision O).** EXP-072 read out KILL for
the general two-tier orchestrator (multi 0.083 vs single 0.417; F-064). The router's
**DEFAULT-SINGLE posture is confirmed as the production state** and is **unchanged** by
the Compositions→SHIPPED campaign: the deployed config disables escalation and the multi
branch stays behind an explicitly-supplied experimental config. The campaign ships the
composition *primitives + evidence envelope* only; it rebuilds no multi-agent production
routing. See ADR-014 §"Amendment 2026-07-16".

## Context

The lab's roadmap milestone 4 wants a "single-vs-multi-agent router": a node
that, per task, chooses between one strong agent and a multi-agent
orchestration. Three existing threads converge on it:

* **F-030 (MAS economics posture), gates #4/#5.** Gate #4 = *adaptive /
  cost-aware routing* is the one MAS pattern the 2026 survey found with a
  consistent positive cost-accuracy slope, and it is **absent** — the
  `lab.bodies.router` stub has no calibrated confidence signal feeding it.
  Gate #5 = *single-agent strong baseline before MAS* is the survey heuristic
  the lab has already **vindicated**: F-027 lost the two-stage pipeline to the
  single agent (verifier over-correction, 92.2% attribution), and F-040 is a
  second equal-compute loss. The empirical record is unbroken: **every measured
  equal-compute MAS comparison the lab has run lost to a single strong agent.**
* **ADR-014** gives the composition graph a `router` node type but no decision
  contract for it. **ADR-050** (proposed) gives the escalation *primitive*
  (`composition.escalate_on_uncertainty`, a local→cloud gate) but explicitly
  leaves the *decision* — which task escalates, on what signal — to a caller.
* **EXP-072** built both arms (`scripts/exp072_orchestrator_integration.py`:
  `run_single_arm` REAL, `run_multi_arm` the 2-tier scaffold) over a
  single-agent-favored fixture suite (`tasks/pbs-agent-integration-v0.1/`,
  tightly-coupled multi-file changes where naive fan-out is expected to lose).
  It is the GO/KILL pre-test for the whole tiered-orchestration program.

What is missing is the thing that sits *between* a task and those arms: a
deterministic function `signals → single | multi`. Today that choice is a
hard-coded `--arms` CLI switch in the EXP driver. We need it to be a named,
testable, MLflow-logged contract so (a) the decision is auditable, (b)
calibration has exactly one surface to move, and (c) the doctrine
(DEFAULT-SINGLE, escalate only on evidence) is encoded in code, not in a
reviewer's memory.

The binding constraint is **not** cost at today's scale — F-030 measured the
whole cloud campaign at $3.26 / 7159 calls, two orders of magnitude under the
ADR-026 cap. The binding constraint is that the lab keeps *considering* MAS
without a disciplined default, and MAS keeps losing. The router encodes the
default so the burden of proof sits on the multi branch.

## Decision

**Build the router as a thin, calibratable decision layer at the
`lab.bodies.router` seam, defaulting to single-agent and escalating to
multi-agent only on explicit, configured evidence.**

Concretely:

1. **Frozen contract** — `packages/lab-bodies/src/lab/bodies/router/contracts.py`
   freezes four types + one function:
   * `RouteDecision` — `str` enum, `{single, multi}`.
   * `RoutingSignals` — a frozen dataclass of cheap, pre-dispatch task
     features (frozen field list below), each already exposed by the EXP-072
     task suite so no new measurement is needed to route.
   * `RouterConfig` — `default_branch=single`, `escalation_enabled`, and the
     numeric thresholds; **the only surface calibration may move.**
   * `RouterVerdict` — `decision + confidence + reasons + to_log()` (a flat,
     scalar-only MLflow-loggable projection).
   * `should_orchestrate(signals, *, config) -> RouterVerdict` — pure,
     deterministic, never-raises-on-unknown-fields, logs every decision.

2. **DEFAULT-SINGLE doctrine, encoded.** The v0 reference policy escalates to
   `multi` only when *all* hold: escalation enabled, the task's coupling
   category is in a **non-empty** `escalate_categories` set, a *measured*
   single-agent `prior_pass_rate` at or below threshold, and file-count above
   a floor. v0 ships `escalate_categories` **empty**, which makes the router
   provably DEFAULT-SINGLE regardless of the other knobs. Escalation is a knob
   calibration turns on with evidence, not the default state.

3. **Cost-awareness via the F-030 gate-#3 telemetry (built as campaign item
   2b.8).** The router does not re-implement cost accounting. When the
   per-stage cost-decomposition telemetry (F-030 gate #3) lands, its
   per-task/per-category cost-per-pass feeds `RouterConfig` thresholds — a weak
   *and expensive* multi arm raises the escalation bar. Until then the router
   routes on capability evidence (`prior_pass_rate`) alone and the cost axis is
   a documented open slot, not a stub.

4. **EXP-072 gate.** This ADR is armed regardless of outcome; the outcome sets
   how far `multi` may travel:
   * **GO** (multi beats single at equal compute on ≥1 coupling category,
     pre-reg CI): calibration populates `escalate_categories` +
     `escalate_below_pass_rate` from the readout, and the router may select
     `multi` — **in EXP-scoped configs only**. Deployed bodies stay
     DEFAULT-SINGLE-only until a second confirming campaign promotes the
     escalation lane (orchestrator decision 2026-07-14: one GO readout licenses
     an evidenced escalation *prototype*, not a deployed multi path — consistent
     with the gold bar "built, unproven" and the ADR-008 one-result-isn't-verified
     discipline).
   * **KILL** (multi does not beat single, or the equal-compute comparison
     voids on the >20% budget-breach criterion): `escalate_categories` stays
     empty in all deployed configs; the router is DEFAULT-SINGLE with an
     escalation seam that is **exercised in-EXP only**. The multi branch stays
     reachable behind an explicit experiment config so the next campaign can
     re-test without re-plumbing.

### Frozen `RoutingSignals` field list

Grounded in `TaskSpec` (`scripts/exp072_orchestrator_integration.py`) + the
suite CARD; every field is populated from data the suite already exposes.

| field | type | source (EXP-072 suite) |
|---|---|---|
| `file_count` | `int` | `len(TaskSpec.workspace_files)` == `len(predicate.workspace_paths)`; the N=3–5 interdependent files |
| `coupling_category` | `str \| None` | `TaskSpec.category` (rename / signature / field / bugfix / enum / schema / interface / invariant) |
| `difficulty` | `str \| None` | `TaskSpec.difficulty` ("hard" / "medium") |
| `token_estimate` | `int` | equal-compute budget B (`DEFAULT_TOKEN_BUDGET`) or a per-task override |
| `max_turns` | `int` | `TaskSpec.max_turns` |
| `tool_budget` | `int` | `TaskSpec.tool_budget` |
| `prior_pass_rate` | `float \| None` | single-arm baseline pass rate for this task/category from prior EXP-072 single cells; `None` = unmeasured. **The escalation evidence.** |
| `prompt_chars` | `int` | `len(TaskSpec.input)`; cheap task-size proxy |

Deviation from the plan's suggested names: `coupling_hint` → **`coupling_category`**
(matches `TaskSpec.category` verbatim). Beyond the four named suggestions
(`file_count`, `coupling_hint`, `token_estimate`, `prior_pass_rate`) three
directly-exposed `TaskSpec` fields were added — `max_turns`, `tool_budget`,
`prompt_chars` — for 8 total (within the 6–10 target). No invented signal has
no source.

### Decision table

| choice | decision | rejected alternative | why |
|---|---|---|---|
| Default branch | `single` | default `multi`, or no default (must choose) | F-027/F-040: every measured equal-compute MAS lost; burden of proof sits on multi |
| Decision output | `single`/`multi` enum + `confidence` + `reasons` | bare `bool` | audit + MLflow need the rationale and a graded confidence, not just a bit |
| Where the logic lives | `lab.bodies.router` (bodies pkg) | in the EXP driver, or in `composition` (platform) | router is a body-selection decision; keeping it out of platform avoids a bodies→platform policy leak (ADR-017) |
| Policy shape v0 | fixed threshold rule over signals | learned policy / bandit | no data yet; a learned policy needs the EXP-072 corpus that does not exist. Non-goal for v0 |
| Escalation default | `escalate_categories` empty → never | ship a "reasonable" non-empty set | any non-empty default asserts an un-evidenced MAS win; empty is the honest DEFAULT-SINGLE |
| `prior_pass_rate` absent | never escalates | escalate on low-confidence heuristic | no evidence, no escalation — the doctrine's whole point |
| Cost input | thresholds fed by F-030 gate-#3 telemetry (later) | router computes its own cost ledger | cost accounting already exists (`observability.cost`); router consumes, never re-implements |
| Determinism | pure fn of (signals, config) | signals include a model "confidence" call | a model call makes routing non-deterministic + costly and re-introduces the thing MAS is being judged against |
| `to_log()` shape | flat, scalar-only dict | nested dict / dataclass | MLflow params + ExpRun trace rows are scalar; flat keys drop straight in |

### End-to-end EXP shape (the 2d pre-reg will cite this)

The router's own validation EXP runs `should_orchestrate` over the full
`pbs-agent-integration-v0.1` fixture suite (12 tasks, 8 coupling categories),
N=8 seeds per pre-reg §Statistics (ADR-004), under two `RouterConfig`s: a
DEFAULT-SINGLE config (`escalate_categories` empty) and a calibrated config
populated from EXP-072's readout. For every (task, seed) cell the driver logs
`RouterVerdict.to_log()` alongside the arm actually executed and its
agent-invisible `integration_pytest` pass signal, so the router's decision can
be scored against realized per-arm pass rates post-hoc (would the routed arm
have won?). Both branches are therefore exercised over the same suite,
determinism is asserted by re-running the decision offline from the logged
signals, and the equal-compute budget-breach kill criterion (>20% of cells
breaching B voids the comparison) is inherited from EXP-072. On EXP-072 KILL,
the calibrated config equals the DEFAULT-SINGLE config and the EXP degenerates
to a routing-determinism + logging-completeness check.

## Consequences

**Positive.**
* The DEFAULT-SINGLE doctrine is executable and testable, not tribal.
* Calibration has exactly one surface (`RouterConfig`), and every decision is
  reconstructable from its logged signals — routing is auditable.
* The multi branch stays reachable behind explicit config on KILL, so the next
  campaign re-tests without re-plumbing the seam.
* No new dependency in `lab-bodies` (no mlflow import; `to_log()` is a plain
  dict the caller persists).

**Negative / costs.**
* v0 is an uncalibrated fixed-threshold rule; its thresholds are placeholders
  until EXP-072 calibrates them. A reviewer could mistake the reference policy
  for a tuned one — the docstrings and this ADR label it loudly.
* The router only routes on capability evidence until the F-030 gate-#3 cost
  telemetry lands; a weak-but-cheap vs weak-but-expensive multi arm are
  indistinguishable to v0.
* `prior_pass_rate` requires a prior single-arm run to exist; a cold task
  (never measured) is always routed `single`. This is intentional (no
  evidence → no escalation) but means the router cannot help a brand-new task.

## Non-goals (v0)

* **No learned routing policy** (no bandit, no classifier). Fixed thresholds
  only; a learned policy is a future ADR once an EXP-072-scale decision corpus
  exists.
* **No peer / cyclic multi-agent topologies.** The `multi` branch means the
  ADR-050 hierarchical shape (conductor + workers, single committer); peer
  debate / cyclic graphs are out of scope.
* **No model-call inside the router.** Routing is pure logic over cheap
  features; introducing a "confidence" model call is explicitly rejected.
* **No cost ledger in the router.** It consumes F-030 gate-#3 telemetry; it
  does not compute spend.

## Alternatives considered

* **No router, keep the `--arms` CLI switch.** Rejected: the decision stays
  un-audited and un-logged, and the doctrine lives only in a reviewer's head.
* **Router as a `composition` primitive (platform pkg).** Rejected: body
  selection is a bodies-layer concern; putting policy in platform inverts the
  ADR-017 dependency direction and couples the escalation *primitive* to a
  specific *policy*.
* **Learned/bandit policy from day one.** Rejected as a v0 non-goal: no
  decision corpus exists; premature and unfalsifiable now.
* **Default-multi with a single-agent fast-path.** Rejected: contradicts the
  entire measured record (F-027, F-040) and inverts the burden of proof.
