---
doc_id: regulatory-compliance-readiness-2026-07-12
title: 'Regulatory & compliance readiness for Privileged Core vertical systems'
zone: lab
kind: guide
status: active
owner: m
created: '2026-07-12'
last_updated: '2026-07-12'
last_verified: '2026-07-12'
tags: [lab, readiness, regulatory, compliance, governance, privileged-core, vertical]
depends_on:
- kind: doc
  target: adr-066-privileged-core-deployment-architecture
- kind: doc
  target: plan-privileged-core-factory-2026-07-12
- kind: doc
  target: plan-result-minimization-boundary-2026-07-12
- kind: doc
  target: privileged-core-vertical-systems-readiness-2026-07-12
---

# Regulatory & compliance readiness

**Question.** What regulatory and compliance environments do the Privileged Core verticals (ADR-066)
touch, how ready is the lab to build applications under them, and what must we build to be ready?

**Verdict.** The architecture is a **strong structural fit** for where AI governance is converging —
it was, in effect, designed to the shape regulators demand (human oversight, transparency,
auditability, validated performance, data governance). But regulatory readiness is **not only
technical**: a defined **compliance/governance layer** must be built on top of the factory, and
several pieces are **organizational/legal** (certifications, per-vertical counsel) that the lab
equips but cannot itself supply. Verdict: **strong foundation, ~60–70% of the technical controls
already exist, compliance-layer + org pieces are the gap.** No sensitive-data or high-risk vertical
ships until that layer exists and the accountable licensed human is in the loop.

## 1. The regulatory landscape

### 1.1 The governing reality: fragmented, fast-moving, and converging

As of mid-2026 the environment is a moving target. The **EU AI Act** high-risk obligations become
operative **2 Aug 2026** (a provisional "Digital Omnibus" may defer Annex III use-cases to **Dec
2027**, but the operative posture is now). The **US** is a patchwork: the **NAIC Model AI Bulletin**
is adopted by over half the states with a **12-state market-conduct AI examination pilot running
Jan–Sep 2026**; **Colorado** rewrote its 2024 AI law into the narrower **ADMT** framework (SB 26-189,
effective **Jan 2027**); a **Dec 2025 federal executive order** + a DOJ task force are actively
fighting to **preempt** state AI laws; and the **CFPB rescinded its 2022/2024 AI adverse-action
circulars** (the *statutory* ECOA/Reg B duty to give specific adverse-action reasons still stands —
only the guidance was withdrawn).

**The load-bearing consequence for how we build:** do **not** chase each jurisdiction's shifting
text. Build to the **strict intersection** — which is stable — because the EU AI Act high-risk shape
plus NIST AI RMF plus SR 11-7 plus the NAIC bulletin all demand the *same seven things*, and
satisfying that superset satisfies almost every regime. Make everything **configurable per
jurisdiction/vertical** and treat the intersection as the floor.

### 1.2 The stable intersection — what (nearly) every regime requires

| Requirement theme | Where it comes from |
|---|---|
| **Human oversight / a human of record** | EU AI Act Art. 14; NAIC bulletin; SR 11-7; Colorado ADMT; UPL / practice-of-medicine / investment-advice statutes |
| **Transparency / explainability** (why this output) | EU AI Act; ECOA/Reg B adverse-action reasons; EU AI Act transparency; USPTO/ABA duty of candor |
| **Automatic logging + recordkeeping/retention** | EU AI Act Art. 12 (≥6-mo logs); SEC 17a-4 (WORM); SAR retention; 21 CFR Part 11; SOX/PCAOB AS 1215 |
| **Risk management + validated performance** | EU AI Act Art. 9; SR 11-7 model validation; FDA CSA; NIST AI RMF |
| **Data governance** (quality, provenance, minimization) | EU AI Act Art. 10; GLBA; HIPAA; GDPR; state privacy |
| **Post-market / ongoing monitoring** | EU AI Act Art. 72; FDA post-market; SR 11-7 ongoing monitoring |
| **Fairness / non-discrimination testing** | EU AI Act; ECOA disparate impact; NAIC bulletin; Colorado ADMT; NYC LL144 |

### 1.3 Cross-cutting regimes (apply across many verticals)

