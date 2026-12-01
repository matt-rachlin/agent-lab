---
doc_id: lab-charter
title: 'Lab charter — build Heddle and advance AI/ML research'
zone: lab
kind: guide
status: active
owner: m
created: '2026-06-14'
last_updated: '2026-07-16'
last_verified: '2026-07-16'
tags: [lab, guide, charter, heddle, platform, research]
---

# Lab charter

## 1. Mission

> The lab builds **Heddle, a platform for the whole life of an agent**: conceiving,
> developing, composing, certifying, deploying, and working with agents and multi-agent
> systems of every kind (local, cloud, and frontier; single models and teams). Each agent
> is an inspectable, certified, versioned artifact — an **Agent-System Bundle** — that can
> carry its own tools, its own knowledge base, and its own guarantees. The lab has two
> co-equal missions: **(1)** build Heddle, and **(2)** advance the six AI/ML research tracks
> whose findings graduate into platform capabilities. One method governs both and admits no
> exemption: pre-registration, the trust ladder, the objective scoreboard, and `ExpRun`
> persistence. Local execution stays the default where it clears the bar — for cost,
> privacy, and control — but it is a routing preference, not the definition of the product.

The two missions are peers:

1. **Build Heddle.** Create the environment in which agent systems move through one
   inspectable lifecycle, from declaration to live operation. Heddle is the platform, not
   the current web application and not merely an operator console.
2. **Advance AI/ML research.** Run the six research tracks established by ADR-053. Research
   discovers and validates; Heddle is where an earned capability becomes buildable,
   certifiable, deployable, and usable.

Neither mission is support work for the other. Platform work must be evidence-bearing, and
research findings do not become platform capabilities merely by existing. Graduation requires
an explicit integration and certification path.

Heddle is early. Several real primitives and subsystems exist, but the integrated platform
vision is largely still to be built. This charter states the destination and the proof rules;
it does not relabel today's components as a finished platform.

## 2. The method is the constitution

The lab broadens its objects of study without weakening its method. The same epistemic contract
governs both missions:

- **Pre-register the claim and the bar** before seeing the result (ADR-004). Declare the
  hypothesis, method, success and failure criteria, seeds, baselines, and kill conditions.
- **Persist the run as it happens** through `ExpRun`: per-cell traces, atomic checkpoints,
  final result, and the observability links needed to audit the work.
- **Promote evidence through the trust ladder** (ADR-008). Raw output, valid output,
  reliable output, verified output, and a finding are different states; no prose may collapse
  them.
- **Use the objective scoreboard** (ADR-009) for capability, reliability, safety/control,
  and cost. A pass on one axis cannot erase a failure or an incomplete required axis on
  another.
- **Protect against contamination and causal overclaiming.** Use paired contamination probes
  where training overlap is plausible. Under ADR-078, matched harness ablation is required at
  a prospective causal or deployable-claim boundary, not as a universal H1-H6 tier system.

The machinery is incomplete in places; the constitution is not. Research escape hatches,
unsigned transitions, and one-off drivers are debt, not evidence that the invariant is optional.

If work cannot be expressed through pre-registration, persisted evidence, an appropriate trust
path, and a declared success bar, it is tinkering — not lab work — and belongs in a scratch area,
not in the lab's EXP/finding namespace. Platform engineering may begin as exploration, but no
capability or deployment claim outruns the same evidence contract.

## 3. The platform

### The unit: the Agent-System Bundle

Heddle's canonical lifecycle unit is the **Agent-System Bundle**: a versioned,
content-addressed manifest binding one inspectable system identity to:

- the executable **body**;
- its tools and grants;
- its model and route policy;
- an optional **body-scoped knowledge base**;
- its evaluation certificate;
- its container digest; and
- its rollback and expiry policy.

A composed Bundle also identifies its constituent Bundles and composition. ADR-071's
`heddle-bundle/1` and ADR-065's versioned pipeline specifications are the seeds, not the
finished contract. The complete Agent-System Bundle is **PLANNED** today.

This is deliberately larger than a body, prompt, model alias, container, pipeline, scorecard,
or run. Those are members or evidence. The Bundle is the one object Heddle must conceive,
develop, compose, certify, deploy, and operate without losing identity between stages.

### Lifecycle and maturity

Status is strict: **SHIPPED** means a concrete, committed subsystem was verified in the
inventories; **PARTIAL** means useful implementation exists but the stage is not end-to-end;
**PLANNED** means the defining platform contract is absent. **KILLED** records a tested design
that failed its gate. Heddle as a whole is early and largely planned even where components are
shipped.

