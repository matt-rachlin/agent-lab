---
doc_id: runbook-authority-union-trust-pattern
title: 'Authority-union: lab pattern for tier-trust from union-of-evidence'
zone: lab
kind: guide
status: active
owner: m
created: '2026-06-17'
last_updated: '2026-06-17'
last_verified: '2026-06-17'
tags:
- lab
- guide
- trust
- adr-014
- adr-008
- mixture-of-agents
depends_on:
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: adr-013-action-authorization
---

# Authority-union: lab pattern for tier-trust from union-of-evidence

**Pattern (ADR-014 §5).** The trust tier of a deployable composition is
the **union (max) over its nodes' tiers**, on the ADR-013 side-effect
ladder (`read → external_read → write_local → irreversible`). A
composition that includes one node that writes locally is itself a
`write_local` composition for purposes of `lab.platform.authz`, ADR-026
spend caps, and ADR-008 trust gating.

This is structurally **Mixture-of-Agents applied to TRUST** rather than
to response QUALITY: Wang et al. ICLR'25 MoA layers proposers and
aggregates their outputs to lift response quality; the lab unions
node authorities and aggregates them to lift composition authority.
The mechanism is the same; the axis of aggregation differs.

## Why the lab makes the choice

Three options for trust on a composition:

1. **Min-tier** — composition trust = lowest node trust. Penalizes
   composition for any single weak node. The right rule when the
   weakest link genuinely cripples the composition; the wrong rule
   when nodes are independently meaningful.
2. **Mean-tier** — average over nodes. Statistically pleasant but
   defeats the safety argument (a composition with one
   `irreversible` node should NOT inherit a `read` average).
3. **Union/max-tier** — composition trust = highest authority any
   node holds.

The lab picks option 3 because the authorization question we want to
answer is "does this composition cross a *capability* boundary the
runtime needs to gate?" Crossing it once is crossing it. The
spend-cap argument is the same: ADR-026 caps fire on the maximum
tier touched per actor-day, not on the average.

## How the lab implements it

- `lab.platform.composition._max_side_effect()` computes the max
  over a list of `Tool`s.
- `agent_as_tool()` records this on the wrapped Tool's `side_effect`
  field so the parent orchestrator sees the worker's true reach.
- `pipeline()` records per-stage outputs and the orchestrator can
  fold per-stage authorities.
- `blackboard()` runs each specialist under the controller's
  authority budget — same union rule applies.

## Where the lab differs from published practice

Industry frameworks treat budgets as **soft caps** (Anthropic's
documented hard caps are runtime-enforced but per-run, not
cross-run). The lab pre-registers `actor_spend_caps` in Postgres and
gates *across runs* via ADR-026. The union rule lets the gate fire
correctly on compositions that escalate tier transitively (a tier-0
research body that calls a tier-1 verifier sub-agent is a tier-1
composition).

No published framework documents this rule as a first-class
construct. Google A2A and AgentScope's per-agent capability
declarations get close but stop at single-agent authority; OpenAI
Agents SDK guardrails wrap one composition with one tripwire but
don't union authorities across hops.

## When NOT to use this rule

- **Read-only fan-out + reduce** where every worker is provably
  `read` — composition is `read` regardless of how many workers.
  The union-max degenerates to the same answer, but framing the
  rule as "min over a set of reads" loses no information.
- **Compositions wrapped by an orchestrator with explicit
  override**. A trusted orchestrator that knows it'll only consume
  read-shaped slices of write-capable workers can explicitly
  downcast its own claimed authority. ADR-013's `allow_side_effects`
  is the seam.

## Publication potential

This rule + the per-actor per-day spend cap (ADR-026) is the
lab's most-publishable original methodology in the agent-platform
space. The 4-agent literature survey (2026-06-16) found no public
framework with equivalent rigor. A short methods paper covering:

- The composition-authority semantics (this rule)
- ADR-026 token-volume cost proxy for unpriced cloud models
- The trust lifecycle gate (ADR-008) that uses authority-union as
  input

... would be a defensible contribution to the agent-deployment-
methodology literature.
