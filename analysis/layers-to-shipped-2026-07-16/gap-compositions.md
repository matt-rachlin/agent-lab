# Compositions → SHIPPED gap report

## 1. Current contract

The public platform surface is a code-native collection of composition primitives, not a
manifest-driven graph runtime. `lab.platform.composition` exports `agent_as_tool`, `pipeline`,
`blackboard`, `handoff_chain`, `guardrail`, `explore_then_verify`,
`escalate_on_uncertainty`, four generic stage factories, and the opt-in pipeline-verification
checker; it exports no Composition Spec or manifest loader (`packages/lab-platform/src/lab/platform/composition.py:1254-1295`).

- `agent_as_tool(...)` returns a `Tool` whose implementation invokes `run_agent`; the returned
  edge payload is a compact dict containing final content, call count, stop reason, and tool
  names/results. Its advertised authority is the maximum side-effect class among the worker's
  tools (`packages/lab-platform/src/lab/platform/composition.py:70-91`,
  `packages/lab-platform/src/lab/platform/composition.py:94-153`). The compact payload drops
  tool arguments, actor identity, token totals, and any audit-row receipt, even though
  `AgentResult` has arguments/results and token totals and `record_action` returns a hash-chain
  row hash (`packages/lab-platform/src/lab/platform/agent_runtime.py:329-345`,
  `packages/lab-platform/src/lab/platform/agent_runtime.py:624-641`,
  `packages/lab-platform/src/lab/platform/control.py:162-219`).
- `pipeline(...)` is a sequential `Callable[[Any], Any]` runner. It preserves each completed
  stage's raw output and wall time, stops on the first exception, and records the failing stage;
  it does not validate a declared edge schema (`packages/lab-platform/src/lab/platform/composition.py:156-229`).
- `blackboard(...)` runs registered specialists once per round against a frozen board snapshot,
  controller-overrides each entry's author/round, stops on a final entry/predicate/round cap, and
  preserves partial state on an exception (`packages/lab-platform/src/lab/platform/composition.py:262-371`).
  `handoff_chain(...)` threads a raw message list along a named path with a step cap
  (`packages/lab-platform/src/lab/platform/composition.py:394-479`).
- `guardrail(...)` applies optional input/output predicates and catches body errors
  (`packages/lab-platform/src/lab/platform/composition.py:500-562`).
  `explore_then_verify(...)` retains per-candidate accept/reject/error outcomes and exposes only
  accepted payloads on its accepted path (`packages/lab-platform/src/lab/platform/composition.py:585-662`).
  `escalate_on_uncertainty(...)` runs a local callable, conditionally runs a cloud callable, and
  can charge the cloud result to `CloudBudget` (`packages/lab-platform/src/lab/platform/composition.py:1122-1251`).
- The generic `STAGE_REGISTRY` supplies retriever, verifier, critic, and planner closure
  factories. Their no-backend defaults deliberately raise; `_pddl_planner_stub` is still exported
  despite the real `pddl_planner` body now being registered as REQUIRED with an independent
  solver verifier (`packages/lab-platform/src/lab/platform/composition.py:771-982`,
  `packages/lab-bodies/src/lab/bodies/_verification_registry.py:121-124`).
- `check_pipeline_verification(...)` rejects a REQUIRED body without a later verifier and a
  terminal NONE body, but it is a separate function that a caller must elect to invoke; the
  `pipeline(...)` entry point does not call it (`packages/lab-platform/src/lab/platform/composition.py:1035-1108`,
  `packages/lab-platform/src/lab/platform/composition.py:192-229`). Self-composing bodies must
  manually call `assert_verifier_wired`, and the shared helper returns only a two-field
  `Verdict(valid, reason)` (`packages/lab-bodies/src/lab/bodies/_verifier_wiring.py:58-88`,
  `packages/lab-platform/src/lab/platform/composition.py:725-736`).
- Unit coverage is broad for coordination mechanics, but the `agent_as_tool` test monkeypatches
  `run_agent`, and the blackboard suite explicitly uses only pure-Python fake specialists
  (`tests/unit/test_composition.py:53-87`, `tests/unit/test_composition.py:207-231`,
  `tests/unit/test_blackboard_primitive.py:1-5`). Handoff, guardrail, explore/verify, and
  escalation tests likewise use local lambdas/fakes rather than a dispatched model/container
  route (`tests/unit/test_composition_handoff_guardrail.py:23-160`,
  `tests/unit/test_wave3.py:34-82`, `tests/unit/platform/test_escalate.py:11-68`).
- Five excluded text team bodies have in fact run through a container/model benchmark: EXP-065a
  exercised `supervisor`, `mixture_of_agents`, `chain_of_agents`, `plan_then_execute`, and
  `blackboard_researcher`, but graded only final-answer substring correctness, not edge evidence
  or verifier preservation (EXP-065a, `docs/exp/EXP-065a-composition-bodies-reasoning-benchmark.md:31-46`,
  `docs/exp/EXP-065a-composition-bodies-reasoning-benchmark.md:61-81`,
  `docs/exp/EXP-065a-composition-bodies-reasoning-benchmark.md:101-130`). This makes the
  inventory's implication that the bodies were only unit/static tested stale, while leaving its
  certification conclusion intact (`analysis/platform-charter-2026-07-16/inventory-a-agents-orchestration.md:21`).