| Stage | Platform contract | Maturity on 2026-07-16 |
|---|---|---|
| **Conceive** | Declare an agent or system, its Bundle identity, intended routes, authorities, and evaluation bar. | **PARTIAL.** Pre-registration and EXP/finding formats exist, but use legacy schemas and do not declare a complete agent system. |
| **Develop** | Build the body, tools, grants, container, route policy, and optional owned knowledge base as one artifact. | **PARTIAL.** Bodies, the audited runtime, tools, and reusable container specs are real; the Bundle and body-scoped KB are planned. |
| **Compose** | Assemble Bundles into typed, evidence-preserving systems. | **PARTIAL.** Code-native composition blocks and concrete team-shape bodies run. The general orchestrator tested by EXP-072 was **KILLED**; signed graphs, arbitrary topology, and visual authoring are planned. |
| **Certify** | Evaluate the exact Bundle across capability, reliability, safety/control, contamination, and applicable domain bars. | **PARTIAL.** The Trust Spine is real and EXP-076 minted the first verified scoreboard row, but suite and promotion-driver coverage remain uneven. |
| **Deploy** | Promote the certified digest through an authorized route with rollback and expiry. | **PARTIAL.** The multi-engine inference plane and container dispatch exist; no controller proves certified digest equals deployed digest. |
| **Work-with** | Use, observe, approve, steer, replay, and retire the deployed Bundle. | **PARTIAL.** The event substrate, approval path, operational tools, and a web prototype exist; Bundle-wide operation and the platform's actual interface remain open. |

### Platform layers

The layers name durable responsibilities, not research tracks. “Tracks” is reserved for the
six research programs in §4.

#### Bodies — executable agent implementations

The portfolio, authoritative verification registry, bounded `run_agent` loop, sandboxed MCP
tools, container-default dispatch, and several reusable container specifications are concrete.
The registry — not this charter — is the authority for the changing active and archived body
count. The runtime core is **SHIPPED**; authoring, packaging, verification parity, and Heddle
conformance are **PARTIAL**. A body remains an implementation member of a Bundle, not the
complete deployable artifact.

ADR-039 is load-bearing: a model with tool access runs in a declared container unless an
explicit audited trusted exception applies. Authorization, kill/spend controls, and durable
human approvals exist, while persistent authorization ratchets and uniformly signed promotion
remain incomplete.

#### Context Fabric — knowledge, memory, and context

The shared substrate is real: `lab-rag` can ingest provenance-bearing sources, build sealed
LanceDB knowledge bases, perform hybrid retrieval, and expose `kb_query`; pgvector episodic
memory, prompt surfaces, context packing, council synthesis, and context-package pipelines add
other context paths. These are **SHIPPED or PARTIAL shared services**, not agent-owned knowledge.

The defining feature — an optional knowledge base owned by, versioned with, evaluated with,
and shipped as part of one Bundle — is **PLANNED**. Today bodies select shared KBs or logically
scoped memory. They do not contain their own sealed vector database. Historical hybrid-retrieval
measurements from before the LanceDB ten-row repair in commit `0ff9790` are re-verification
candidates; the repair must not be misattributed to F-043.

#### Compositions — multi-agent systems

Typed pipelines, agent-as-tool, blackboards, handoffs, guardrails, explore-then-verify, and
escalation blocks are **SHIPPED**, as are concrete bodies implementing several team shapes.
Certification and generality are **PARTIAL**: several shapes do not preserve the source spans,
tool receipts, actor identity, verdicts, and post-action state required by a common evidence
envelope.

The lab has not earned a general hierarchical orchestrator. EXP-072 measured the tested
two-tier design at 0.083 pass rate versus 0.417 for the single-agent baseline and returned
**KILL**. The router therefore defaults to single-agent execution; multi-agent routing requires
explicit experimental configuration. This is a decision backed by evidence, not a pending gate.

#### Media Toolchain — generation and perception

The committed `lab-diffusion` domain supplies real image, video, audio, mesh, diffusion-language,
and LoRA lanes plus model licensing, safety/provenance paths, artifact identity, and GPU-yield
discipline. Completeness varies by lane, output classification and provenance can degrade, and
full finding-grade diffusion evaluations remain outstanding; the layer is **PARTIAL**.

The `media_generator` body exists but is currently an **image-only partial agent**. In its
required container path, generate, critique, and refine work; other declared image operations
still lack host routes. Video, audio, mesh, diffusion-language, and LoRA APIs are not body tools.
`lab-vision` is substantial uncommitted worktree code and is not a shipped capability. A general
media-agent authoring and certification template is **PLANNED**.

#### Trust Spine — evidence and certification

