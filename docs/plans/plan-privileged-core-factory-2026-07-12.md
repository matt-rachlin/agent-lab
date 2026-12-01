---
doc_id: plan-privileged-core-factory-2026-07-12
title: 'Build plan: the Privileged Core factory (shared substrate for vertical agent systems)'
zone: lab
kind: plan
status: active
owner: m
created: '2026-07-12'
last_updated: '2026-07-12'
last_verified: '2026-07-12'
tags: [lab, plan, privileged-core, factory, boundary, verifier, eval, ingestion]
depends_on:
- kind: doc
  target: adr-066-privileged-core-deployment-architecture
- kind: doc
  target: plan-result-minimization-boundary-2026-07-12
- kind: doc
  target: privileged-core-vertical-systems-readiness-2026-07-12
- kind: doc
  target: adr-042-verifier-grounded-emission
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-065-loom-pipeline-container-mode
---

# Build plan — the Privileged Core factory

**Goal.** Build the shared substrate that makes any of the sixteen Privileged Core verticals
(ADR-066) *assembly* rather than a from-scratch project. The leverage: every vertical is the same
architecture with the knowledge base and the verifier swapped — so build the reused pieces once.

**In scope (this plan):** four workstreams —
- **WS1** the result-minimization boundary (`lab.platform.result_boundary`),
- **WS2** the reusable domain-verifier families,
- **WS3** the vertical-eval harness + labelling assist + the `deployable-vertical` predicate,
- **WS4** the robust document-ingestion / KB layer.

**Deferred (not this plan, by decision):** the vertical scaffolder (`loom vertical new`); Tier-3
(building a full reference vertical end-to-end); domain connectors/adapters; WS1-M6 (first
sensitive-vertical dry-run). These wait until the substrate exists.

**Where the code lands.** The substrate is **core-library**, not experimental: the boundary is a
platform primitive, the verifier families register through the ADR-042 registry and immediately
improve every `lab.bodies.*` agent, and the ingestion layer is a `lab-rag` improvement every RAG
body uses today. So WS1–WS4 land in `packages/lab-platform`, `lab-rag`, `lab-eval` and the
verification registry — dual-use infrastructure. Only the vertical *products* (the sixteen editions)
live under `~/code/experimental/` until one is certified (charter § scarcity discipline).

**Phase-A status (2026-07-12): BUILT.** WS1-M1/M2 (`lab.platform.result_boundary`, 50 tests incl. a
Hypothesis no-leak property test), WS2-M0/M1 (`lab.platform.domain_verify` — the family SDK + V4
numeric-recompute + V2 reconciliation, 54 tests), and WS4-M1/M2 (`lab.rag.ingest` +
`provenance_chunk`, 18 tests — real PDF via the existing pymupdf dep, citable-span round-trip) all
landed green (ruff + format + mypy + pyright + 122 unit tests). `python-ulid` declared directly on
lab-platform. **Phase-B engineering also BUILT (2026-07-12):** WS1-M3 (`DomainRuleDetector` +
`register_domain_rules`) + WS1-M4 (`LeakageProbe` canary harness + `redaction_recall` with
bootstrap CI) — the boundary's cert hooks; and WS2-M2 (`DocumentGroundingVerifier` V1 + the
pluggable `GroundingBackend`/`ContradictionBackend` seam + a default deterministic backend,
consuming WS4 `resolve_span` output). 45 more tests (194 across the factory). **Remaining:** the
`[FINDING]` milestones (WS2-M3 V1 reliability EXP, the WS1-M3 NER-layer recall) which need a
pre-registered sweep + labelled data + spend; WS1-M5 (Loom wiring); WS2-M4 (V3/V5).
**WS3 also BUILT (2026-07-12):** `lab.eval.certify_vertical` — the `deployable-vertical` certifier
(verified-channel accuracy/FP with the EXP-053 three-way instrument + bootstrap CI + pass^k + the
WS1-M4 LeakageProbe gate → CERTIFIED/NOT_CERTIFIED/INCONCLUSIVE, fail-closed). 15 tests.
**The factory's buildable-now engineering skeleton is complete** — boundary M1-M4, verifiers
V1/V2/V4, ingestion+spans, and the certifier — 209 tests across the factory. Remaining is the
spend-bearing reliability findings, the two more verifier families, and the Loom wiring.

**Method discipline (invariant).** Pure engineering is gated by `just check`. Any **reliability
claim** — a verifier's precision/recall, the `deployable-vertical` predicate — is a **finding**:
pre-registered (ADR-004), N≥8 / bootstrap CI, `ExpRun`, contamination-checked, trust-laddered
(ADR-008), scoreboarded (ADR-009). Milestones below are tagged **[ENG]** (engineering, tests only)
or **[FINDING]** (produces a pre-registered measured claim; needs a sweep/compute). Verifiers with
tool access obey ADR-039 containerization.

