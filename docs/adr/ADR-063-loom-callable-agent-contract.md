---
doc_id: adr-063-loom-callable-agent-contract
title: 'ADR-063: Loom callable-agent contract — deployable bodies as uniform callable components'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-10'
last_updated: '2026-07-14'
tags: [lab, adr, loom, platform, callable-agent, bodies, nygard]
depends_on:
- kind: doc
  target: loom-platform-design
- kind: doc
  target: adr-062-loom-event-sourced-backbone
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-050-hierarchical-orchestration-cloud-tier
---

# ADR-063: Loom callable-agent contract

Status: accepted. Ratified 2026-07-14 — Slice 1 built 2026-07-10.

## Context

The charter frames Loom as the integration layer where deployable agents "reside
as callable agents (run with their own current small purpose-built harnesses)."
The lab already has ~24 `lab.bodies.*` agents, each an ad-hoc module function
calling `run_agent`, plus `agent_as_tool` (turns any (system, tools, model) into a
uniform `Tool`) and `build_registry`/`BODY_VERIFICATION` (discovery + trust
declaration). What's missing is a **uniform callable interface** the orchestrator
can invoke and that emits into the ADR-062 event log.

## Decision

**A callable agent is a stateless *spec* + a uniform `run()` entrypoint that
executes on its own small harness and emits ADR-062 events; the Loom registry maps
name → spec, and every deployable body registers into it without abandoning its
own harness.**

1. **Spec, not live object** (per OpenHands' immutable-agent lesson): a callable
   agent is `{name, system_prompt, tools, model_id, tier, verification_posture,
   container_spec}` — declarative and addressable. Mutable state lives in the run's
   event log, never in the agent.
2. **Uniform entrypoint.** Each body exposes `run(input, *, emit) -> AgentResult`,
   internally still driving its own `run_agent` loop (its "own small harness").
   ~~`run_agent` is extended (ADR-062 Slice 0/1) to take an optional `emit:
   Callable[[Event], None]` and call it at each turn boundary~~ *(superseded —
   see amendment below)*. Bodies keep their bespoke tools/prompts.

   **Amendment 2026-07-11 (the emit seam, as built — `loom-mission-bridge-design`).**
   The observability wiring is NOT an `emit` parameter threaded through
   `run_agent`. The loop already funnels every action (proposed, executed,
   blocked, dry-run, badargs, stop) through one audit choke-point,
   `lab.platform.control.record_action` — so the seam is there: an optional
   process-global **action sink** (`set_action_sink`), fired strictly AFTER the
   audit row commits, receiving a plain dict (lab never imports loom; the bridge
   projects into ADR-062 events on its side). Unset = total no-op; a raising
   sink never breaks the audit path. Consequences: the event log and the audit
   chain agree by construction (same choke-point, same commit boundary), and the
   sink sees *actions*, not raw LLM turns — `LLMRequested`/`LLMResponded` parity
   for bridged bodies is a known partial (the Action→Execution→Observation triad
   is what the dashboard renders; raw-turn parity would need two further sink
   calls around the model call, deliberately not added yet).
3. **Registry facade.** `loom.registry: name → CallableAgentSpec` built over the
   existing `build_registry` + `BODY_VERIFICATION`. The orchestrator calls the
   registry; `agent_as_tool` remains the adapter that presents a callable agent to
   another agent as a tool.
4. **Governance inherited, not re-declared.** Effective authority = UNION of the
   subtree's side-effects (ADR-014); a callable agent runs containerized (ADR-039);
   cloud-tier callables are cost-gated (ADR-026) and cap at `validity_passed`
   trust (ADR-050 §2a). The registry carries each agent's tier + verification
   posture so the orchestrator and the authz gate see it.
5. **DAG respected.** The registry facade lives where the package DAG allows
   (bodies sit above platform; the orchestrator in lab-platform reaches bodies via
   a posture-map / injected registry, not a reverse import — ADR-016/017/022).

## Consequences

- Zero rewrite of the 24 bodies — they gain a thin uniform `run()` + the `emit`
  callback; their harnesses, tools, and prompts are untouched.
- The orchestrator (Slice 4) has a single, typed surface to call, decoupled from
  each body's internals.
- A body's trust posture travels with its spec, so a cloud-orchestrated composition
  can't silently launder a body past its ADR-050 ceiling.
- Peer/cyclic composition of callable agents remains DEFERRED (ADR-014 §7); a
  general conductor needs ADR-061 (gated on EXP-072). This ADR covers only the
  callable *contract*, not the orchestration topology.

## Amendment 2026-07-14 — home + name (ADR-071)

Loom was absorbed into the lab repo: the substrate now lives at `lab.heddle.runs.*`
(`packages/lab-heddle`), the codename is retired (DB/channels/env/config renamed
`loom→heddle`), and the operator surfaces are Heddle's (spec-unified-lab-gui-2026-07-14).
This ADR's architecture is unchanged and remains accepted; see ADR-071 for the absorption
decision and rename map.