Pre-registration, `ExpRun`, `lab-eval`, reliability and safety/control suites, contamination
twins, trust transitions, verify-or-abstain components, and the scoreboard form the Trust Spine.
Its components range from **SHIPPED to PARTIAL**. EXP-076 produced the first verified scoreboard
row: qwen3-8b passed capability, failed reliability, and had incomplete safety evidence. The
honest verdict is **capable-but-not-deployable**; the mechanism worked by refusing promotion.

Coverage is not uniform. The fault suite is a stub, some contamination and verification gates
are soft or opt-in, signing is not universally mandatory, and not every suite has a complete
promotion driver. Certified/production mode must close research escape hatches and record
break-glass use.

#### Execution Fabric — serving and routing

ADR-018's four-engine inference plane — LiteLLM in front of Ollama, llama-swap, SGLang, and
open-source cloud routes — is **SHIPPED**. Tier authority, spend caps, private-workload rules,
container dispatch, and operational projections make the broader layer **PARTIAL**. The
frontier tier is reserved but inert; SGLang remains unvalidated for quality-sensitive certified
traffic after ADR-015's audit; owned cloud serving remains Phase N. Model rosters belong in live
configuration, not this charter.

#### Privileged Core — a vertical deployment pattern

Privileged Core is not another platform or a research track. It is a two-tier pattern for
verifier-grounded professional editions built on Heddle: private local work and verification,
with only minimized, authorized results eligible to cross to a read-only higher-tier planner.

The result-minimization boundary, domain-verifier protocols, vertical certifier, and compliance
libraries are concrete **SHIPPED or PARTIAL** building blocks. The boundary is no longer the
missing component claimed by the prior charter. No vertical edition has yet completed the live,
labeled, end-to-end `deployable-vertical` predicate; a certified vertical is **PLANNED**.

### The current operator prototype

Heddle's event-sourced run backbone, live projections, control protocol, approval broker, and
headless pipeline-container mechanics are important platform seeds. Heddle has its own event
and command substrate; Council retains a separate `council:*` consultation bus and ledger.
Pipeline mechanics exist, while live pipeline certification and nested pipeline orchestration
remain incomplete.

The current web application at `:8180` is an experimental build for trying operator interfaces:
**a directional prototype that validated the event-sourced substrate and several operator
views; the platform's actual interface is an open design question.** It is expected to evolve
or be replaced. What is shipped is this prototype and its concrete substrate — not “the Heddle
interface,” not a complete operator plane, and not the platform vision.

Body-to-prototype integration covers only a subset of bodies and control commands. `labjobs`,
crew, MLflow projections, Sentinel, canary, steward, and specialist applications provide useful
operations, but their records and surfaces are not yet one Bundle-scoped lifecycle registry.

## 4. The six research tracks

ADR-053 defines six tracks. Agents is the flagship and most mature, but it is not the lab's
entire mission. Each track must pre-register its own success predicate and use the constitutional
method in §2. Its verified findings may graduate into Heddle capabilities through an explicit
build and certification path.

| Track | Per-track bar | Current posture |
|---|---|---|
| **Agents** | For a deployable claim: capable, reliable, safe/controlled, and proven on an EXP-019-class real workflow under §5. | Mature research track; platform integration remains early. |
| **Architectures & neural networks** | Reproduction within confidence bounds plus a mechanism-isolating ablation. | Open. |
| **ML algorithms** | Beat a declared baseline at N≥8 seeds with a non-overlapping bootstrap confidence interval. | Chartered, not yet opened. |
| **Training & optimization** | Positive eval→train→eval delta, contamination-checked. | Agent-derived precursor exists; first-class track is not yet mature. |
| **Interpretability & science of deep learning** | A mechanistic claim causally validated: intervention changes behavior as predicted. | Open; `lab-interp` has produced causal findings. |
| **Theory** | Empirical reproduction or a machine-checked formal artifact. | Chartered, not yet opened. |

The bar follows the claim. A research result may be valuable without being an agent, and a
platform component may be useful without yet grounding a research finding. Neither case permits
inflated language: findings carry their track's trust state; capabilities carry their Bundle and
deployment state.

## 5. What “deployable” means

“Deployable” is an earned claim about a specific, versioned configuration, not a synonym for
working code, a benchmark pass, a verified row, a container image, or a convincing demo.

For an agent or agent system, the ADR-009 scoreboard floors are necessary but not sufficient.
The claim additionally requires:

1. an **EXP-019-class real-application drive** at no worse than parity minus 10 percentage
   points against the relevant incumbent;
2. auditable trajectories through Harbor/ATIF;
3. cost, VRAM, and latency within pre-registered bounds; and
4. completed required safety/control evidence for the exact configuration.

