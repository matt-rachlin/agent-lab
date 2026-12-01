---
doc_id: adr-066-privileged-core-deployment-architecture
title: 'ADR-066: The Privileged Core — verifier-grounded two-tier deployment architecture for vertical agent systems'
zone: lab
kind: adr
status: proposed
owner: m
created: '2026-07-12'
last_updated: '2026-07-12'
tags: [lab, adr, privileged-core, deployment, architecture, vertical, boundary, verifier-grounded, nygard]
depends_on:
- kind: doc
  target: lab-charter
- kind: doc
  target: adr-042-verifier-grounded-emission
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-050-hierarchical-orchestration-cloud-tier
- kind: doc
  target: adr-065-loom-pipeline-container-mode
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-008-result-trust-lifecycle
---

# ADR-066: The Privileged Core — verifier-grounded two-tier deployment architecture

Status: proposed (2026-07-12). To be ratified when the first vertical edition ships as a
Loom eval-certified pipeline container running behind a live result-minimization boundary,
with a per-vertical labelled reliability number on record.

## Context

Across a large body-of-work exercise (the sixteen-edition "Privileged Core" white-paper
library, `~/outputs/claude/decks/`, and the `/whitepaper` skill that regenerates it) we
articulated — repeatedly, across sixteen distinct professional domains from legal contract
review to fund-administration NAV strikes to observatory astronomy — one recurring
**deployment architecture** for putting agents into high-stakes work. The same shape held in
every domain; only the documents and the verifiers changed. That architecture is not new
research: it is the pattern the lab already half-runs, distributed across several ADRs and the
Loom platform. This ADR **names it, unifies it, and makes it referenceable**, and it records
the one component the pattern requires that the lab does **not** yet have.

The pattern answers the two barriers that stall generic AI at the door of consequential work:

- **Trust.** A model that emits a confident wrong answer is worse than no help, because every
  output must then be re-verified by a human and the productivity gain evaporates. In a
  professional setting a wrong output is a liability event (a denied claim, a mispriced NAV, a
  polluted scientific record, a missed breach).
- **Confidentiality.** Sensitive data (PII, PHI, privileged material, positions, source IP,
  pre-filing disclosures) cannot be shipped to a third-party cloud, and "we don't train on it"
  is not a control a general counsel, a compliance officer, or a privacy officer can inspect.

The lab already holds most of the answer:

| Architectural element | Existing lab machinery |
|---|---|
| Emit only what you can verify (cite-or-abstain) | **ADR-042** verifier-grounded emission + the verification registry + `lab.bodies.*` (e.g. `research_assistant`, EXP-053 line) |
| A fleet of narrow, sandboxed local agents | **ADR-039** containerization invariant + `container_spec`/`container_runner` (egress-deny) + the 40-body `lab.bodies.*` framework |
| An orchestrator over a fleet | **ADR-050** hierarchical orchestration + **Loom** (Slices 0–4, the event-sourced substrate) |
| Packaged, deployable vertical automators | **ADR-065** Loom Mode B — eval-certified pipeline containers (`PipelineSpec`, typed JSON-Schema IO, stdin→stdout job harness, cert predicate) |
| Reliability measured, not asserted | **ADR-004** pre-registration + **ADR-008** trust ladder + **ADR-009** scoreboard + `ExpRun` + contamination discipline |
| A reproducible audit trail | Loom's append-only event log (ADR-062) + `ExpRun` trace + audit chains (ADR-013) |

There is exactly **one missing component**, and the audit for this ADR confirmed it: a search
of `packages/` for result-minimization / data-boundary / redaction / de-identification returns
nothing. The lab has *container-level* containment (egress-deny) but not the *result-level*
**confidentiality boundary** the pattern requires for sensitive-data verticals.

## Decision

**Adopt "the Privileged Core" as the lab's named deployment architecture for vertical agent
systems.** A vertical agent system is built as two tiers separated by one enforced boundary:

1. **The orchestration tier.** A capable model (per ADR-050 / Loom, typically a cloud-tier
   open-weight model) plans and coordinates the work but **operates on abstractions** — task
   descriptions, structured flags, de-identified tokens, counts, verified/needs-review status.
   It never receives raw sensitive data.

2. **The sandboxed local tier.** A fleet of narrow, verifier-grounded `lab.bodies.*` agents,
   each under the ADR-039 containerization invariant, is the **only** tier that touches raw
   data, runs inference over it, or issues tool calls against it. Each agent emits a result
   **only when it is verified against a source of truth** (ADR-042) — the domain's ground-truth
   referee (a clause, a reconciliation, a compiler, a plate solve) — and escalates everything
   unverifiable to a human.

3. **The boundary (NEW — the required build).** Between the tiers sits a **result-minimization
   boundary**: a typed, minimized, logged interface across which only structured, de-identified
   results may pass upward. It is defined by three levers — (a) **structured returns** (flags
   and codes, not prose); (b) **redaction / tokenization** (sensitive entities replaced by
   stable tokens, the token→value map held only on the local tier); (c) **human-in-the-loop**
   for anything that must surface verbatim. Every crossing is logged, yielding a *per-crossing
   provenance record* — the claim that is stronger than "the cloud sees nothing": *here is
   exactly what left the local tier.* This component does not exist and MUST be built; see
   Consequences and the follow-on ADR/spec.

A **vertical edition** is then, concretely: a **Loom eval-certified pipeline container**
(ADR-065) composing verifier-grounded bodies on the local tier behind the boundary, orchestrated
per ADR-050, and certified by a **per-vertical labelled reliability eval** (below). This is the
lab's new deliverable class — the market-facing articulation is a white-paper edition; the
engineering artifact is a certified pipeline container.