- EXP-072 is not a real-path proof of the public `agent_as_tool`: its driver explicitly substitutes
  a private worker factory because `summarize_result` loses token totals
  (`scripts/exp072_orchestrator_integration.py:407-466`). F-064 nevertheless settles the scope
  boundary: the tested two-tier scaffold scored 1/12 versus 5/12 for single and failed its
  pre-registered GO gate, so the downstream general orchestration program remains killed
  (F-064, `docs/findings/F-064-exp-072-two-tier-orchestrator-did-not-beat-single.md:86-106`,
  `docs/findings/F-064-exp-072-two-tier-orchestrator-did-not-beat-single.md:187-202`).
- The deployed router mechanically defaults to single: its deployed config disables escalation,
  and the multi branch requires an explicitly supplied experimental config
  (`packages/lab-bodies/src/lab/bodies/router/router_body.py:41-56`,
  `packages/lab-bodies/src/lab/bodies/router/router_body.py:107-143`).

The six current exclusions are real, body-specific contract boundaries, not one missing decorator:

1. `supervisor` accepts specialist callables returning bare strings and retains only specialist
   name/task/text/status before aggregation; constituent verdicts and receipts cannot survive
   (`packages/lab-bodies/src/lab/bodies/supervisor/body.py:57-85`,
   `packages/lab-bodies/src/lab/bodies/supervisor/body.py:145-198`).
2. `mixture_of_agents` retains proposal strings and final prose; actor labels exist only as
   arguments to `run_agent`, not in `MoAResult`, and agreement is not independent verification
   (`packages/lab-bodies/src/lab/bodies/mixture_of_agents/body.py:30-39`,
   `packages/lab-bodies/src/lab/bodies/mixture_of_agents/body.py:99-162`,
   `packages/lab-bodies/src/lab/bodies/_verification_registry.py:155-157`).
3. `chain_of_agents` repeatedly replaces source chunks with lossy running-summary strings, then
   gives only the last summary to the manager; the result has no source offsets or verdicts
   (`packages/lab-bodies/src/lab/bodies/chain_of_agents/body.py:32-42`,
   `packages/lab-bodies/src/lab/bodies/chain_of_agents/body.py:91-189`).
4. `plan_then_execute` names a toolless LAR an executor and records only step text/status; it emits
   no execution receipt or verifier result (`packages/lab-bodies/src/lab/bodies/plan_then_execute/body.py:44-65`,
   `packages/lab-bodies/src/lab/bodies/plan_then_execute/body.py:189-253`).
5. `blackboard_researcher` asks the investigator for questions/candidate sources but gives every
   actor an empty tool list, then treats the judge's prose verdict as the finality signal
   (`packages/lab-bodies/src/lab/bodies/blackboard_researcher/body.py:19-61`,
   `packages/lab-bodies/src/lab/bodies/blackboard_researcher/body.py:157-220`,
   `packages/lab-bodies/src/lab/bodies/blackboard_researcher/body.py:223-285`).
6. `gui_act` returns the next proposed `Action` directly after model inference; execution and
   post-action observation are outside this function, so correctness cannot be verified at this
   boundary (`packages/lab-bodies/src/lab/bodies/gui_act/gui_act.py:241-322`).

The registry accurately records those six mechanisms, but leaves all six at REQUIRED without a
machine-readable `unverifiable` disposition or a wired verifier (`packages/lab-bodies/src/lab/bodies/_verification_registry.py:150-170`).

## 2. The SHIPPED bar for this layer

The governing specialized exit criteria are:

1. Agent-as-tool, pipeline, blackboard, handoff, guardrail, explore-then-verify, and escalation
   primitives are complete and tested on the real path
   (`docs/plans/plan-layers-to-shipped-2026-07-16.md:283-285`).
2. A common typed evidence envelope is preserved across every composition edge and carries source
   spans, tool receipts, actor identity, verdicts, and post-action state. Each of the six excluded
   bodies is then either honestly verifier-wired or honestly documented as
   unverifiable-by-construction (`docs/plans/plan-layers-to-shipped-2026-07-16.md:286-290`).
3. The signed composition manifest and arbitrary-topology runtime are delivered or explicitly
   deferred with a successor (`docs/plans/plan-layers-to-shipped-2026-07-16.md:290-291`).
4. The general hierarchical orchestrator is not rebuilt. Decision O and F-064 remain binding, and
   the deployed router's default-single posture is the production posture
   (`docs/plans/plan-layers-to-shipped-2026-07-16.md:116-121`,
   `docs/plans/plan-layers-to-shipped-2026-07-16.md:292-295`).

The universal bar additionally requires a complete public contract, mechanically enforced
invariants, real-route tests, adequate promised coverage, certification for deployable claims, and
contract-level documentation (`docs/plans/plan-layers-to-shipped-2026-07-16.md:50-75`).

## 3. Gap list

### COMP-01

- **id:** COMP-01
- **title:** Freeze the common evidence-envelope contract.
- **class:** `contract-completion`
- **evidence:** No evidence-envelope type exists in the public exports, while current payloads are
  raw `Any`/dicts and the specialized bar requires five named evidence families on every edge
  (`packages/lab-platform/src/lab/platform/composition.py:70-91`,
  `packages/lab-platform/src/lab/platform/composition.py:156-229`,
  `packages/lab-platform/src/lab/platform/composition.py:1254-1295`,
  `docs/plans/plan-layers-to-shipped-2026-07-16.md:286-290`). The frozen contract must distinguish
  `present`, `not_applicable`, and `unavailable(reason=...)`; otherwise an empty evidence list can
  silently masquerade as either irrelevance or missing instrumentation, contrary to the plan's
  honesty requirement (`docs/plans/plan-layers-to-shipped-2026-07-16.md:286-290`).