A scoreboard pass without the real-drive finding is `scoreboard-tier-1-pass`, not `deployable`.
A finding that claims deployment without the link is demotable by audit.

The local/cloud/frontier tier model is **routing policy**, not the product definition. Route
policy records where each sub-call may run, which authority may spend, and which privacy class
may leave the box. It favors the lowest sufficient tier and local execution where local clears
the bar. A Bundle certificate must record the routes actually authorized and tested; changing a
load-bearing route requires a pre-registered amendment and re-evaluation.

For a Privileged Core edition, **`deployable-vertical`** extends `deployable`: the exact edition
must clear a pre-registered, labeled per-vertical reliability evaluation and its live boundary
must show zero raw-data leakage on a held-out probe, with fail-closed behavior, provenance,
authorization, and accountable-human escalation intact. Without those facts it is a demo. No
edition has earned this label yet.

## 6. What we have not built

The largest gaps are contracts over real parts, but they are still gaps. They define the next
platform work; the charter must not convert them into accomplishments by naming them.

1. **The Agent-System Bundle — PLANNED.** No canonical manifest yet binds body, tools/grants,
   route policy, optional KB, certificate, container digest, rollback, and expiry as the same
   immutable object across the lifecycle. This is the highest-leverage gap.
2. **The body-scoped KB — PLANNED.** Shared sealed LanceDB KBs and scoped memories exist. A
   Bundle-owned vector database with its own manifest, build recipe, provenance, retrieval eval,
   refresh policy, container boundary, and explicit shared dependencies does not.
3. **The certificate-to-deployment promotion controller — PLANNED.** Nothing yet proves that
   the deployed digest is the certified digest while enforcing safety completion, authorization,
   tier/privacy policy, rollback, and expiry.

Two downstream paths remain deliberately unearned:

- **General multi-agent orchestration.** EXP-072 killed the tested design. Re-open the path only
  when a named task family earns multi-agent complexity under pre-registration; do not build a
  general orchestrator in anticipation of evidence.
- **General media-agent development.** The image-oriented body and broad diffusion APIs are a
  starting point, not a modality-complete conceive→certify→operate template. The perception
  package must first be committed and gated, container host routes completed, and media-specific
  certificates defined.

The platform's final interface and the first certified vertical edition are also ahead of us.
The event substrate and operator prototype reduce implementation risk; they do not settle either
design.

## 7. What does not change

- **The method is invariant.** Both missions and every track use pre-registration, `ExpRun`,
  trust promotion, the scoreboard or track-specific bar, and contamination discipline. No track,
  platform layer, or vertical gets a rigor exemption.
- **Local-first is a routing preference with a privacy floor.** Prefer local for cost, privacy,
  control, resilience, and repeated work when it clears the bar. Private workloads and locally
  constrained safety/constraint work do not leave the approved local boundary merely because a
  cloud route is more capable.
- **Agent-scoped invariants stay agent-scoped.** ADR-039 governs models given tool access. A
  training run, architecture reproduction, interpretability probe, or formal result is not made
  an agent by this charter and does not acquire an agent `CONTAINER_SPEC` requirement.
- **The deployable bar does not move.** Routing breadth, Heddle integration, a verified finding,
  or a polished operator view cannot substitute for the real-drive and safety/control evidence
  in §5.
- **Authority remains separate from capability.** A trusted result does not grant an agent
  permission to act. Tool grants, irreversible actions, spend, data movement, approvals, and the
  accountable human remain independently governed.

## 8. Lineage and cross-references

This charter consolidates and supersedes the prior dated amendment stack: the 2026-06-16 tier
model, the 2026-06-19 open-source/cloud direction, the 2026-07-04 ADR-053 track expansion, the
2026-07-10 former Loom direction absorbed into Heddle, and the 2026-07-12 Privileged Core
direction. Their durable decisions are integrated above; their stale rosters, locations,
interfaces, statuses, and roadmap gates are not.

Driving decisions are ADR-004 (pre-registration), ADR-008 (trust), ADR-009 (scoreboard),
ADR-018 (current inference plane, superseding ADR-002), ADR-026 (tier and spend authority),
ADR-039 (agent containerization), ADR-053 (research tracks), ADR-065 (Heddle pipeline-container
mode), ADR-066 (Privileged Core), ADR-071 (Heddle), ADR-077 (`labjobs` v2), and ADR-078
(evidence-triggered ablation, superseding ADR-049's universal harness tiers).

Read the individual ADR files and their frontmatter for current status. The generated ADR index
is a stale ADR-060-era snapshot and is not authority for decisions after it.
