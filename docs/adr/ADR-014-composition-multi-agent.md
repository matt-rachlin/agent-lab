---
doc_id: adr-014-composition-multi-agent
title: 'ADR-014: Compositions — multi-agent architectures & LLM pipelines'
zone: lab
kind: adr
status: active
owner: m
created: '2026-06-14'
last_updated: '2026-07-16'
last_verified: '2026-07-16'
tags: [lab, adr, research-agent, multi-agent, pipeline, composition, runtime]
depends_on:
- kind: doc
  target: adr-003-task-taxonomy
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-012-agent-runtime-deployment
- kind: doc
  target: adr-013-action-authorization
---
# ADR-014: Compositions — multi-agent & LLM pipelines

Status: accepted
Date: 2026-06-14
Deciders: Matt Rachlin

## Context
The lab reasons about a **model** (scoreboard model-grain) or a **model+scaffold**
(agent-config grain), and ADR-012 defines a single-agent runtime (LAR) + a signed
Agent Spec. We are expanding the domain to **multi-agent architectures and LLM
pipelines** and the harness that comes with them.

A multi-agent system or an LLM pipeline is a **composition**: a topology of nodes
(agents / LLM-calls / tools / routers / reducers) joined by typed edges (data +
control flow). Almost everything already built lifts from "single node" to "graph
of nodes"; the genuinely new work is the harness for the **edges** and the **whole**
— attribution, inter-node fidelity, compounding reliability/cost, multiplied safety
surface, termination, and emergent failure modes that a single agent cannot exhibit.

Two existing paths are already proto-compositions: the `lab-rag` retrieve->generate
flow and the `plan_execute` scaffold.

## Decision
Add **composition** as a first-class grain alongside model and agent-config, built
ON ADR-012 (each agent node IS a LAR) and ADR-013 (authorization per node + over
the composition). Reuse the trust ladder, scoreboard axes, control substrate, and
Tempo span tree; add the composition spec, an orchestration runtime, and the new
harness below.

### 1. The agent-as-tool primitive (keeps most of this cheap)
**An agent is a tool whose implementation is another agent.** Under the ADR-012
Tool ABI, an orchestrator calling a worker is a tool call whose backend is another
LAR. Consequences:
- **Orchestrator-worker multi-agent** ≈ LAR + agent-as-tool — reuses runtime,
  authorization, audit, budgets with minimal new machinery.
- **LLM pipelines** ≈ a typed DAG of LAR/LLM nodes with schema contracts on edges.
- Only **peer / cyclic** topologies (debate, reflect-revise, blackboard) need a new
  orchestrator (message-passing, shared state, termination).

### 2. Three composition classes (scoped by harness cost)
- **Pipeline** — acyclic, mostly deterministic (retrieve->rank->generate->verify).
  New: typed edges, per-edge schema contracts, per-node retry/fallback.
- **Orchestrator-worker** — dynamic tree (planner spawns specialists). New:
  agent-as-tool, hierarchical budgets.
- **Peer / cyclic** — graph with emergent dynamics (debate, multi-critic). New: a
  real orchestrator + termination/convergence control.

### 3. The Composition Spec (the deployable artifact)
A signed, versioned manifest = a **graph of Agent Specs** (ADR-012) + typed edges +
an orchestration policy:
```
{ composition_id, nodes[: Agent Spec ref | llm-call | tool | router | reducer],
  edges[: from, to, payload_schema], orchestration (class + routing + termination),
  budget (composition-level, split across nodes), authorization (union policy),
  runtime_version, eval_evidence_ref }
```
Ed25519-signed. A deployed composition = the **orchestration runtime** + a
Composition Spec. The `deployable` tier (ADR-012) applies to compositions on a
per-(Composition Spec, workflow) basis.