- **size:** `L`, 4 code-loop rounds (schema/validation; immutable merge/lineage; serialization and
  backward adapter; adversarial tests).
- **risk:** A permissive envelope launders absent evidence into a verified-looking final payload;
  an over-strict envelope breaks pure transforms and non-claim compositions.
- **blocks:** COMP-02, COMP-03, COMP-05, COMP-06, COMP-07, COMP-08, COMP-09, COMP-10, COMP-11,
  COMP-14; Runtime Spine and Trust Spine must precede its final integration
  (`docs/plans/plan-layers-to-shipped-2026-07-16.md:344-349`).
- **executor:** `claude`

### COMP-02

- **id:** COMP-02
- **title:** Return durable actor/tool receipts from the real agent runtime.
- **class:** `contract-completion`
- **evidence:** `run_agent` records actions under an actor but `AgentResult` contains neither the
  actor nor audit-row hashes; `_execute_tool` discards the `record_action` return, and
  `summarize_result` further strips arguments and token totals
  (`packages/lab-platform/src/lab/platform/agent_runtime.py:329-345`,
  `packages/lab-platform/src/lab/platform/agent_runtime.py:367-420`,
  `packages/lab-platform/src/lab/platform/agent_runtime.py:624-700`,
  `packages/lab-platform/src/lab/platform/composition.py:70-91`). EXP-072 had to replace the public
  wrapper because of one part of that loss (`scripts/exp072_orchestrator_integration.py:407-466`).
- **size:** `M`, 3 code-loop rounds (additive result fields; success/deny/error receipt capture;
  compatibility and audit-chain tests).
- **risk:** Misbinding a receipt to the wrong actor/tool/result makes later verification worse than
  no receipt; changing legacy `tool_results` in place can break existing bodies.
- **blocks:** COMP-03, COMP-05, COMP-06, COMP-08, COMP-09, COMP-14; sequence after Runtime Spine
  re-verification (`docs/plans/plan-layers-to-shipped-2026-07-16.md:344-349`).
- **executor:** `claude`

### COMP-03

- **id:** COMP-03
- **title:** Preserve and validate the envelope on every primitive edge.
- **class:** `correctness`
- **evidence:** Pipeline stages are `Callable[[Any], Any]` and pass raw outputs directly;
  blackboard entries carry arbitrary payloads; handoff carries arbitrary message dicts; guardrail,
  explore/verify, and escalation results carry native values without common evidence lineage
  (`packages/lab-platform/src/lab/platform/composition.py:156-229`,
  `packages/lab-platform/src/lab/platform/composition.py:262-371`,
  `packages/lab-platform/src/lab/platform/composition.py:394-479`,
  `packages/lab-platform/src/lab/platform/composition.py:500-662`,
  `packages/lab-platform/src/lab/platform/composition.py:1122-1251`). ADR-014 promises typed edges
  and an edge-validity gate, which the generic role types alone do not enforce for these public
  primitives (ADR-014, `docs/adr/ADR-014-composition-multi-agent.md:38-43`,
  `docs/adr/ADR-014-composition-multi-agent.md:94-126`).
- **size:** `L`, 4 code-loop rounds (envelope-aware node/edge adapter; validation/merge in all seven
  primitives; legacy escape-hatch logging; regression/property tests).
- **risk:** Evidence may be dropped, duplicated, reordered, or attributed to the wrong node across
  fan-in/fan-out/cycles; a compatibility adapter can become a silent bypass.
- **blocks:** COMP-05 through COMP-11, COMP-14.
- **executor:** `claude`

### COMP-04

- **id:** COMP-04
- **title:** Enforce composition-wide authority union and actor distinctness beyond agent-as-tool.
- **class:** `enforcement`
- **evidence:** `_max_side_effect` and its enforcement-facing `Tool.side_effect` exist only for
  `agent_as_tool`; `blackboard`, handoff, guardrail, explore/verify, pipeline stages, and escalation
  accept bare callables with no declared capability set (`packages/lab-platform/src/lab/platform/composition.py:44-67`,
  `packages/lab-platform/src/lab/platform/composition.py:94-153`,
  `packages/lab-platform/src/lab/platform/composition.py:192-195`,
  `packages/lab-platform/src/lab/platform/composition.py:301-307`,
  `packages/lab-platform/src/lab/platform/composition.py:414-420`). This contradicts ADR-014's
  per-node plus composition-union authorization rule; cyclical proposer/critic actor distinctness
  is also an ADR MUST (`docs/adr/ADR-014-composition-multi-agent.md:109-128`,
  `docs/adr/ADR-014-composition-multi-agent.md:174-205`).
- **size:** `M`, 3 code-loop rounds (typed node metadata; preflight union calculation; explicit
  logged research escape hatch; distinct-actor rejection tests).
- **risk:** A write-capable child can hide inside an apparently read-only composition, or a
  same-actor critique loop can be presented as independent checking.
- **blocks:** COMP-14; Runtime Spine enforcement review.
- **executor:** `claude`

