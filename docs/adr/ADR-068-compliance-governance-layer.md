---
doc_id: adr-068-compliance-governance-layer
title: 'ADR-068: The compliance-governance layer — regulator-legible evidence over the Privileged Core'
zone: lab
kind: adr
status: proposed
owner: m
created: '2026-07-12'
last_updated: '2026-07-12'
tags: [lab, adr, compliance, governance, regulatory, privileged-core, fairness, recordkeeping, evidence, nygard]
depends_on:
- kind: doc
  target: adr-066-privileged-core-deployment-architecture
- kind: doc
  target: adr-042-verifier-grounded-emission
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-065-loom-pipeline-container-mode
- kind: doc
  target: lab-charter
- kind: doc
  target: regulatory-compliance-readiness-2026-07-12
---

# ADR-068: The compliance-governance layer — regulator-legible evidence over the Privileged Core

Status: proposed (2026-07-12). To be ratified when the first regulated vertical edition
ships with a generated dossier a reviewer has actually read.

## Context

The Privileged Core verticals (ADR-066) are, by construction, aimed at regulated
professional domains: legal contract review, clinical documentation, credit decisioning,
fund administration, insurance underwriting, patent prosecution. The
`regulatory-compliance-readiness-2026-07-12` assessment mapped the sixteen articulated
verticals onto ~13 overlapping regimes — the EU AI Act high-risk regime (operative for
Annex-III systems from Aug 2026, with a possible defer to Dec 2027), the NIST AI RMF, SR
11-7 model-risk management, the NAIC Model Bulletin (12-state pilot), Colorado's ADMT rule
(SB 26-189), ECOA/Reg-B adverse-action (statute intact despite the CFPB circular
rescission), HIPAA, GLBA, SEC 17a-4, FDA Part 11 / CSA, PCAOB independence, and USPTO
candor.

The material finding of that assessment: **the architecture already produces the
substance most of these regimes ask for.** Verifier-grounded emission (ADR-042) is
explainability plus an accuracy-evidence trail; the containerization invariant (ADR-039)
is access control plus an execution audit; the result-minimization boundary is data
minimization plus residency control; the `deployable-vertical` certifier (ADR-065) is
validated-performance evidence with fail-closed CIs; the provenance and audit chains
(ADR-013) are the recordkeeping spine.

What was **missing** is the layer that turns that substance into the *legible evidence
artifacts* an auditor, examiner, or third-party-risk reviewer actually requests — a control
matrix, a dossier, an adverse-action notice, a residency attestation, a fairness report, a
retention record, an access-and-SoD trail, a post-deployment monitoring report — and that
does so **honestly**, never asserting that compliance has been achieved. Without a decision
of record, this layer would either be reinvented per vertical (the regimes overlap too
heavily for that to be defensible) or drift toward over-claiming (a legal and trust hazard,
since the lab is not a certification body).

## Decision

Adopt a **compliance-governance layer** as a first-class lab concern, spanning three
packages, and record the eight components (G-C1..G-C8) built on 2026-07-12:

| # | Component | Home | Kind |
|---|---|---|---|
| G-C1 | Fairness eval (disparate-impact / TPR-gap / FP-gap / parity + fail-closed gate) | `lab.eval.fairness` | gate |
| G-C2 | Compliant recordkeeping (WORM hash-chain, retention, legal hold, signed export) | `lab.platform.records_retention` | control |
| G-C3 | Regulatory dossier generator | `lab.eval.compliance.dossier` | artifact |
| G-C4 | Control-mapping framework (regime requirements → architecture controls → matrix) | `lab.eval.compliance.controls` | spine |
| G-C5 | Adverse-action / reason-code artifacts (cite-or-abstain) | `lab.eval.compliance.adverse_action` | artifact |
| G-C6 | RBAC + segregation of duties + Part-11 access audit | `lab.platform.access_control` | control |
| G-C7 | Post-deployment monitoring (drift, incidents, monitoring report) | `lab.observability.vertical_monitor` | gate |
| G-C8 | Data-residency attestation (boundary + container posture, signed) | `lab.eval.compliance.residency` | artifact |

Three decisions govern the layer:

### 1. Evidence, not attestation (the load-bearing principle)

Every artifact this layer emits **describes what the system does and what was measured; none
asserts regulatory compliance.** Concretely, this is enforced in the code, not just the
prose: the control matrix maps requirements to controls with an honest baseline status and
has no "compliant" state; dossiers and residency attestations carry a **mandatory
limitations section** that is always present; adverse-action reasons are **cite-or-abstain**
over grounded verifier results — an ungrounded reason is flagged as incomplete, never
invented. The layer produces the *form* a regulator reads; it never produces the
*conclusion* that only a regulator, auditor, or counsel may reach.