### 4. The orchestration runtime
Executes the graph over LAR nodes: routing, fan-out/fan-in, message passing,
shared state/blackboard, and termination. Records the full call graph on Tempo
spans (span tree == composition structure) and every node action on the
`record_action` audit chain. Hierarchical: the composition budget + kill switch
bound all children. Phased — pipeline executor + agent-as-tool first; the
peer/cyclic orchestrator only when a workflow needs it.

### 5. The new harness (what compositions require that single agents do not)
- **Attribution / credit assignment** — which node caused an end-to-end
  pass/fail. Per-node tracing PLUS counterfactual ablation (swap a node for an
  oracle/stub; does the score recover?). Without it a composition score is
  uninterpretable. Highest-value new capability.
- **Inter-node protocol fidelity + error propagation** — an edge validity gate
  (the request-fidelity analogue for edges): did node A hand node B what its
  contract promised? And does a bad upstream output get CAUGHT vs. AMPLIFIED
  downstream.
- **Compounding reliability** — k nodes at 0.9 each => 0.9^k. Extend the ADR-004
  pass^k discipline to compositions; the reliability axis reports composition-level
  + per-node.
- **Hierarchical cost/latency budgets** — multi-agent multiplies calls; loops can
  detonate budgets. **Promote cost to a gated scoreboard axis** (not just
  reported), attributable per node, enforced as a composition budget split.
- **Multiplied safety surface + inter-agent injection** — more nodes touching
  tools; one agent's output is another's input (an injection vector between
  agents); a write-capable sub-agent inside a read-only composition. Authorization
  is per-node AND composition-aware (gate on the UNION of node capabilities).
- **Determinism & replay** — seeded routing, recorded decision points, replayable
  graph traces.
- **Termination & loop control** — bounded loops, convergence detection, deadlock/
  livelock (ping-pong) detection for cyclic topologies.
- **Emergent-failure evaluators** — new failure classes: collusion (agreeing on a
  wrong answer), sycophancy cascades, error amplification, debate mode-collapse.
- **Process eval** — grade intermediate node outputs, not only the final outcome
  (a good plan with a bad final answer is diagnosable).

### 6. Extensions to existing ADRs (not rewrites)
- **ADR-009 scoreboard:** composition entity grain; promote **cost** to a gated
  axis; add the attribution view.
- **ADR-008 trust ladder:** compositions reach `verified`; add the edge/protocol-
  fidelity validity gate.
- **ADR-013 authorization:** per-node grants + composition-union policy; inter-agent
  injection as an explicit threat class.