### COMP-05

- **id:** COMP-05
- **title:** Make verifier enforcement intrinsic to claim-producing composition routes.
- **class:** `enforcement`
- **evidence:** `check_pipeline_verification` enforces useful ordering rules only when called, while
  `pipeline` itself has no posture/evidence argument and self-composing bodies must remember to
  invoke a helper (`packages/lab-platform/src/lab/platform/composition.py:192-229`,
  `packages/lab-platform/src/lab/platform/composition.py:985-1108`,
  `packages/lab-bodies/src/lab/bodies/_verifier_wiring.py:9-25`). The universal SHIPPED bar rejects
  a soft/opt-in bypass (`docs/plans/plan-layers-to-shipped-2026-07-16.md:55-59`).
- **size:** `M`, 3 code-loop rounds (claim-bearing node declaration; mandatory verifier/unverifiable
  disposition; bypass-attempt tests; explicit logged lower-trust research route).
- **risk:** Making every pure transform claim-bearing would reject legitimate pipelines; leaving
  legacy claim routes implicit preserves the current silent bypass.
- **blocks:** COMP-06 through COMP-12, COMP-14.
- **executor:** `claude`

### COMP-06

- **id:** COMP-06
- **title:** Preserve specialist evidence through supervisor fan-in and wire a grounded final verdict.
- **class:** `coverage`
- **evidence:** Specialists currently return strings, `SubTaskResult` stores text/status only, and
  the aggregator receives those strings; the registry therefore excludes supervisor
  (`packages/lab-bodies/src/lab/bodies/supervisor/body.py:57-85`,
  `packages/lab-bodies/src/lab/bodies/supervisor/body.py:145-198`,
  `packages/lab-bodies/src/lab/bodies/_verification_registry.py:150-154`).
- **size:** `M`, 2 code-loop rounds (envelope-aware specialist protocol plus legacy-unavailable
  adapter; fan-in preservation; verifier verdict on the final claim).
- **risk:** Aggregation can cite one specialist while inheriting another specialist's evidence, or
  legacy plain strings can be accidentally promoted.
- **blocks:** COMP-12, COMP-14; depends on COMP-01/02/03/05.
- **executor:** `codex`

### COMP-07

- **id:** COMP-07
- **title:** Make mixture-of-agents evidence-preserving and explicitly non-verifying by consensus.
- **class:** `contract-completion`
- **evidence:** `MoAResult` stores only proposal strings/final prose and the registry correctly notes
  that proposer agreement is not independent evidence
  (`packages/lab-bodies/src/lab/bodies/mixture_of_agents/body.py:30-39`,
  `packages/lab-bodies/src/lab/bodies/mixture_of_agents/body.py:99-162`,
  `packages/lab-bodies/src/lab/bodies/_verification_registry.py:155-157`).
- **size:** `M`, 2 code-loop rounds (per-proposer actor/output envelopes; deterministic fan-in;
  machine-readable `unavailable: consensus_is_not_verification` disposition and trust-ceiling test).
- **risk:** A majority vote can be mislabeled a verifier verdict; parallel completion order can
  detach actor identity from a proposal.
- **blocks:** COMP-12, COMP-14; depends on COMP-01/02/03/05.
- **executor:** `codex`

### COMP-08

- **id:** COMP-08
- **title:** Carry exact source spans through chain-of-agents summarization and verify against source.
- **class:** `correctness`
- **evidence:** `_chunk_text` returns strings without offsets, each worker replaces the running
  summary, and the manager sees only the last summary; the final result contains no source spans
  (`packages/lab-bodies/src/lab/bodies/chain_of_agents/body.py:32-42`,
  `packages/lab-bodies/src/lab/bodies/chain_of_agents/body.py:60-88`,
  `packages/lab-bodies/src/lab/bodies/chain_of_agents/body.py:128-189`).
- **size:** `M`, 3 code-loop rounds (offset-stable chunk type; carried span references; grounded
  final verifier; Unicode/paragraph/hard-cut regression tests).
- **risk:** Incorrect offsets certify a claim against the wrong text; lossy merge can silently drop
  the only supporting span.
- **blocks:** COMP-12, COMP-14; depends on COMP-01/03/05.
- **executor:** `codex`

### COMP-09

- **id:** COMP-09
- **title:** Stop presenting toolless plan-step prose as verified execution.
- **class:** `correctness`
- **evidence:** The public docstring calls stage 2 an executor, but it runs `run_agent` with
  `tools=[]` and stores only prose output/status; the registry records the missing execution
  receipts (`packages/lab-bodies/src/lab/bodies/plan_then_execute/body.py:115-143`,
  `packages/lab-bodies/src/lab/bodies/plan_then_execute/body.py:189-223`,
  `packages/lab-bodies/src/lab/bodies/_verification_registry.py:161-163`).
- **size:** `M`, 2 code-loop rounds (explicit `reasoning_only` default; injected receipt-bearing
  executor seam; envelope/verdict disposition tests).
- **risk:** Callers can interpret generated step prose as evidence that an action actually occurred.
- **blocks:** COMP-12, COMP-14; depends on COMP-01/02/03/05.
- **executor:** `codex`

### COMP-10