---

## WS1 — Result-minimization boundary

Spec of record: `plan-result-minimization-boundary-2026-07-12` (ratified by ADR-067 at triage).
This workstream executes that spec's M1–M5 (M6, the first sensitive-vertical dry-run, is deferred
with Tier-3). All **[ENG]** — the boundary's correctness is a *test/probe* property, not a model
reliability claim, until it runs on a real vertical.

| ID | Milestone | Delivers | Blocked by |
|---|---|---|---|
| WS1-M1 | `Crossing` envelope + `CrossingSchema` allowlist + `cross()` skeleton (validate/reject + log pass-through) + the wiring lint (a result reaching the orchestrator not via `cross()` fails the build) | the invariant, F1, F4 | — **(unblocked now)** |
| WS1-M2 | `Vault` (run-scoped token↔value, local-only) + `Tokenizer` (pattern layer) + structured-return enforcement (no free prose) | F2/F3, N3 | WS1-M1 |
| WS1-M3 | `EntityDetector` layered: patterns → per-vertical domain-rule plugin → a small **local** NER layer | recall for real docs | WS1-M2, (WS4 for real inputs) |
| WS1-M4 | `LeakageProbe` (canary harness) + redaction-recall eval; the zero-canary-cross gate | §7 acceptance gate; feeds WS3 cert | WS1-M3 |
| WS1-M5 | Loom wiring: route local results through `cross()` on the orchestration path; `runtime_gate` bypass check; `orchestrator_locus: cloud\|local` config | boundary live in the platform | WS1-M4, Loom Mode B |

Note the local-NER pick (WS1-M3) is the one download/decision: a compact offline token-classifier
inside the 12 GB envelope; measured recall decides. Deferred sub-decision, not a blocker for M1–M2.

---

## WS2 — Reusable domain-verifier families

Five families cover ~all sixteen verticals. Each registers through the ADR-042 verification registry
and is immediately usable by existing bodies. Build the interface once, then each family.

| Family | The check | Verticals served | Kind |
|---|---|---|---|
| **V1 Document-grounding** | cite-or-abstain: does the cited source span support the claim | legal, clinical, patent, research, insurance, audit, compliance, equity-research (~10) | non-deterministic → **[FINDING]** |
| **V2 Reconciliation** | does value A tie to source record B (with tolerance) | audit, fund-admin, credit, post-trade, insurance | mostly deterministic → **[ENG]** (+ a small validity EXP) |
| **V3 Rule/schema-conformance** | does X satisfy a checklist / spec / rule | manufacturing, compliance, insurance-COI, clinical-coding, fund-admin fees | mixed → **[FINDING]** for the fuzzy ones |
| **V4 Numeric-recompute** | recompute and confirm | audit, credit, fund-admin, trading, post-trade | deterministic → **[ENG]** |
| **V5 Cross-match / catalog** | does it match a known entity | compliance sanctions/PEP, astronomy, post-trade matching, cyber IOC | mixed → **[FINDING]** for fuzzy matching |

| ID | Milestone | Delivers | Blocked by |
|---|---|---|---|
| WS2-M0 | **`DomainVerifier` interface** + registration in the ADR-042 registry + a test/golden harness common to all families | the family SDK | — **(unblocked now)** |
| WS2-M1 | **V4 Numeric-recompute** + **V2 Reconciliation** (deterministic core; tolerance config) | 2 families | WS2-M0 |
| WS2-M2 | **V1 Document-grounding** — generalize the EXP-053 citation/MiniCheck path into a reusable verifier (claim ↔ source span) | the most-reused family | WS2-M0, (WS4 for spans) |
| WS2-M3 | **V1 reliability EXP** — pre-registered precision/recall of V1 on a labelled claim↔span set (the EXP-053 instrument generalizes) | V1's trust number | WS2-M2 **[FINDING]** |
| WS2-M4 | **V3 Rule-conformance** + **V5 Cross-match**, each with a validity EXP for the fuzzy path | the last 2 families | WS2-M0/M2 **[FINDING]** |

