---
doc_id: adr-065-loom-pipeline-container-mode
title: 'ADR-065: Loom dual-mode — headless containerized agentic pipelines alongside the interactive TUI'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-10'
last_updated: '2026-07-14'
tags: [lab, adr, loom, platform, pipeline, container, headless, nygard]
depends_on:
- kind: doc
  target: loom-pipeline-mode-design
- kind: doc
  target: adr-062-loom-event-sourced-backbone
- kind: doc
  target: adr-063-loom-callable-agent-contract
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-050-hierarchical-orchestration-cloud-tier
---

# ADR-065: Loom dual-mode — headless containerized agentic pipelines

Status: accepted. Ratified 2026-07-14 — Mode B built 2026-07-10/11; live pipeline certification remains a pending spend job.

## Context

Loom's built surface (Slices 0–3 + primitives) is **interactive**: a human/Claude-Code drive
and observe agents live via the TUI. A second, equally important deployment use case exists:
**headless containerized agentic pipeline automators** — a container that takes structured
input on stdin, runs a multi-tier multi-agent workflow (e.g. domain → subdomains → canonical
gathering → synthesis), and emits structured output + artifacts on stdout, deployable anytime
as a job. Without a decision, these two would drift into two systems.

## Decision

**Loom serves two IO surfaces over ONE substrate.** The interactive TUI (Mode A) and the
headless containerized pipeline (Mode B) share the same event-sourced backbone (ADR-062),
callable agents (ADR-063), orchestrator, skills/hooks/MCP, and governance. They differ only
in invocation and packaging. Specifically:

1. **A pipeline is a named, versioned agentic workflow** — a composition of callable agents +
   an orchestration recipe + typed (JSON-Schema) input/output contracts — registered in a
   pipeline registry (twin of the callable-agent registry). Design: `loom-pipeline-mode-design`.
2. **A pipeline job runs on the same event log.** The headless harness (`loom pipeline run`
   stdin→stdout, and a served mode) starts an ordinary Loom run emitting to the same
   Postgres+Valkey. Therefore **a headless container job is fully observable in the TUI
   dashboard and steerable via the control plane while it runs** — a batch job is a Loom run
   with a different front door. This unification is required, not optional: Mode B must not
   introduce a parallel, unobservable execution path.
3. **A pipeline container is ADR-039 at the workflow level.** The containerization invariant
   applies to pipeline containers; secrets/model-routes/DSN are injected at run (never baked).
4. **Trust and governance are inherited unchanged.** A cloud-orchestrated pipeline's output
   caps at `validity_passed` (ADR-050 §2a; verified-local via the delocalize or distillation
   paths); per-pipeline `CloudBudget` + a hard job cap; tool calls gate through ADR-013 authz;
   a container job cannot bypass the confirmation/authz gates.
5. **A "deployable pipeline" needs a pre-registered eval**, exactly as a deployable agent does
   (the method invariant). No demo-grade pipeline ships as trustworthy; a pipeline claiming
   deployability needs the eval → gates → real-job-drive evidence.
6. **Pipeline-calls-pipeline is DEFERRED** (peer/cyclic composition, ADR-014 §7) and stays
   gated with the general orchestrator (Slice 4 / EXP-072). Mode-B near-term is single-level
   pipelines (hand-scripted recipes, the EXP-072 scaffold pattern).

## Consequences

- One codebase, one event model, one governance spine serve both an interactive control room
  and a fleet of deployable automators — no fork.
- Every deployed pipeline is observable and steerable for free (the killer property of
  event-sourcing at the platform level).
- The lab gains a new deliverable class — **eval-certified pipeline containers** (a catalog:
  context-package-gen, survey, code-review, deep-research, …) — that package compositions of
  its deployable agents for repeated automated use. This is the integration layer's headless
  face; it does not change the mission (deployable local agents), it operationalizes them.
- New build surface (pipeline abstraction, job harness, artifact store, container packaging,
  pipeline eval) — sequenced in the roadmap, parallel to Mode-A, sharing the built substrate.
- The reproducibility win: pin per pipeline version + the content-addressed replay cache =
  a pipeline job is deterministically replayable and cacheable.

## Amendment 2026-07-14 — home + name (ADR-071)

Loom was absorbed into the lab repo: the substrate now lives at `lab.heddle.runs.*`
(`packages/lab-heddle`), the codename is retired (DB/channels/env/config renamed
`loom→heddle`), and the operator surfaces are Heddle's (spec-unified-lab-gui-2026-07-14).
This ADR's architecture is unchanged and remains accepted; see ADR-071 for the absorption
decision and rename map.