- **id:** COMP-10
- **title:** Make blackboard evidence entries typed and mark the current research body unverifiable.
- **class:** `contract-completion`
- **evidence:** `BlackboardEntry.payload` is `Any`; the body gives the investigator no retrieval
  tools and records questions/candidate sources rather than sourced findings, while the judge
  supplies only a prose final/continue decision (`packages/lab-platform/src/lab/platform/composition.py:262-276`,
  `packages/lab-bodies/src/lab/bodies/blackboard_researcher/body.py:19-61`,
  `packages/lab-bodies/src/lab/bodies/blackboard_researcher/body.py:157-220`,
  `packages/lab-bodies/src/lab/bodies/blackboard_researcher/body.py:223-285`).
- **size:** `M`, 2 code-loop rounds (enveloped entries and merge; explicit unavailable reason for
  the current question-only investigator; no claim promotion on judge prose).
- **risk:** An adequacy judgment over unsupported board content can be mistaken for source-grounded
  verification.
- **blocks:** COMP-12, COMP-14; depends on COMP-01/03/05.
- **executor:** `codex`

### COMP-11

- **id:** COMP-11
- **title:** Put the GUI action proposal behind an explicit post-state verification boundary.
- **class:** `enforcement`
- **evidence:** `gui_act` returns a proposed `Action` and has no executor/post-state input, while the
  registry marks it REQUIRED and says post-action state or a gold trajectory is necessary
  (`packages/lab-bodies/src/lab/bodies/gui_act/gui_act.py:241-322`,
  `packages/lab-bodies/src/lab/bodies/_verification_registry.py:167-170`). Browser's existing
  result contract demonstrates the correct outer shape by retaining `(action, post-action state)`
  pairs (`packages/lab-bodies/src/lab/bodies/browser/body.py:141-152`).
- **size:** `M`, 2 code-loop rounds (proposal envelope; `unverifiable_at_proposal_boundary`
  disposition; adapter protocol for an outer executor to attach observed post-state).
- **risk:** Schema-valid coordinates can be treated as a successful real-world action, or the GUI
  body can be reclassified so loosely that an outer action loop reaches verified without state.
- **blocks:** COMP-12, COMP-14; depends on COMP-01/03/05. Actual GUI execution/control-loop work is
  Heddle/Bodies ownership, not this batch (`analysis/platform-charter-2026-07-16/inventory-a-agents-orchestration.md:70`).
- **executor:** `claude`

### COMP-12

- **id:** COMP-12
- **title:** Reconcile the six registry postures and enforce their dispositions.
- **class:** `enforcement`
- **evidence:** All six exclusions are still REQUIRED without verifier wiring, while the registry's
  only machine-readable posture enum distinguishes REQUIRED/OPTIONAL/NONE, not why evidence is
  unavailable (`packages/lab-bodies/src/lab/bodies/_verification_registry.py:7-14`,
  `packages/lab-bodies/src/lab/bodies/_verification_registry.py:150-170`). The shared helper only
  supports a wired verifier, not an explicit fail-closed unverifiable result
  (`packages/lab-bodies/src/lab/bodies/_verifier_wiring.py:58-88`).
- **size:** `M`, 2 code-loop rounds (registry disposition field; six entries; compose-time promotion
  refusal tests; positive wiring tests for bodies made verifiable).
- **risk:** Documentation and runtime posture can diverge, leaving a REQUIRED body unwired or an
  unavailable body promotable.
- **blocks:** COMP-14, COMP-15; depends on COMP-05 through COMP-11.
- **executor:** `claude`

### COMP-13

- **id:** COMP-13
- **title:** Remove the stale PDDL placeholder and reconcile primitive contract documentation.
- **class:** `cleanup`
- **evidence:** `_pddl_planner_stub` still raises a Phase-2 placeholder error and is public-exported,
  while a real, REQUIRED, independently verified PDDL planner body exists
  (`packages/lab-platform/src/lab/platform/composition.py:945-956`,
  `packages/lab-platform/src/lab/platform/composition.py:1254-1295`,
  `packages/lab-bodies/src/lab/bodies/_verification_registry.py:121-124`). The module header still
  says only two v0 primitives ship and peer/cyclic execution is deferred even though blackboard
  and handoff are in the same module (`packages/lab-platform/src/lab/platform/composition.py:1-23`,
  `packages/lab-platform/src/lab/platform/composition.py:301-479`).
- **size:** `S`, 1 code-loop round.
- **risk:** Callers select a knowingly dead public path or inherit a false view of the supported
  primitive set.
- **blocks:** COMP-14, COMP-15.
- **executor:** `codex`

### COMP-14

- **id:** COMP-14
- **title:** Add a real-path composition certification driver and bypass probes.
- **class:** `certification`
- **evidence:** Current primitive tests use monkeypatched `run_agent`, pure lambdas, and fake
  specialists (`tests/unit/test_composition.py:53-87`,
  `tests/unit/test_blackboard_primitive.py:1-5`,
  `tests/unit/test_composition_handoff_guardrail.py:23-160`,
  `tests/unit/platform/test_escalate.py:11-68`). EXP-065a exercised five bodies but only scored
  final-answer capability, and EXP-072 replaced public `agent_as_tool`
  (`docs/exp/EXP-065a-composition-bodies-reasoning-benchmark.md:72-81`,
  `scripts/exp072_orchestrator_integration.py:407-466`). The specialized bar requires real-path
  primitive tests, and the universal bar requires a real verification driver for deployable claims
  (`docs/plans/plan-layers-to-shipped-2026-07-16.md:283-290`,
  `docs/plans/plan-layers-to-shipped-2026-07-16.md:60-70`).