- **Data privacy & security:** GLBA (+ Safeguards Rule), HIPAA (Privacy + Security + HITECH),
  CCPA/CPRA + state privacy, GDPR (EU), NYDFS 500, NAIC Insurance Data Security Model Law.
- **Financial model risk & books-and-records:** SR 11-7 / OCC model-risk management, SEC 17a-4
  (immutable retention), SOX.
- **AI-specific governance:** EU AI Act, NIST AI RMF (+ GenAI profile), state ADMT laws, sectoral
  AI (NAIC, SEC predictive-analytics posture, FDA AI/ML SaMD).
- **Vendor / third-party risk:** every regulated buyer imposes TPRM — SOC 2 Type II / ISO 27001,
  security questionnaires, a shared-responsibility model, BAAs (HIPAA) / DPAs (GDPR).

### 1.4 Per-vertical regime map, and the accountable human

The invariant that keeps us lawful: **the system is a tool the licensed professional uses; it is not
the regulated actor.** The accountable human below is who owns the decision the architecture
escalates to.

| Vertical | Primary regimes | Accountable licensed human | The killer obligation |
|---|---|---|---|
| Legal | ABA Model Rules (1.1/1.6/5.3/5.5), privilege, work-product, UPL | the attorney of record | no UPL; competence; confidentiality |
| Insurance | State DOI, NAIC AI Bulletin, GLBA, unfair-trade | the licensed producer / insurer | AI-governance exam readiness; no unfair discrimination |
| Investment research | SEC/FINRA, **Reg AC**, MNPI/Reg FD, 17a-4 | the research analyst (attests) | analyst certification; MNPI walls; recordkeeping |
| Compliance/surveillance | BSA/AML, FinCEN, OFAC, SAR **non-disclosure** | the compliance officer (files SAR) | false-negative risk; SAR confidentiality; exam trail |
| Credit underwriting | ECOA/Reg B, FCRA, fair lending, SR 11-7, UDAAP | the credit officer | adverse-action reasons; disparate-impact testing |
| Audit | PCAOB, AICPA, **auditor independence**, SOX, AS 1215 | the engagement partner | independence (a tool relationship can impair it); workpaper retention |
| Post-trade ops | SEC/FINRA, CSDR, books-and-records | the operations/controller | settlement accuracy; immutable records |
| Software eng | IP/licensing, SOC 2 (if regulated client) | the engineer/reviewer | (lightest) secure SDLC |
| Scientific research | research integrity, IRB/human-subjects, data-use, HIPAA if clinical | the PI / author | reproducibility; human-subjects; no fabrication |
| Astronomy | data policies, embargo, time-allocation governance | the astronomer | (lightest) embargo/priority |
| Systematic trading | SEC/CFTC/FINRA, market-manipulation, algo controls, 17a-4 | the trader / risk officer | not investment advice; algo governance; recordkeeping |
| Clinical coding | **HIPAA/HITECH**, **False Claims Act**, CMS coding, OIG | the certified coder / physician | no upcoding (fraud); PHI; certified-coder sign-off |
| Cybersecurity | SEC cyber disclosure, breach-notification, CIRCIA, SOC 2 | the incident commander / CISO | false-negative; the AI-in-the-pipeline is itself an attack surface |
| Manufacturing QA | **FDA QSR/21 CFR 820 + Part 11**, AS9100, ISO 9001, **ITAR/EAR** | the quality engineer / MRB | validated inspection; e-records (Part 11); export control |
| Fund administration | Investment Company/Advisers Act, custody rule, ASC 820 valuation | the fund administrator / valuation committee | NAV accuracy; valuation governance; recordkeeping |
| Patent & IP | USPTO rules, **duty of candor (Rule 56)**, UPL, **USPTO AI-use guidance**, export control | the patent attorney/agent | no fabricated art (candor); pre-filing confidentiality; UPL |

## 2. Architecture fit — the good news

The Privileged Core controls map directly onto §1.2's intersection. This is not a coincidence: the
architecture and the emerging regulation are answers to the same problem.

