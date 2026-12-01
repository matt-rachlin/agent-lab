---
doc_id: privileged-core-vertical-systems-readiness-2026-07-12
title: 'Readiness audit: building Privileged Core vertical agent systems'
zone: lab
kind: guide
status: active
owner: m
created: '2026-07-12'
last_updated: '2026-07-12'
last_verified: '2026-07-12'
tags: [lab, readiness, audit, privileged-core, vertical, deployment, planning]
depends_on:
- kind: doc
  target: adr-066-privileged-core-deployment-architecture
- kind: doc
  target: adr-065-loom-pipeline-container-mode
- kind: doc
  target: adr-042-verifier-grounded-emission
- kind: doc
  target: adr-050-hierarchical-orchestration-cloud-tier
- kind: doc
  target: lab-charter
---

# Readiness audit — Privileged Core vertical agent systems

**Question.** Are we ready to start building the vertical agent systems named in ADR-066 (the
Privileged Core deployment architecture)? What must be true to start?

**Verdict.** We are **~80% ready at the component and framework level.** The delivery vehicle,
the verification discipline, the containerization, the orchestration substrate, and the
measured-reliability spine all exist. There is **one genuinely missing component** (the
result-minimization boundary) and three build-out workstreams (domain verifiers, per-vertical
labelled evals, the onboarding kit). None is research risk; all are engineering. A first
vertical can start **now** if it is chosen to not need the boundary yet (a public-data /
ground-truthed domain); a sensitive-data vertical is gated on the boundary landing.

## What the architecture needs, and what we have

Mapping ADR-066's elements to existing machinery (audit 2026-07-12):

| Element the pattern needs | What we have | State |
|---|---|---|
| **Verifier-grounded emission** (cite-or-abstain) | ADR-042 + verification registry + `lab.bodies.research_assistant` (EXP-053 line, contract held at volume) | **HAVE** |
| **Sandboxed local agent fleet** | ADR-039 invariant + `container_spec`/`container_runner` (egress-deny) + 40-body `lab.bodies.*` | **HAVE** |
| **Orchestration tier over a fleet** | ADR-050 + Loom Slices 0–3 built (event backbone, watchable worker, steering, control seam); Slice 4 orchestrator gated on EXP-072 | **HAVE (orchestrator gated)** |
| **Deployable vertical packaging** | ADR-065 Loom Mode B: `PipelineSpec` + registry, typed JSON-Schema IO, stdin→stdout harness, artifact store, budget/trust cap, **cert predicate (pass^k fail-closed)**, 2 reference pipelines | **HAVE** |
| **Measured reliability** | ADR-004 pre-reg + ADR-008 trust ladder + ADR-009 scoreboard + `ExpRun` + contamination | **HAVE** |
| **Reproducible audit trail** | Loom append-only event log (ADR-062) + `ExpRun` trace + audit chains (ADR-013) | **HAVE** |
| **Result-minimization confidentiality boundary** | — nothing; `grep packages/` for redaction / de-identification / result-minimization / data-boundary = **0 hits** | **GAP (G1)** |
| **Domain-verifier libraries** (per-vertical referees) | registry framework exists; instances are math/code/citation-shaped only | **GAP (G2)** |
| **Per-vertical labelled reliability eval** | cert predicate exists (ADR-065); no domain-labelled suites yet | **GAP (G3)** |
| **Domain-onboarding kit / process** | `loom pipeline new` scaffold is the start; no topic→referee→pipeline→boundary→eval process | **GAP (G4)** |

## The gaps, and what each needs

- **G1 — The result-minimization boundary (the one true missing component).** A typed,
  minimized, logged interface between tiers: structured returns, redaction/tokenization (token→value
  map local-only), human-in-the-loop for verbatim, and a per-crossing provenance log with a
  held-out leakage probe. **Spec written:** `plan-result-minimization-boundary-2026-07-12`
  (crossing contract, vault/token lifecycle, provenance log, canary probe, the
  `lab.platform.result_boundary` component + phased build M1–M6). *Needs:* the build (M1–M2
  unblocked now) + ADR-067 ratification. This is the gate for any sensitive-data
  (PII/PHI/privileged) vertical running cloud-tier orchestration.
- **G2 — Domain-verifier libraries.** Each vertical's ground-truth referee built as a registered
  verifier (ADR-042 registry): clause-check, reconciliation, spec-conformance, chart-support,
  plate-solve, etc. *Needs:* one referee per pilot vertical; the registry pattern is already
  there.
- **G3 — Per-vertical labelled evals.** A small labelled benchmark per vertical (contracts with
  known answers, policies-vs-quotes, charts-with-codes) to produce the verified-channel error
  rate. *Needs:* a labelling process + the `deployable-vertical` predicate wired to ADR-065's
  cert harness.
- **G4 — Onboarding kit.** The repeatable engineering process from a chosen vertical to a
  certified pipeline. *Needs:* a runbook + a template pipeline; the `/whitepaper` skill is the
  market-facing analog and a good structural model.

## What we need to do to be ready to start

Ordered; the first vertical does **not** wait on the boundary.

1. **Pick the first vertical to sidestep the boundary.** Choose a domain where the data is public
   or ground-truthed and confidentiality is *not* the barrier — **software engineering (Compiled),
   scientific research (Replicated), or observatory astronomy (Resolved)** are ideal: the referee
   is native (compiler/tests, re-execution, the plate solve) and there is little to redact. This
   lets us prove the full two-tier verifier-grounded pipeline end-to-end **now**, on Loom Mode B,
   while the boundary is built in parallel — de-risking the pattern before the hard confidentiality
   engineering.
2. **Build one domain verifier (G2)** for that vertical and register it (ADR-042).
3. **Assemble the first vertical edition as a Loom pipeline (ADR-065):** compose the relevant
   `lab.bodies.*` behind the pipeline boundary; wire its typed IO.
4. **Author the boundary ADR + spec (G1)** in parallel, and build `result_boundary` as a
   `lab.platform` component with the three levers + provenance log + leakage probe.
5. **Stand up the first per-vertical labelled eval (G3)** and pre-register the
   `deployable-vertical` claim; run it → cert predicate.
6. **Write the onboarding runbook (G4)** from the experience of vertical #1.
7. **Then take the first sensitive-data vertical** (legal / clinical / fund-admin) once the
   boundary is live — that is the demonstration a regulated buyer needs.

## Sequencing note

This is a downstream **program**, sequenced behind the Agents-track mission and the open research
tracks (Interpretability, Architectures), reusing Loom rather than forking it — consistent with
the charter's scarcity discipline. It lives at `~/code/experimental/` alongside Loom until a
first certified vertical proves intent, then lifts per the exploration→project discipline.

## Cross-references

- ADR-066 — the architecture this audits readiness for.
- ADR-065 / roadmap-2026-07 § Loom Mode B — the delivery vehicle and its built state.
- `lab-charter` § Direction amendment 2026-07-12 — the mission framing.
- The white-paper library + `/whitepaper` skill — the sixteen articulated verticals to draw the first pilot from.