- **size:** `L`, 3 code-loop rounds (driver/fixtures; container + live-model run; negative
  envelope/verifier/authority bypasses; durable certificate artifact).
- **risk:** A smoke composed only of deterministic lambdas can pass while the runtime/container
  route still drops receipts; a model-only demo without negative probes cannot prove enforcement.
- **blocks:** COMP-15 and final campaign certification; depends on COMP-01 through COMP-13, shipped
  Runtime Spine, and shipped Trust Spine (`docs/plans/plan-layers-to-shipped-2026-07-16.md:341-349`).
- **executor:** `claude`

### COMP-15

- **id:** COMP-15
- **title:** Disposition the signed manifest/arbitrary topology promise and publish the final contract.
- **class:** `contract-completion`
- **evidence:** ADR-014 specifies an Ed25519-signed graph manifest and general runtime, but the
  public module exports neither (`docs/adr/ADR-014-composition-multi-agent.md:73-92`,
  `packages/lab-platform/src/lab/platform/composition.py:1254-1295`). The same ADR says not to build
  a general orchestrator speculatively, and F-064 subsequently killed its downstream program
  (`docs/adr/ADR-014-composition-multi-agent.md:133-140`,
  `docs/findings/F-064-exp-072-two-tier-orchestrator-did-not-beat-single.md:231-235`). The package
  README is currently only a one-line module list, so it does not state the shipped/deferred/killed
  boundary (`packages/lab-platform/README.md:1`).
- **size:** `S`, 1 code-loop round.
- **risk:** Saying merely "planned" reopens killed scope; claiming the old ADR is delivered
  overstates the platform. The signed deployable Bundle manifest belongs to the next campaign
  (`→bundle-campaign`), while arbitrary topology remains killed until a new pre-registered EXP
  earns it (`docs/plans/plan-layers-to-shipped-2026-07-16.md:116-126`,
  `docs/plans/plan-layers-to-shipped-2026-07-16.md:383-388`).
- **blocks:** final campaign disposition; depends on COMP-12/13/14 for the actual contract and
  certification evidence.
- **executor:** `claude`

## 4. Pending-credit reconciliation

No pending C3 branch closes a Compositions gap.

| Branch | Inspected tip | Composition credit |
|---|---|---|
| `c3-batch-F` | `05b80ddf` changes authz persistence/migration/tests. | No envelope, primitive, or body files; it is prerequisite Runtime Spine credit, not COMP credit (commit `05b80ddf`). |
| `c3-batch-D` | `a2ac2678` changes EXP-051 retrieval scaffolding/config/tests. | Context-only; no COMP gap closed (commit `a2ac2678`). |
| `c3-batch-G` | `4efa27a8` changes external eval loaders/tests. | Trust-only; no COMP gap closed (commit `4efa27a8`). |
| `c3-batch-B` | `68d52ef6` consolidates GPU lease/probe files. | Runtime/Media prerequisite only; no COMP gap closed (commit `68d52ef6`). |

The relevant already-merged credit is commit `810bca16`: it wired thirteen other bodies and
recorded the six exclusions, but deliberately did not close their evidence boundary
(`packages/lab-bodies/src/lab/bodies/_verification_registry.py:100-170`; commit `810bca16`).

## 5. Is it secretly bigger?

Yes: the phrase "add an evidence envelope" looks like an `S` schema task, but COMP-01 through
COMP-12 are an `L` sub-campaign because honest receipts originate in `agent_runtime`, preservation
must be enforced in seven heterogeneous primitive shapes, and each excluded body loses a different
kind of evidence (`packages/lab-platform/src/lab/platform/agent_runtime.py:329-345`,
`packages/lab-platform/src/lab/platform/composition.py:192-662`,
`packages/lab-bodies/src/lab/bodies/_verification_registry.py:150-170`). The work is still bounded:
it does not include a graph scheduler or hierarchical orchestrator, which remain killed by Decision
O/F-064 (`docs/plans/plan-layers-to-shipped-2026-07-16.md:116-121`, F-064). The runtime receipt
fields belong jointly to Runtime Spine and will collide on `agent_runtime.py`; final trust minting
belongs to Trust Spine; a GUI executor that observes post-action state belongs to Bodies/Heddle; and
the signed deployable Bundle artifact is `→bundle-campaign` (`docs/plans/plan-layers-to-shipped-2026-07-16.md:341-349`,
`analysis/platform-charter-2026-07-16/inventory-a-agents-orchestration.md:70`,
`docs/plans/plan-layers-to-shipped-2026-07-16.md:383-388`). Composition owns the common contract,
edge preservation, fail-closed dispositions, and evidence that those boundaries work.

## 6. The build plan

The order below follows the `blocks` graph. File sets are disjoint within a parallel group; batches
that share a file are explicitly serialized.

### Batch C0 — disposition and interface freeze

- **Gaps:** COMP-01 contract decision only; COMP-15's deliver/defer/killed decision only.
- **Frozen file scope:**
  - `docs/adr/ADR-014-composition-multi-agent.md`
  - `docs/adr/ADR-050-hierarchical-orchestration-cloud-tier.md`
  - `docs/adr/ADR-070-single-vs-multi-agent-router.md`