V1 (WS2-M2/M3) is the priority — it alone covers ~10 verticals and reuses the hardest work already
done (EXP-053's verifier-grounded contract held at volume).

---

## WS3 — Vertical-eval harness + `deployable-vertical`

Turns "does this vertical work" into a measured number and a certificate. Extends ADR-009
(scoreboard) + ADR-065 (pipeline cert) to the system level.

| ID | Milestone | Delivers | Blocked by |
|---|---|---|---|
| WS3-M1 | **`deployable-vertical` predicate** formalized: (a) verified-channel accuracy / FP with bootstrap CI + pass^k over a labelled benchmark, (b) zero-leakage canary probe green. Pre-reg schema. | the system-level gate | — (design), WS1-M4 + WS2 (to run) |
| WS3-M2 | **Eval harness**: labelled-benchmark ⨯ pipeline → the metrics above → CERTIFIED / NOT-CERTIFIED / INCONCLUSIVE, wired into ADR-065's cert path; three-way FP instrument reused from EXP-053e | the certifier | WS3-M1, WS2-M0 |
| WS3-M3 | **Labelling-assist agent** (a body): draft gold labels from source docs, **itself verified**, with a mandatory operator spot-audit (the EXP-053f gold-facts pattern — agent-labelled benchmarks get a human audit gate before they're frozen) | benchmarks in hours, not weeks | WS3-M2, WS2-M2 |
| WS3-M4 | **Boundary + eval integration**: the canary probe (WS1-M4) joins the cert so a sensitive-data vertical is CERTIFIED only with a green leakage probe on record | closes the `deployable-vertical` loop | WS1-M4, WS3-M2 |

---

## WS4 — Robust document-ingestion / KB layer

Extend `lab-rag` into a hardened ingest→parse→chunk→retrieve pipeline. Every whitepaper named
"extraction robustness across messy documents" as *the* engineering risk; this de-risks all
verticals at once, and V1 (document-grounding) depends on it for precise, provenanced source spans.

| ID | Milestone | Delivers | Blocked by |
|---|---|---|---|
| WS4-M1 | **Ingest + parse**: PDF / scan (OCR) / form / table parsing across varied real-world formats; a clean per-vertical KB-build interface | robust ingestion | — **(unblocked now)** |
| WS4-M2 | **Provenance-preserving chunking + retrieval**: every chunk carries source + location so a citation resolves to an exact span (what V1 verifies against) | citable spans | WS4-M1 |
| WS4-M3 | **Point-in-time correctness** (no lookahead / stale-source guards) + ingestion QA metrics | trustworthy KB | WS4-M2 |

---

## Sequencing (three phases; heavy parallelism)

- **Phase A (all unblocked now, parallel):** WS1-M1/M2 (boundary core), WS2-M0/M1 (family SDK +
  deterministic verifiers), WS4-M1/M2 (ingest + citable spans). No compute; pure engineering.
- **Phase B:** WS1-M3/M4 (entity detector + leakage probe), WS2-M2 + **WS2-M3 [FINDING]** (V1 +
  its reliability EXP, using WS4 spans), WS4-M3. First compute here (the V1 sweep).
- **Phase C:** WS3-M1..M4 (eval harness + `deployable-vertical` + labelling assist + boundary
  integration — needs WS2 + WS1-M4), WS1-M5 (Loom wiring), WS2-M4 (V3/V5 + their EXPs).

Dependency spine: `WS4 spans → WS2-V1 → WS3 eval`; `WS1-M4 probe → WS3 cert`. WS2 deterministic
families and WS1 core have no cross-deps and run first.

## Definition of done (this plan)

The factory is done when: the boundary runs in the platform (WS1-M5) with a green canary probe;
the five verifier families are registered, tested, and the fuzzy ones have a measured reliability
finding; the eval harness can take a labelled benchmark + a pipeline and emit a `deployable-vertical`
certificate; and the ingestion layer produces citable, provenanced spans. At that point standing up
vertical #N is: build/plug its KB, register its domain-rule + verifier family instance, compose its
bodies behind the boundary, label a benchmark (assisted), and certify — **assembly, no new
substrate.**

## Risks / open questions

- **V1 reliability is the pivotal unknown** — EXP-053 showed document-grounding holds at volume for
  the research domain; V1 generalizes it, but per-domain recall/precision must be re-measured
  (WS2-M3/M4 findings). If a domain's V1 recall is low, that vertical is scoped or FT-extractor'd
  (the EXP-053f path), not shipped.
- **Local NER pick** (WS1-M3) — one download + a recall measurement; deferred sub-decision.
- **Agent-labelled benchmarks** (WS3-M3) — carry a contamination/circularity risk; the operator
  spot-audit gate (EXP-053f gold-facts pattern) is mandatory, not optional.
- **Ingestion is open-ended** — scope WS4 to the formats the first target verticals actually use;
  do not boil the ocean.

## Cross-references

- ADR-066 — the architecture this factory serves.
- `plan-result-minimization-boundary-2026-07-12` — WS1's detailed spec.
- ADR-042 — the verification registry WS2 extends; EXP-053 — the V1 precedent.
- ADR-009 / ADR-065 — the eval + cert path WS3 extends to `deployable-vertical`.
- `privileged-core-vertical-systems-readiness-2026-07-12` — the gap map (G1=WS1, G2=WS2, G3=WS3, and WS4 as the ingestion enabler).
