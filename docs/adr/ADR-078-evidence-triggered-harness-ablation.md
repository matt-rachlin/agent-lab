---
doc_id: adr-078-evidence-triggered-harness-ablation
title: 'ADR-078: evidence-triggered harness ablation — narrow ADR-049 to deployable-claim boundaries'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags:
- lab
- adr
- harness
- discipline
- ablation
- deployable-claim
- evidence-boundary
- nygard
depends_on:
- kind: doc
  target: adr-049-harness-design-discipline
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: plan-lab-hardening-2026-07-15
---

# ADR-078: evidence-triggered harness ablation

Status: accepted (2026-07-15). Supersedes
[ADR-049](ADR-049-harness-design-discipline.md).

Date: 2026-07-15
Decider: Matt Rachlin (`ADR049=NARROW`)

## Context

ADR-049 declared a universal five-part harness discipline and made it
immediately governing, including retrospective posture and ablation work across
ADR-039 through ADR-048. The subsequent audit found that zero experiments carry
its `harness-ablation` tag, production harnesses are unablated, and its proposed
trust/tooling surface does not exist. The authoritative campaign assessment
records both the evidence mismatch and the retrospective action list
(`analysis/campaign-2026-07-14/campaign3-assessment-2026-07-15.md:316-326`).

An accepted ADR must distinguish a requirement the lab actually applies from a
research program it has merely described. The lab's ADR policy is append-only:
obsolete decisions are superseded rather than silently rewritten
(`docs/adr/index.md:36-41`).

## Decision

ADR-049 is superseded. Its broad harness trust ladder, scoreboard, tier ladder,
contamination protocol, tags, and retrospective action fleet are not current
requirements. They remain proposed design material that a future experiment or
ADR may adopt explicitly; integration into a production body does not by itself
evidence a harness feature's causal contribution.

The requirement enforced today is narrower:

1. A harness feature may be built, integrated, and used experimentally without
   a retrospective ablation.
2. If that feature is about to be used as causal evidence for a **deployable
   claim**, the claim owner must first pre-register a matched WITH/WITHOUT
   ablation. The pre-registration names the relevant outcome gates, costs, and
   confounds before compute is spent; the resulting claim may say no more than
   the evidence supports.
3. Without that evidence, documentation may describe the feature as an
   implementation or architectural choice, but must not credit it with measured
   lift, a harness trust promotion, or deployable status.
4. No ablations are manufactured retrospectively to justify ADR-039 through
   ADR-048 or any other already-landed document. An ablation is triggered only
   by a prospective deployable claim that needs the feature as evidence. This
   executes the decided `ADR049=NARROW` posture
   (`analysis/campaign-2026-07-14/campaign3-assessment-2026-07-15.md:701-710`).

The ordinary experiment controls remain independently in force when an ablation
is triggered: ADR-004 governs pre-registration/reliability, ADR-008 governs
result trust, and ADR-009 defines the scoreboard claim
(`docs/adr/ADR-004-reliability-discipline.md:32-43`;
`docs/adr/ADR-008-result-trust-lifecycle.md:52-76`;
`docs/adr/ADR-009-scoreboard-objective.md:62-100`). This ADR neither creates nor
implements the general deployable-claim gate. Hardening-plan item 3.6 owns that
future gate and requires its own ADR
(`docs/plans/plan-lab-hardening-2026-07-15.md:68-75`).

## Consequences

- The ten-ADR retrospective ablation fleet in ADR-049 is cancelled; it is not
  backlog debt.
- Existing harness features remain usable, but their presence is configuration
  evidence, not proof of causal lift or deployability.
- Harness-evidence work is funded at a real claim boundary, where its outcome
  can change a deployment decision, rather than to repair the rhetoric of an
  existing ADR.
- The proposed ADR-049 trust states, H1-H6 tiers, five-axis tolerances,
  contamination rule, frontmatter tags, and `lab finding promote --axis
  harness` tooling gain no current enforcement status from this ADR.
- ADR-049 remains in the ledger as the historical broad posture and points
  forward here; this ADR points back to ADR-049 as the superseded decision.

## Considered alternatives

### Fund retrospective ablations across ADR-039 through ADR-048

Rejected by the 2026-07-15 user decision. The campaign assessment classifies
that path as a large fleet with many GPU/cloud hours, whereas narrowing is a
small documentation correction
(`analysis/campaign-2026-07-14/campaign3-assessment-2026-07-15.md:316-326`).

### Silently amend ADR-049 in place

Rejected. It would erase the historical accepted posture and violate the ADR
ledger's supersession policy (`docs/adr/index.md:36-41`).

### Build the general deployable-claim gate here

Rejected as out of scope. The hardening plan reserves that work for item 3.6
and a separate ADR (`docs/plans/plan-lab-hardening-2026-07-15.md:68-75`).