- **Executor:** `claude`
- **Proof:** ADR review asserts: envelope field/status semantics are explicit; signed manifest is
  named `→bundle-campaign`; arbitrary topology/general hierarchical orchestration is killed pending
  a new pre-registered earned-complexity EXP; deployed default-single remains unchanged. Those are
  the plan's fixed Decision O requirements (`docs/plans/plan-layers-to-shipped-2026-07-16.md:116-121`,
  `docs/plans/plan-layers-to-shipped-2026-07-16.md:283-295`).
- **Advances:** SHIPPED criteria 2, 3, and 4.
- **Collision:** ADR-070 may be touched by the Bodies re-verification layer; sequence C0 after that
  layer's read-only result is accepted. No orchestrator code is authorized.

### Batch C1 — evidence value objects

- **Gaps:** COMP-01 implementation.
- **Frozen file scope:**
  - `packages/lab-platform/src/lab/platform/composition_evidence.py` (new)
  - `tests/unit/test_composition_evidence.py` (new)
- **Executor:** `codex`
- **Proof:** property/unit tests prove immutable round-trip, stable lineage/merge, deduplication,
  actor binding, all five evidence families, and distinct `present` / `not_applicable` /
  `unavailable(reason)` states.
- **Advances:** SHIPPED criterion 2; universal contract-complete bar.
- **Collision:** none; new files only.

### Batch C2 — runtime actor and audit receipts

- **Gaps:** COMP-02.
- **Frozen file scope:**
  - `packages/lab-platform/src/lab/platform/agent_runtime.py`
  - `tests/unit/test_agent_runtime_evidence.py` (new)
- **Executor:** `claude`
- **Proof:** execute success, denied, dry-run, malformed-args, and tool-error paths; every returned
  receipt binds call id/name/actor/outcome/audit row hash without changing the legacy
  `tool_results` projection. Existing runtime tests remain green.
- **Advances:** SHIPPED criterion 2; universal enforcement bar.
- **Collision:** **Runtime Spine collision on `agent_runtime.py`**. Run only after Runtime
  re-verification and merge its receipt additions as an additive API; do not combine with
  `c3-batch-F`, whose files are authz/migration paths (commit `05b80ddf`).

### Batch C3 — primitive enforcement (single owner, because one source file)

- **Gaps:** COMP-03, COMP-04, COMP-05, COMP-13.
- **Frozen file scope:**
  - `packages/lab-platform/src/lab/platform/composition.py`
  - `tests/unit/test_composition_evidence_edges.py` (new)
  - `tests/unit/test_composition_authority.py` (new)
  - `tests/unit/test_composition_verifier_enforcement.py` (new)
- **Executor:** `claude`
- **Proof:** parameterized tests cover evidence preservation and schema rejection across all seven
  primitives; a write child raises under a read-only composition; same-actor proposer/verifier is
  rejected for cyclical shapes; a claim route with a stripped verifier/unverifiable disposition is
  refused; the legacy escape is explicit and audited; `_pddl_planner_stub` is no longer a public
  dead path. Existing primitive suites remain green.
- **Advances:** SHIPPED criteria 1 and 2; universal invariant-enforced and no-stub bars.
- **Collision:** all changes to `composition.py` are deliberately one batch. Trust Spine review is
  required for verifier semantics; no Trust Spine source file is owned here.

### Parallel group C4 — six disjoint body adaptations

All C4 batches depend on C1/C2/C3. They are disjoint and can run concurrently.

#### C4-A — supervisor

- **Gap:** COMP-06.
- **Frozen file scope:**
  - `packages/lab-bodies/src/lab/bodies/supervisor/body.py`
  - `tests/unit/test_supervisor_evidence.py` (new)
- **Executor:** `codex`
- **Proof:** two specialist envelopes fan in without actor/evidence cross-binding; legacy string
  specialist is retained only with `unavailable` evidence; final verifier verdict is surfaced.
- **Advances:** SHIPPED criterion 2.

#### C4-B — mixture of agents

- **Gap:** COMP-07.
- **Frozen file scope:**
  - `packages/lab-bodies/src/lab/bodies/mixture_of_agents/body.py`
  - `tests/unit/test_mixture_of_agents_evidence.py` (new)
- **Executor:** `codex`
- **Proof:** parallel completion order cannot change actor-to-proposal binding; consensus carries an
  explicit non-verifying disposition and cannot promote trust.
- **Advances:** SHIPPED criterion 2.

#### C4-C — chain of agents

- **Gap:** COMP-08.
- **Frozen file scope:**
  - `packages/lab-bodies/src/lab/bodies/chain_of_agents/body.py`
  - `tests/unit/test_chain_of_agents_evidence.py` (new)
- **Executor:** `codex`
- **Proof:** exact offsets round-trip for paragraph, hard-cut, and Unicode sources; manager output
  retains only valid upstream spans; a fabricated/out-of-range span is refused by the verifier.
- **Advances:** SHIPPED criterion 2.

#### C4-D — plan then execute

- **Gap:** COMP-09.
- **Frozen file scope:**
  - `packages/lab-bodies/src/lab/bodies/plan_then_execute/body.py`
  - `tests/unit/test_plan_then_execute_evidence.py` (new)
- **Executor:** `codex`
- **Proof:** default toolless path reports `reasoning_only`/unavailable receipts and cannot promote;
  an injected receipt-bearing executor preserves receipts into synthesis.
- **Advances:** SHIPPED criterion 2.