| Regulatory requirement | Privileged Core control (built / building) |
|---|---|
| Human oversight / human of record | The escalation channel + the invariant that the accountable act stays human; the human-gate is non-bypassable (like the authz gate). **HAVE** |
| Transparency / explainability | Verifier-grounded emission — every output cited to a source (ADR-042; the V1 document-grounding verifier). **HAVE** |
| Automatic logging + recordkeeping | The `ProvenanceLog` + `ExpRun`/Loom event log + audit chains + `records_retention` WORM. **HAVE (G-C2 built)** |
| Risk management + validated performance | Pre-registration + measured reliability + `certify_vertical` (`deployable-vertical`, pass^k, CIs). **HAVE** |
| Data governance / minimization | The result-minimization boundary + containerization (ADR-039). **HAVE (built to M4)** |
| Post-market monitoring | Loom observability + `lab.observability.vertical_monitor` (drift + incident + report). **HAVE (G-C7 built)** |
| Fairness / non-discrimination testing | `lab.eval.fairness` — disparate-impact / TPR-gap / FP-gap / parity + fail-closed gate. **HAVE (G-C1 built)** |

**Net:** the hard technical controls the strictest regimes demand are largely the ones we just built
(the factory). What is missing is the **compliance/governance layer** that turns those controls into
regulator-legible *evidence*, plus fairness testing and compliant retention.

## 3. What we must build — the compliance/governance layer

Prioritized. These sit on top of the factory (the boundary, verifiers, certifier, provenance).

| # | Component | Closes | Serves |
|---|---|---|---|
| **G-C1** | **Fairness / disparate-impact evaluation** — extend `certify_vertical` with subgroup performance + disparate-impact metrics + a fairness gate | EU high-risk, ECOA, NAIC, ADMT, LL144 | credit, insurance, employment-adjacent |
| **G-C2** | **Compliant recordkeeping** — immutability / WORM / retention-schedule / legal-hold / e-discovery export on the provenance + event logs; 21 CFR Part 11 e-records | EU Art. 12, SEC 17a-4, SAR, Part 11, SOX | nearly all |
| **G-C3** | **The regulatory dossier generator** — assemble the *technical file / model card / validation report / intended-use / human-oversight description / risk assessment / FRIA* from the pre-reg + cert + provenance + control-map. **Highest leverage** — every regulated deployment needs the dossier | EU conformity, SR 11-7, FDA, NIST | all regulated verticals |
| **G-C4** | **Control-mapping framework** — a registry mapping architecture controls → each regime's requirements → a per-deployment **control matrix** (the evidence a regulator/auditor/TPRM asks for) | all | all regulated verticals |
| **G-C5** | **Explainability / adverse-action artifact** — a verified, per-decision reason set (cite-grounded) | ECOA/Reg B, EU transparency | credit, insurance, benefits |
| **G-C6** | **Regulated-grade access control + SoD** — RBAC + segregation-of-duties + access audit on the ADR-013 authz layer | HIPAA/GLBA security, SOX, Part 11 | all sensitive-data verticals |
| **G-C7** | **Post-deployment monitoring / drift / incident** — performance-drift alerts + an incident log + an ongoing-validation record on Loom observability | EU Art. 72, FDA post-market, SR 11-7 | all regulated verticals |
| **G-C8** | **Data-residency attestation** — turn the boundary/containment into a signed residency + zero-egress attestation | GDPR, GLBA, state privacy, TPRM | cross-border / sensitive-data |

### The non-code needs (name them honestly)

Regulatory readiness is not all software. These are required and the lab **equips** them but cannot
self-supply:

- **Organizational certifications:** SOC 2 Type II, ISO 27001 — table stakes for a regulated buyer's
  TPRM. The architecture's audit trail + access controls + containment are the *evidence*; the
  certification is an external audit engagement.
- **Per-vertical, per-jurisdiction legal/compliance counsel.** The regime map above is a starting
  point, not legal advice; the specifics move (CFPB rescissions, Colorado rewrite, EU deferral,
  federal preemption fight). Each live deployment needs counsel and a compliance SME of record.
- **Contracting posture:** BAAs (HIPAA), DPAs (GDPR), the shared-responsibility model, and the
  explicit **"tool, not regulated actor"** contractual framing.
- **The accountable-human invariant, enforced.** The single most important legal control: the
  system never makes the licensed decision. This is architectural (the non-bypassable human-gate)
  and must be validated per vertical (UPL, practice-of-medicine, investment-advice, auditor
  independence).