### 2. The control matrix is the spine, and the layer is regime-driven

Because the regimes overlap (the matrix shows the same architecture controls satisfying
requirement-themes across many regimes), the shared spine is a single control-mapping
framework keyed by a per-deployment **regime profile** — which regimes apply to *this*
vertical. Dossier, attestation, and adverse-action generation all read the profile rather
than hard-coding a regime. This is the scarcity-consistent move: one substrate, assembled
per vertical, mirroring the factory pattern of ADR-066.

### 3. Gates fail closed; artifacts abstain

G-C1 (fairness) and G-C7 (monitoring) are **gates** with a three-valued verdict
(`PASS` / `FAIL` / `INCONCLUSIVE`) that fails closed — too few group items or a drifted
window yields `INCONCLUSIVE`/`FAIL`, never a silent pass. G-C2 (records) and G-C6 (access)
are **controls** — append-only, hash-chained, default-deny, SoD-refusing. G-C3/G-C5/G-C8 are
**artifact generators** that abstain rather than fabricate. The fairness gate is the natural
extension of the `deployable-vertical` predicate for any vertical touching a protected class
(credit, insurance, employment); wiring it into `certify_vertical` alongside the leakage
gate is the one remaining integration step (tracked as a follow, backward-compatible).

### What stays human / counsel (invariant)

The layer never decides: the **legal sufficiency** of any artifact, the **compliance
determination** itself, **regime applicability**, DPIA / conformity-assessment sign-off, or
any of the non-code obligations named in the readiness doc (SOC 2 / ISO 27001, BAAs / DPAs,
per-vertical outside counsel). The layer is the input to those human judgments, not a
substitute for them.

## Consequences

- **A regulated-buyer conversation now has concrete artifacts** generated from the
  architecture's own controls (verifier logs, provenance, cert results), not re-keyed into a
  third-party GRC tool — so the evidence stays coupled to what the system actually did.
- **The `deployable-vertical` predicate gains a fairness dimension** (opt-in), and
  recordkeeping/access are now WORM-signed and RBAC+SoD-gated with Part-11 trails.
- **Honesty is now a code invariant, not a promise** — mandatory limitations sections,
  cite-or-abstain reasons, no "compliant" state. The failure mode this guards against is an
  artifact that over-claims, which is worse than no artifact.
- **The form exists; the substance is still to be measured.** The reliability numbers the
  artifacts will eventually cite — real fairness numbers on real cohorts, document-grounding
  precision/recall, NER redaction recall — are `[FINDING]`-tier pre-registered EXPs, not yet
  run. The layer generates the shape; those EXPs supply the evidence. This is named here so
  no reader mistakes "the layer is built" for "the numbers are in."
- **This ADR does not make anything compliant, and says so.** It ratifies scaffolding for
  regulated verticals and the discipline that scaffolding must never overclaim.

## Considered alternatives

- **Buy a GRC / compliance-as-a-service platform.** Rejected: the evidence must be generated
  *from* the architecture's controls (verifier grounding, provenance, cert predicate), and
  the honesty coupling to the real system is the entire point. Re-entering hand-summarized
  claims into an external tool severs that coupling and invites over-claiming.
- **Defer compliance to each vertical, ad hoc.** Rejected: the regime map shows heavy
  overlap (shared controls across ECOA/NAIC/Colorado/EU-AI-Act for the credit-adjacent
  verticals, across HIPAA/Part-11 for the clinical ones). A shared layer is defensible and
  scarcity-consistent; sixteen bespoke compliance stories are neither.
- **Generate "compliant" attestations.** Rejected on principle and on liability: the lab is
  not a certification body; an artifact that asserts compliance is a legal and trust hazard
  and would be the single most damaging thing this layer could emit.

## Cross-references

- [`ADR-066`](ADR-066-privileged-core-deployment-architecture.md) — the deployment
  architecture whose controls this layer renders as evidence.
- [`../research/regulatory-compliance-readiness-2026-07-12.md`](../research/regulatory-compliance-readiness-2026-07-12.md)
  — the regime map, per-vertical regime table, architecture-fit table, and G-C1..G-C8 build
  plan this ADR ratifies.
- [`ADR-042`](ADR-042-verifier-grounded-emission.md), [`ADR-039`](ADR-039-agent-containerization-invariant.md),
  [[adr-013-audit-chains]] — the controls the evidence describes.
- [`ADR-065`](ADR-065-loom-pipeline-container-mode.md) — the `deployable-vertical` certifier
  the fairness gate extends.
- `plan-result-minimization-boundary-2026-07-12` / ADR-067 (reserved) — the boundary whose
  posture G-C8 attests.