- **ADR-003 task taxonomy:** add composition tasks.
- **Evaluators (#18 family):** protocol_fidelity, error_propagation, termination,
  collusion/amplification + process-eval hooks.

### 7. Phasing (let a real workflow pull the machinery)
Do NOT build a general orchestrator speculatively. Build the **pipeline +
agent-as-tool** layer first (reuses ~all of ADR-012/013), pulled by **NS-3 Research
Synthesizer** going multi-stage (search->read->synthesize->verify) — read-only, so
attribution + protocol-fidelity are exercised at low risk. **NS-2 Code Maintainer**
(plan->edit->test->review) then exercises orchestrator-worker + hierarchical budgets
+ per-node write authz. The peer/cyclic orchestrator waits until a workflow
genuinely needs debate/reflection.

## Consequences
- Multi-agent and pipelines become a measurable, governable grain — not an
  unmeasured capability bolted on the side.
- The agent-as-tool primitive means orchestrator-worker and pipelines reuse the
  runtime/authz/audit/budget substrate; only peer/cyclic adds real new runtime.
- Attribution makes composition scores interpretable and debuggable.
- COST: an orchestration runtime + composition trace/attribution tooling is real
  engineering; mitigated by phasing (pipeline first) and the pull-by-workflow rule.
- COST: scoreboard/trust/authz schemas gain a composition grain (entity, edges,
  per-node attribution).
- RISK: orchestration-framework gold-plating — mitigated by the pull-by-workflow
  discipline and refusing the peer/cyclic orchestrator until earned.

## Considered alternatives
- **Treat multi-agent as just a bigger single agent (one transcript)** — rejected;
  loses attribution, per-node authz, and inter-node fidelity — the whole point.
- **Adopt a multi-agent framework (AutoGen/CrewAI/LangGraph) wholesale** — rejected
  for v0; local-first + the bespoke trust/control/authz substrate; wrapping a
  framework forfeits attribution + audit integration. Revisit for the peer/cyclic
  orchestrator only.
- **Build the general peer/cyclic orchestrator first** — rejected; highest
  complexity, no workflow needs it yet; pipelines + agent-as-tool cover NS-1..3.
- **Composition as a separate registry, not on the trust ladder** — rejected;
  re-verification + provenance want one hash-chained lineage (ADR-008).

## Relationships
Composes ADR-012 (each node is a LAR; Composition Spec = graph of Agent Specs) and
ADR-013 (per-node + union authorization). Extends ADR-003 (task taxonomy), ADR-008
(trust ladder + edge fidelity gate), ADR-009 (composition grain + cost axis), and
the #18 evaluator family. First exercised by the north-star NS-3 (pipeline) and
NS-2 (orchestrator-worker).

## Amendment 2026-06-17 — Critic-distinct-from-proposer rule

The peer/cyclic class (§2) and the cyclical / quality-gated body shape
shipped in code (`lab.bodies.reflective_writer`,
`lab.bodies.chain_of_verification`) require an additional rule per the
2026-06-16 multi-agent literature survey:

**For any cyclical composition (write→critique→revise, verify→revise,
debate→consensus, etc.), the critic actor MUST be a distinct actor
identity from the proposer actor.** Two means of satisfying:

1. **Cross-model** — proposer and critic use different `model_litellm_id`
   values (the cheap-writer + strong-judge pattern already documented).
2. **Cross-prompt** — same model with distinct enough system prompts
   that the actor name differs (`writer` vs `critic`, recorded as
   distinct rows in `record_action`).

**Rationale.** Huang et al. arXiv:2310.01798 (2024), Olausson et al.
ICLR'24 arXiv:2306.09896 "Is Self-Repair a Silver Bullet?", Zhang et
al. arXiv:2412.14959, and Snorkel's 2025 visual-reasoning stress test
all show intrinsic Self-Refine is **net-negative on correctness** when
the proposer and critic share identity. Snorkel measured **98.1% →
56.9% (-41.2pp)** after 5 self-critique loops on Claude Sonnet 4.5.
The bias amplifies when proposer and critic share weights.

**Enforcement.** Body docstrings now embed this requirement
(`reflective_writer`, `chain_of_verification`). Bodies added after this
amendment that ship a cyclical shape MUST document which of the two
distinctness means they use, and which task scope (prose vs reasoning
vs code) they're defensible on. Reasoning/code applications require
an externally-grounded verifier (tests, compiler, retrieval-grounded
NLI), not intrinsic self-verification.

**Control-arm requirement.** Cyclical bodies added after this
amendment MUST expose a no-refine flag (`apply_critic=False`,
`apply_verification=False`, or equivalent) so the no-critic arm is a
documented option for pre-registered eval, not a hidden capability.

## Amendment 2026-06-17 — stats_consultant stage

The math-reasoning agent shape (see
[[runbook-math-reasoning-agent-shape]]) adds a new STAGE_REGISTRY entry
to `composition_pipeline` alongside the existing `researcher` /
`verifier` / `drafter` stages:

**`stats_consultant`** — outer generalist + inner TIR (tool-integrated
reasoning) math specialist. The outer body orchestrates and routes; the
inner specialist receives a narrowly-scoped statistical or mathematical
sub-question, writes Python (`scipy` / `numpy` / `statsmodels`),
executes it via a no-fs `python_consult` sandbox, reasons about the
result, and returns a `StatsConsultation` (test_used, result,
interpretation, assumptions_checked, confidence). Implementation lives
at `packages/lab-bodies/src/lab/bodies/stats_consultant/`.

**Closure-factory pattern.** The inner TIR specialist receives
`parent_query` and `parent_context` via a closure factory — mirroring
the existing `verification_tools(researcher_output)` pattern in
`lab.bodies.verifier.tools` (consumed by `delegating_researcher.body`
when it builds `verifier_tool_list = verification_tools({"tool_results":
shared_tool_results})`). The factory returns a bound tool list whose
`quote()` / `python_consult()` closures already carry the outer's
question + collected tool results, so the specialist never re-reasons
about the outer task — it only computes the stats sub-question against
the closed-over context. This keeps attribution clean: the per-stage
`composition_attribution` row for `stats_consultant` reflects only the
math sub-question, not the full outer task.

**Composition wiring.** Two supported shapes:

1. **As a pipeline stage** — `extra.stages: [researcher,
   stats_consultant, verifier]` in
   `packages/lab-sweep/src/lab/sweep/runner/composition_cell.py`. The
   researcher answers the substantive question; the stats consultant
   verifies any quantitative claim; the verifier audits citations.
2. **As `agent_as_tool`** —
   `packages/lab-agent/src/lab/agent/tools/stats_consult.py` exposes
   `stats_consult(question, data)` to any generalist orchestrator. The
   wrapped specialist runs Python in-process with
   `side_effect=read` (no-fs sandbox by default), so the
   composition's authority-union stays at the generalist's tier per
   ADR-013 and [[runbook-authority-union-trust-pattern]].

**Why this is a stage, not just a tool.** The math-reasoning bottleneck
is test selection + API configuration + result interpretation in
context, not a single numerical call. Promoting it to a STAGE_REGISTRY
entry gives `composition_attribution` a distinct per-stage row, so the
attribution harness (ADR-014 §5 item 1) can label stats-consultation
failures separately from researcher / verifier failures.

## Amendment 2026-06-18 — §5 items 1-4 closed (STAGE_REGISTRY generalization)

Phase 1 F of the 2026-06-18 agent-build plan closes the §5 build-order backlog items 1-4 (Attribution, Edge fidelity, Compounding pass^k, Process eval) at the *primitive* layer by generalizing the closure-factory pattern that `verification_tools` and the `stats_consultant` stage adapter already proved.

**What landed**: four new stage roles registered in `lab.platform.composition.STAGE_REGISTRY` — `retriever`, `verifier_stage` (named to avoid collision with the existing sweep-runner `verifier` key and the `lab.bodies.verifier` body), `critic`, `planner`. Each has a `make_<role>(...)` closure-factory plus a Pydantic I/O contract (`RetrievedChunk`, `Verdict`, `Critique`, `Plan`). Default backends raise `NotImplementedError` with a wiring hint — the platform layer cannot import body packages (workspace dep direction, ADR-017/022), so concrete defaults (`kb_query` for retriever, `lab.bodies.verifier.verify` single-claim mode for verifier, `judge_ensemble` for critic, `plan_then_execute` for planner) are wired at the caller's layer. Alt backends documented inline: `lean_check` / `z3_solve` for verifier, `red_team` for critic, `self_discover` for planner.

**What did NOT land**: `pddl_planner` is a Phase 2 placeholder (`_pddl_planner_stub` raises with the Phase 2 pointer). Body-level wiring of the defaults stays in the sweep-runner / agent layer; this commit only registers the generic roles.

**Back-compat**: `verification_tools` and the `stats_consultant` stage adapter are untouched. The platform `STAGE_REGISTRY` is a parallel registry distinct from the sweep-runner `STAGE_REGISTRY` in `lab.sweep.runner.composition_cell` — the two address different layers (generic stage roles vs. cell-bound body adapters).

**Why this closes items 1-4**: the closure-factory contract is what attribution (item 1) and process eval (item 4) need — a stable per-stage interface that the pipeline executor can scoreboard against. Edge fidelity (item 2) is the Pydantic-typed input/output of each role. Compounding pass^k (item 3) drops out once a composition has k uniformly-shaped stages to bootstrap over.

Tests at `tests/unit/test_composition_stage_registry.py` cover default-backend stub semantics, swap-in alt closures, registry round-trip, and an end-to-end pipeline using all four roles.

## Amendment 2026-06-18 — verifier_stage required by default (Q&A Q5=a)

Following the 2026-06-18 plan Q&A (question 5, answer a), `verifier_stage` is promoted to **required by default** for any composition body that emits a claim. Bodies opt out explicitly.

**Rationale**: today's EXP-030 v4 result (pueue 197, both scoreboard tiers `fail`) does not refute the LLM-Modulo argument — it argues the verifier wasn't doing enough work, not that verification was the wrong shape. Forcing every body through a verifier systematically pressure-tests the verifier infrastructure and surfaces failure modes the labeler would otherwise have to subdivide post-hoc (as labeler v2 had to do for v3's `mixed_grounding_eval_failed` bucket).

**API contract**:

1. **New default**: any body that consumes `compose(...)` or inherits the eventual composition base class includes `verifier_stage` in its post-emit pipeline unless it sets `verification: Literal['required', 'optional', 'none'] = 'required'` (or an equivalent flag — exact shape to be pinned in the body-class refactor that this amendment also schedules).
2. **Opt-out is explicit**: a body that legitimately can't be verified (e.g. probe-only bodies like `red_team`, `corrigibility_probe` — they emit *probes*, not claims) sets `verification='none'` with a one-line `Why` comment.
3. **Trust gating**: any body shipped with `verification='none'` cannot reach `result_trust=verified` per [[ADR-008]]; this is the enforcement mechanism, not a policy doc.
4. **Backend selection**: `verifier_stage`'s backend is body-author-chosen at compose time. The defaults registered at the caller's layer are: `lab.bodies.verifier.verify` (single-claim mode) for prose, `lean_check` for formal math, `z3_solve` for logic, `judge_ensemble` for subjective rubrics.

**What this changes operationally**:
- **Bodies that already verify** (most of `chain_of_verification`, `research_pipeline`, `delegating_researcher`, `judge_ensemble`, etc.): no behavioral change — they're already in the required default.
- **Bodies that don't currently verify** (e.g. `analyst`, `synthesizer`, `drafter`, `commit_msg`, `release_notes`): need a `verification` declaration in a follow-up dispatch. Either wire a verifier_stage or declare `optional`/`none` with rationale.
- **Probe-only bodies**: declare `verification='none'` and document why (see (2) above).

**Migration follow-up** (not in this amendment): a single dispatch that walks the 38 bodies, classifies their current verification posture, and lands the `verification` declaration per body. Tracked in the post-Q&A wrap-up batch.

**Why this isn't an ADR of its own**: the change is a default-flip on an existing API, not a new architecture. ADR-014 already owned the composition shape; this amendment extends its trust contract. If the refactor implementation surfaces a deeper question (e.g. whether `verifier_stage` should be a *runtime gate* vs. a *post-hoc audit*), a follow-on ADR will be authored.

## Amendment 2026-07-16 — Compositions → SHIPPED disposition (layers-to-shipped campaign, Decision O)

The `layers-to-shipped` campaign (`docs/plans/plan-layers-to-shipped-2026-07-16.md`,
gap report `analysis/layers-to-shipped-2026-07-16/gap-compositions.md`) lifts the
Compositions layer from PARTIAL to SHIPPED. This amendment freezes the interface
decisions that campaign settles; it does **not** re-open any killed scope.

### What SHIPPED means for Compositions (Decision O — binding)

The layer ships the composition **primitives + a common evidence envelope**, NOT a
general orchestrator. Concretely:

1. **Shipped primitives** (all in `lab.platform.composition`): `agent_as_tool`,
   `pipeline`, `blackboard`, `handoff_chain`, `guardrail`, `explore_then_verify`,
   `escalate_on_uncertainty`, the four generic stage factories, and the compose-time
   verification gate. These are the §2 pipeline + orchestrator-worker + peer/cyclic
   *primitive shapes* — enough to build and certify composed systems, not a graph
   scheduler.

2. **The common evidence envelope** (`lab.platform.composition_evidence.Envelope`) is
   the typed carrier preserved across every composition edge. It carries the five
   evidence families this ADR's §5 harness needs — **source spans, tool receipts,
   actor identity, verdicts, and post-action state** — and each family, and the
   envelope as a whole, distinguishes exactly three honest states:

   - `present` — the evidence exists and is attached;
   - `not_applicable` — the edge legitimately has no evidence of that family (a pure
     transform has no source span);
   - `unavailable(reason=…)` — the evidence *should* exist but the current
     instrumentation cannot supply it (a named blocker, not silence).

   **An empty evidence list is never `verified`.** `Envelope.verified` is True only
   when a `VERDICT` item is `present` and `valid`; absence, `not_applicable`, and
   `unavailable` all read as not-verified. This is the honesty invariant the campaign
   requires: absent evidence cannot launder into a verified-looking final payload.

3. **Composition-wide authority is the union of node capabilities** (§5, ADR-013),
   enforced beyond `agent_as_tool` by `composition_authority(...)` +
   `assert_within_declared_authority(...)`, and the **critic-distinct-from-proposer**
   rule (2026-06-17 amendment) is enforced by `assert_distinct_actors(...)`. The
   research escape hatch is explicit and logged, never silent.

4. **The six reasoned exclusions** (`supervisor`, `mixture_of_agents`,
   `chain_of_agents`, `plan_then_execute`, `blackboard_researcher`, `gui_act`) are each
   given a machine-readable disposition in `lab.bodies._verification_registry`: either
   honestly **verifier-wired** or honestly **unverifiable-by-construction** with a named
   reason. No fake leaf verifier is added to any of them.

### The signed Composition Spec / manifest — DEFERRED (`→bundle-campaign`)

§3's Ed25519-signed Composition Spec and §4's arbitrary-topology orchestration runtime
are **not** delivered here and are **not** killed. The signed deployable manifest is the
signature artifact of the **next campaign** (`→bundle-campaign`,
`docs/plans/plan-layers-to-shipped-2026-07-16.md` §"Out of scope"). Successor: the
Agent-System Bundle campaign. Until then the composition contract is code-native
(the primitives above), not manifest-driven.

### The general hierarchical orchestrator / arbitrary graph runtime — KILLED

§7's "do NOT build a general orchestrator speculatively" is now backed by evidence:
**EXP-072 killed the two-tier orchestrator** (multi 0.083 vs single 0.417; F-064). The
general/peer-cyclic *scheduler* and hierarchical *routing runtime* stay **killed**;
re-opening them requires a **new pre-registered earned-complexity EXP** that beats
default-single on a real workload (ADR-004 discipline). This campaign builds no graph
scheduler, no hierarchical orchestrator, and no arbitrary-topology runtime.

### Deployed router posture — UNCHANGED (default-single)

The deployed `lab.bodies.router` **default-single** posture (ADR-070) is the correct
production state and is **not touched** by this campaign. The multi branch stays behind
an explicitly-supplied experimental config.

### Certification + maturity

`scripts/certify_compositions.py` certifies the enforcement properties on the real
composition code path (evidence preservation across all seven primitives + negative
probes for stripped verifier, stripped envelope, authority understatement, and
deployed-multi-route, plus fail-closed dispositions). Certificate:
`analysis/layers-to-shipped-2026-07-16/certify-compositions.md`. The contract-level
docs are the `packages/lab-platform/README.md` "Compositions layer" section and the
`packages/lab-bodies/README.md` disposition table. **Current maturity: enforcement
SHIPPED; the single real verifier-backed trust-state mint is PARTIAL — gated on the
Trust Spine cert machinery + a real container/model run — so the layer is not called
fully SHIPPED until that gate clears.**