### The boundary is two axes, not one

ADR-050 §2a already caps a cloud-orchestrated result's **trust** at `validity_passed`. The
Privileged Core boundary adds the orthogonal **confidentiality** axis: for a sensitive-data
vertical, the cloud orchestrator must not *see* the raw data, independent of how much it is
*trusted*. The result-minimization boundary is the single control that enforces both — it is a
trust boundary and a confidentiality boundary at once. A local-only orchestration configuration
(everything on-box) collapses the confidentiality axis but the boundary's minimization and
provenance-logging still apply.

### Measured reliability is a system-level predicate

"Deployable agent" (ADR-009) is a body-level predicate. A vertical edition needs a
**system-level** one: `deployable-vertical` = the pipeline clears its per-vertical labelled
reliability eval (accuracy / false-positive rate on the verified channel, with bootstrap CIs,
pass^k fail-closed, per ADR-065's cert predicate) **and** the boundary's provenance log
demonstrates zero raw-data leakage on a held-out probe. Both are pre-registered (ADR-004). The
verified-channel error rate is the number the whitepapers promise "in writing" — it is
produced here, not asserted.

### What stays human (invariant)

The accountable act stays human in every edition — the recommendation, the diagnosis, the
sign-off, the license, the discovery claim, the money-at-risk decision. The architecture removes
the verifiable grind and routes the judgment to the accountable professional. This is the honest
line the whitepapers hold and the deployment architecture enforces structurally (the escalation
channel is not optional).

## Consequences

- **The pattern is now referenceable.** Whitepaper editions, vertical-system builds, and the
  charter cite `ADR-066` for the architecture rather than re-deriving it. The `/whitepaper`
  skill's editions become the market articulation of a real, named lab architecture.
- **One component is now a committed build:** the result-minimization boundary. Its spec + build
  plan is `plan-result-minimization-boundary-2026-07-12` (the three levers, the typed crossing
  contract, the vault/token lifecycle, the per-crossing provenance log, the canary leakage probe +
  acceptance gate, and the `lab.platform.result_boundary` component design); ADR-067 ratifies it.
  Until it exists, sensitive-data
  verticals cannot run cloud-tier orchestration safely — they are local-only (which is a valid
  first configuration, and the honest scope for any pre-boundary pilot).
- **Domain-verifier libraries become a recognized workstream.** ADR-042's registry frames it;
  the existing verifiers (lean / z3 / sympy / hypothesis / citation-minicheck) are
  math/code/citation-shaped. Each vertical needs its ground-truth referee built as a registered
  verifier (clause-check, reconciliation, spec-conformance, chart-support, plate-solve, …).
- **The delivery vehicle already exists.** A vertical edition ships on Loom Mode B (ADR-065), so
  it is observable, steerable, budget-capped, and cert-gated for free. No new packaging path.
- **The method invariant holds.** A vertical edition is pre-registered, gated on the trust
  ladder, persisted via `ExpRun`/the event log, and contamination-checked exactly like any lab
  finding. `deployable-vertical` without its labelled eval and its zero-leakage probe is
  `demo`, not `deployable`, and is demotable by audit.
- **Cost/scope realism.** This is a downstream *program* (like Loom), sequenced behind the
  Agents-track mission and the research tracks, not ahead of them; it reuses the platform rather
  than forking it. Readiness and the gap-closing plan are in
  `privileged-core-vertical-systems-readiness-2026-07-12`.

## Considered alternatives

- **Leave the pattern implicit (status quo).** Rejected: sixteen editions and the real machinery
  already embody it; leaving it unnamed means every vertical build re-derives the boundary and
  the eval, and the confidentiality gap stays invisible. Naming it surfaces the one missing
  component.
- **Fold everything into Loom Mode B (ADR-065) with no separate ADR.** Rejected: ADR-065 is the
  *packaging/execution* decision (pipelines on the event log); it explicitly inherits trust and
  containerization but does not define the confidentiality boundary or the two-tier
  result-minimization discipline. The Privileged Core is an architectural pattern that *uses*
  Mode B as its delivery vehicle; conflating them would bury the boundary requirement.
- **Treat the boundary as pure prompt discipline** (tell the orchestrator not to look). Rejected:
  a confidentiality control that depends on a prompt is not a control. The boundary must be a
  typed, enforced interface with a provenance log, or it does not satisfy a privacy officer.
- **Require local-only orchestration for all verticals** (no boundary needed). Rejected as the
  general answer: it forfeits the cloud-tier reasoning many hard verticals need (ADR-050) and
  the charter's open-weight-cloud default. Local-only is retained as the valid *pre-boundary*
  and *maximum-sensitivity* configuration, not the only one.

## Cross-references

- `lab-charter` § Direction amendment 2026-07-12 — the mission framing this ADR serves.
- ADR-042 (verifier-grounded emission) — the local tier's emission contract.
- ADR-039 (containerization invariant) — the local tier's isolation.
- ADR-050 (hierarchical orchestration, §2a trust ceiling) — the orchestration tier + the trust axis.
- ADR-065 (Loom pipeline container mode) — the vertical-edition delivery vehicle.
- ADR-009 (scoreboard) / ADR-008 (trust ladder) / ADR-004 (pre-registration) — the measured-reliability spine, extended here to `deployable-vertical`.
- `privileged-core-vertical-systems-readiness-2026-07-12` — the readiness audit + gap-closing plan.
- `plan-result-minimization-boundary-2026-07-12` — the boundary component spec + build plan (the G1 deliverable).
- The white-paper library (`~/outputs/claude/decks/the-*core*.pdf`) + the `/whitepaper` skill — the market articulation of this architecture across sixteen verticals.