#### C4-E — blackboard researcher

- **Gap:** COMP-10.
- **Frozen file scope:**
  - `packages/lab-bodies/src/lab/bodies/blackboard_researcher/body.py`
  - `tests/unit/test_blackboard_researcher_evidence.py` (new)
- **Executor:** `codex`
- **Proof:** entries preserve actor/evidence lineage; current no-tool investigator is explicitly
  unavailable; judge prose never upgrades it to verified.
- **Advances:** SHIPPED criterion 2.

#### C4-F — GUI action boundary

- **Gap:** COMP-11.
- **Frozen file scope:**
  - `packages/lab-bodies/src/lab/bodies/gui_act/gui_act.py`
  - `tests/unit/test_gui_act_evidence.py` (new)
- **Executor:** `claude`
- **Proof:** proposal returns an actor-bound envelope with unavailable post-state; attaching an
  observed state is an explicit outer-adapter operation; proposal-only promotion is refused.
- **Advances:** SHIPPED criterion 2.
- **Collision:** Heddle's full GUI execution/post-action observation path is a different layer and
  is not owned here (`analysis/platform-charter-2026-07-16/inventory-a-agents-orchestration.md:70`).

### Batch C5 — registry and verifier disposition gate

- **Gaps:** COMP-12.
- **Frozen file scope:**
  - `packages/lab-bodies/src/lab/bodies/_verification_registry.py`
  - `packages/lab-bodies/src/lab/bodies/_verifier_wiring.py`
  - `tests/unit/test_body_verifier_wiring.py`
  - `tests/unit/test_composition_exclusion_dispositions.py` (new)
- **Executor:** `claude`
- **Proof:** all six entries have one machine-readable disposition; bodies with a wired verifier
  pass positive/stripped-verifier tests; bodies unavailable by construction fail any attempted
  verified promotion; no REQUIRED-unwired entry remains silent.
- **Advances:** SHIPPED criterion 2; universal enforcement/coverage bars.
- **Collision:** **Bodies re-verification collision on `_verification_registry.py`,
  `_verifier_wiring.py`, and `test_body_verifier_wiring.py`**. Sequence after that layer's report
  and give C5 sole ownership during its merge. Commit `810bca16` is the baseline to preserve.

### Batch C6 — real-route certification

- **Gap:** COMP-14.
- **Frozen file scope:**
  - `scripts/certify_compositions.py` (new)
  - `tests/integration/test_composition_cert_driver.py` (new)
  - `analysis/layers-to-shipped-2026-07-16/certify-compositions.json` (generated artifact)
  - `analysis/layers-to-shipped-2026-07-16/certify-compositions.md` (generated/reviewed artifact)
- **Executor:** `claude`
- **Proof:** dispatch the driver with the existing declared
  `conf/agents/text-only-litellm-with-lab.yaml` container used by EXP-065a
  (`docs/exp/EXP-065a-composition-bodies-reasoning-benchmark.md:79-81`). The run must exercise the
  public `agent_as_tool` through real `run_agent`, execute every primitive, preserve all five
  evidence families where applicable, mint one real verifier-backed trust state, and record
  negative probes for stripped verifier, stripped envelope, authority understatement, and deployed
  multi-route selection. Stub/deterministic mode may test driver structure but cannot produce the
  certificate, matching the universal real-path rule
  (`docs/plans/plan-layers-to-shipped-2026-07-16.md:60-70`).
- **Advances:** SHIPPED criteria 1, 2, and 4; universal real-path/certification bars.
- **Collision:** wait for Trust Spine certification machinery to ship; consume it without owning
  Trust Spine files (`docs/plans/plan-layers-to-shipped-2026-07-16.md:344-349`).

### Batch C7 — final contract documentation

- **Gaps:** COMP-13, COMP-15; documentation tail of COMP-12/14.
- **Frozen file scope:**
  - `packages/lab-platform/README.md`
  - `packages/lab-bodies/README.md`
  - `docs/adr/ADR-014-composition-multi-agent.md`
  - `docs/adr/ADR-050-hierarchical-orchestration-cloud-tier.md`
  - `docs/adr/ADR-070-single-vs-multi-agent-router.md`
- **Executor:** `claude`
- **Proof:** docs-lint plus a reviewer checklist against the C6 certificate: exact shipped
  primitives, envelope semantics, six body dispositions, explicit research escape, signed manifest
  `→bundle-campaign`, arbitrary/general orchestrator killed, and deployed default-single. The public
  documentation must not call the layer SHIPPED without linking C6's artifact, per the campaign's
  evidence gate (`docs/plans/plan-layers-to-shipped-2026-07-16.md:176-182`).
- **Advances:** SHIPPED criteria 3 and 4; universal contract-documentation bar.
- **Collision:** C7 is serialized after C0 because it revisits the same ADRs; it may also collide
  with Bodies documentation on `packages/lab-bodies/README.md`. The global charter/maturity-map flip
  is intentionally not in this batch; Wave 4 owns that shared file
  (`docs/plans/plan-layers-to-shipped-2026-07-16.md:350-353`).

The plan contains no batch for a general orchestrator, arbitrary graph scheduler, peer/cyclic graph
runtime, or multi-agent production routing. Those remain killed/out of scope under Decision O and
F-064 (`docs/plans/plan-layers-to-shipped-2026-07-16.md:116-121`, F-064).