## 4. Readiness verdict and sequencing

**Ready to start? Yes, for the technical build-out** — G-C1..G-C8 are engineering on top of the
factory, sequenced behind the factory's own remaining milestones (the reliability EXPs, Loom
wiring). **Ready to deploy a regulated vertical? Not yet** — a high-risk or sensitive-data vertical
needs the compliance layer built *and* the org/legal pieces in place *and* counsel of record.

Recommended order: **G-C4 (control-map) + G-C3 (dossier generator) first** — they are the
regulator-legible evidence layer and reuse everything already built; then **G-C1 (fairness)** and
**G-C2 (recordkeeping)** as the two hardest-obligation closers; then **G-C6/G-C7/G-C8**. A companion
ADR (a compliance/governance-layer ADR) should ratify this layer when the first components land.
Same discipline as the factory: engineering gated by `just check`; any measured claim (a fairness
metric, a validation number) is a pre-registered finding.

**Built 2026-07-12 — the full G-C1..G-C8 layer (ratified as [[adr-068-compliance-governance-layer]]):**

- **G-C4** — `lab.eval.compliance.control_matrix`: 21 requirements across 13 regimes → 7 controls
  → 3 regime profiles.
- **G-C3** — `generate_dossier` / `render_markdown`: the technical file assembled from the cert +
  control matrix + provenance, with an always-present limitations section and no compliance
  overclaim.
- **G-C2** — `lab.platform.records_retention`: a hash-chained tamper-evident `WormProvenanceSink`
  that drops into the boundary's `ProvenanceLog`, + retention schedules, legal hold, and signed
  e-discovery export.
- **G-C1** — `lab.eval.fairness`: disparate-impact (four-fifths), TPR-gap (equal-opportunity),
  FP-gap, statistical-parity, each with bootstrap CIs, behind a fail-closed `PASS/FAIL/INCONCLUSIVE`
  gate (DI ≥ 0.8 default). The natural extension of the `deployable-vertical` predicate for any
  protected-class vertical; wiring it into `certify_vertical` alongside the leakage gate is the one
  remaining backward-compatible integration step.
- **G-C5** — `lab.eval.compliance.adverse_action`: cite-or-abstain reason codes over *grounded*
  verifier results — an ungrounded reason is flagged incomplete, never invented.
- **G-C6** — `lab.platform.access_control`: RBAC (least-privilege default-deny) + segregation of
  duties (fail-closed on a conflicting assignment, override logged) + a Part-11 access-audit log;
  complements (does not subsume) the ADR-013 `authz` tool-call gate.
- **G-C7** — `lab.observability.vertical_monitor`: sustained-drift detection, an incident log
  (WORM-sink seam), and a monitoring report — the post-market surveillance record.
- **G-C8** — `lab.eval.compliance.residency`: a signed data-residency + boundary/container-posture
  attestation that describes configuration and never claims compliance.

**~181 tests across the layer, all gates green** (ruff + format + mypy + pyright + pytest). The
honesty discipline held throughout: mandatory limitations sections, cite-or-abstain reasons, no
"compliant" state anywhere. **What is still open is the *substance*, not the *form*:** the
reliability numbers these artifacts will cite — real fairness numbers on real cohorts, V1
document-grounding precision/recall, NER redaction recall — are `[FINDING]`-tier pre-registered
EXPs not yet run (they need GPU/cloud spend and operator go-ahead). And the org/legal pieces (SOC 2
/ ISO 27001, per-vertical counsel, BAAs/DPAs) the lab equips but cannot self-supply.

## Cross-references

- ADR-066 — the architecture whose controls this layer makes regulator-legible.
- `plan-privileged-core-factory-2026-07-12` — the substrate this builds on (boundary, verifiers, certifier).
- `plan-result-minimization-boundary-2026-07-12` — the confidentiality/data-governance control.
- `privileged-core-vertical-systems-readiness-2026-07-12` — the (non-regulatory) readiness audit.
- Sources (mid-2026 regulatory state): EU AI Act (digital-strategy.ec.europa.eu; artificialintelligenceact.eu; Holland & Knight); NAIC 2026 (actuary.info); Colorado SB 26-189 (Norton Rose Fulbright; Consumer Finance Monitor); ABA financial-services AI survey.
