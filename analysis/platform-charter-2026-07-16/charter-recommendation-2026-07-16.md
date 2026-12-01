---
doc_id: charter-recommendation-2026-07-16
title: 'Recommendation: rewrite the lab charter around the full platform vision'
zone: lab
kind: design
status: active
owner: m
created: '2026-07-16'
last_updated: '2026-07-16'
tags: [lab, charter, platform, vision, recommendation]
depends_on:
- kind: doc
  target: lab-charter
- kind: doc
  target: adr-071-heddle-absorbs-loom
- kind: doc
  target: adr-053-scope-expansion-ai-ml-research-lab
---

# Recommendation — a platform-first charter

Grounded in three repo-wide inventories (`inventory-{a,b,c}-*.md` in this directory), every
claim below traces to one of them. This is a recommendation for the rewrite, not the rewrite
itself; §7 gives the section skeleton and a drafted mission so the actual edit is mechanical.

## 1. TL;DR

1. **The current charter is right but buried.** It still *leads* with "build deployable LOCAL
   agents," then walks that back across **six accreted amendments** (tier model, open-source,
   AI/ML tracks, Loom, verticals). The platform was always the real object; local agents were
   its first tile. Consolidate into one contract; stop appending.
2. **Reframe to two co-equal missions** (your steer): **(a)** build a *platform for the whole
   life of an agent* — conceive → develop → compose → certify → deploy → work-with — for agents
   of every kind (local/cloud/frontier, single and multi); **(b)** advance the AI/ML **research
   tracks** (ADR-053) whose findings become platform capabilities. Research discovers; the
   platform is where capability lands and becomes usable. Neither is subordinate.
3. **The organizing idea is a single artifact the lab does not yet have: the Agent-System
   Bundle.** All three inventories independently converged on this as *the* keystone gap — no
   object today binds body + tools/grants + model/route policy + **its own knowledge base** +
   eval certificate + container digest into one versioned, content-addressed thing that gets
   certified and then operated. ADR-071's `heddle-bundle/1` is the seed to evolve.
4. **Your vision's most distinctive feature — a per-agent built-in vector DB — is genuinely
   unbuilt**, and that is the right thing for the charter to *name as a defining goal*, not
   gloss. The parts exist (sealed LanceDB, manifests, MinIO content-addressing, container
   specs); what's missing is the *ownership contract* that ships a KB inside the agent.
5. **Honesty ledger for the rewrite:** media-generator agents are *partially* real (a
   `media_generator` body exists, image-only); the general multi-agent orchestrator was
   **killed** by EXP-072 (default-single is the correct posture, not a pending gate); and
   ~30 discrete drift items (Loom→Heddle, ADR-002→018, stale rosters/counts) must be fixed so
   the new charter doesn't inherit stale claims.

## 2. Why the current charter fails

It is an amendment stack, and the layers now contradict each other in emphasis (inv-c drift #1;
inv-a drift #9). The mission sentence and unit-of-success are local-only (inv-a #1, inv-b #1,
inv-c). "Everything exists to produce deployable agents" is already false — interpretability
minted non-agent causal findings F-042/F-044, and the diffusion track defines *media pipelines*
as its success unit (inv-c drift #3). And it is materially stale: Loom's name/home/status
(inv-a #2-6, inv-b #2, inv-c), ADR-002 as routing substrate when ADR-018 supersedes it (inv-c),
the result-minimization boundary described as "the one component we don't have" when
`result_boundary.py` shipped 2026-07-12 (inv-a #7, inv-b #6), the EXP-072 gate framed as pending
when it returned KILL (inv-a #5, inv-c). A rewrite that only edits the mission sentence would
leave a dozen live falsehoods in the body.

## 3. The organizing idea — one platform, one artifact, one lifecycle

### 3.1 Two co-equal missions (your decision)

- **Mission A — the platform.** Build the single environment through which agents of every kind
  are conceived, developed, composed, certified, deployed, and worked-with.
- **Mission B — the research tracks.** Advance the six ADR-053 tracks (Agents, Architectures,
  ML algorithms, Training/optimization, Interpretability, Theory). Each track's findings
  *graduate into* platform capabilities; the platform is where research becomes usable.
- **The method is the constitution of both** and is untouched: pre-registration (ADR-004), the
  trust ladder (ADR-008), the objective scoreboard (ADR-009), ExpRun persistence, contamination
  discipline. This is what keeps "platform" from becoming marketing.

### 3.2 The lifecycle (the charter's backbone, replacing the amendment stack)

Organize the platform section by the six verbs, each with SHIPPED/PARTIAL/PLANNED honesty:

| # | Stage | What it means | Maturity today (grounded) |
|---|---|---|---|
| 1 | **Conceive** | declare an agent/system + its eval bar | PARTIAL — pre-reg + EXP/finding formats exist; templates use legacy `kind`, no agent-system schema (inv-c) |
| 2 | **Develop** | build the agent: body, tools, container, **its KB** | PARTIAL — bodies + runtime + container specs SHIPPED; body-scoped KB PLANNED (all three) |
| 3 | **Compose** | assemble multi-agent architectures | PARTIAL — composition blocks + 6 team-shape bodies SHIPPED; general orchestrator KILLED (EXP-072); signed graph/visual authoring PLANNED (inv-a) |
| 4 | **Certify** | eval suites, scoreboard, trust ladder | PARTIAL — first verified row minted (EXP-076); coverage uneven, fault suite a stub, promotion drivers incomplete (inv-c) |
| 5 | **Deploy** | serve + route across tiers; pipeline containers | PARTIAL — 4-engine plane SHIPPED; frontier tier inert, self-host Phase-N, no certified-digest→deployed-digest controller (inv-c) |
| 6 | **Work-with / Operate** | observe, steer, use agents live | SHIPPED-ish — Heddle 21-rail control room + labjobs/crew/monitoring; body→Heddle parity partial (inv-a, inv-c) |

### 3.3 The unit of the platform — the Agent-System Bundle

Make this the charter's central noun. A **Bundle** is a versioned, content-addressed manifest
binding: the **body** (executable `lab.bodies.*` unit) + **tool grants** + **model/tier route
policy** + **an optional body-scoped KB** (the built-in vector DB) + **eval certificate** +
**container digest** + **rollback/expiry policy**. Grounded in ADR-071's `heddle-bundle/1` and
ADR-065's versioned pipelines; closes the artifact gap flagged by ADR-009/012/013/039/065
(inv-c naming). Every lifecycle verb then acts on the *same object*: you conceive a Bundle,
develop it, compose Bundles into systems, certify a Bundle, deploy a Bundle, operate a Bundle.
This is the single idea that turns "a pile of tracks and packages" into "a platform."

## 4. Platform layers (the inventory, mapped)

Names are proposals (§6). Status is the honest maturity.

- **Bodies** (Develop) — 41 active bodies across engineering/research/verification/formal/safety/
  media/multi-agent families; a body = typed harness around the audited `run_agent` loop.
  SHIPPED. Authoring loop (lab-body-author + scaffold) works but is split across agent/code/
  registry/config (inv-a).
- **Context Fabric** (Develop/Compose) — lab-rag sealed-KB pipeline (ingest→chunk→embed→hybrid
  retrieve→rerank), `kb_query`, pgvector episodic memory, ADR-041 prompt surfaces, ADR-043
  context packing, council synthesis. SHIPPED as *shared services*. **The body-scoped KB — a KB
  owned by and shipped inside one agent — is PLANNED** and is the vision's signature feature
  (inv-b). Retrieval carries an evidence debt (LanceDB 10-row cap, fixed `0ff9790`; pre-fix RAG
  numbers are re-verification candidates — do not cite as current).
- **Compositions** (Compose) — code-native composition blocks + 6 team-shape bodies SHIPPED; the
  single-vs-multi **router defaults to single** because EXP-072 KILLED the hand-scripted
  orchestrator (multi 0.083 vs single 0.417). Signed graph manifest, arbitrary topology, visual
  DAG authoring PLANNED. The deeper gap: a **common evidence envelope** (source spans, tool
  receipts, actor identity, verdicts) that would let compositions be *certified*, not just run
  (inv-a).
- **Media Toolchain** (Develop/Compose/Deploy) — lab-diffusion domain SHIPPED (image/video/
  audio/mesh/dLLM/LoRA lanes, model registry + licensing + safety/provenance + GPU-yield); the
  `media_generator` **body exists but is image-only**, and in-container only generate/critique/
  refine work. lab-vision (SAM2/GDINO/D-FINE/Florence-2/depth) is **uncommitted worktree code**,
  not shipped. A general media-agent authoring/certification template is PLANNED (inv-b).
- **Trust Spine** (Certify) — pre-reg gate, ExpRun, lab-eval registry, capability/reliability/
  safety suites, BFCL + constraint batteries, PaCoST twins, the ADR-008 ladder, the ADR-009
  scoreboard. First verified row minted (EXP-076: qwen3-8b capability PASS, reliability FAIL,
  safety incomplete → *capable-but-not-deployable*, the mechanism working honestly). Coverage
  uneven; enforcement has research escape hatches (soft signing, exemptions) that a
  production/certified mode must close (inv-c).
- **Execution Fabric** (Deploy) — 4-engine plane (LiteLLM front door → Ollama/llama-swap/SGLang/
  open-source cloud), tier authority + spend caps (ADR-026), private-workload floor. Frontier
  tier reserved-but-inert; SGLang unvalidated post-ADR-015; self-host is Phase-N (inv-c).
- **Heddle** (Work-with/Operate) — the event-sourced control room at :8180: 21 rails (fleet,
  chat, approvals, experiments, queues, dispatch, containers, GPU, services, knowledge, trust,
  agents, tools, pipelines, gallery, gen-queue, …), approval broker, headless pipeline-container
  mode, control protocol. SHIPPED; body→Heddle bridge covers 4 bodies (parity PARTIAL). Absorbed
  Loom (ADR-071). labjobs v2 + crew + MLflow + sentinel/canary/steward are the operate substrate.
- **Privileged Core** (a deployment *pattern* on the platform, not a layer) — two-tier
  verifier-grounded vertical systems; result-minimization boundary + domain-verify + vertical-cert
  + compliance now SHIPPED as libraries; **no certified vertical edition exists yet** (inv-a).

## 5. The three gaps the charter must name honestly

The vision is mostly a set of *contracts to write over parts that exist*, not new research. Name
these as the platform's near-term build, so the charter is a roadmap, not a boast:

1. **The Agent-System Bundle** (§3.3) — the unifying artifact. Without it there is no single
   "thing" that is developed, certified, and deployed; with it, every lifecycle verb has one
   object. *Highest leverage.*
2. **The body-scoped KB / "Knowledge Capsule"** — your built-in-vector-DB feature. A body-spec
   field declaring its own sealed index + retrieval scoped to that artifact instead of the shared
   root. Buildable from lab-rag + manifests + container specs (inv-b gives the 4-step path).
3. **The certificate→deployment promotion controller** — proof that the deployed digest *is* the
   certified digest, with safety-completion + authorization + tier checks and rollback/expiry.
   The open lab-hardening "deployable-claim gate" is this gap (inv-c). Plus, downstream: an earned
   multi-agent path (re-open only when a task family earns complexity under pre-reg) and a general
   media-agent template.

## 6. Naming

Your steer: **name the platform fresh; keep Heddle scoped to the control room.** I recommend
honoring it, and I'm flagging one genuine counter-signal so the call is fully informed.

**The counter-signal (2 of 3 inventory agents disagreed with the fresh-name choice).** inv-a and
inv-b both concluded, grounded in ADR-071, that *Heddle already **is** the platform name* ("Heddle
is the unified agent platform/operator surface"). inv-c supports your instinct — keep Heddle as the
control/operate plane and name the other layers separately. So it's a real 2-1 split against a
shipped ADR. Two coherent resolutions:

- **(Your steer) Fresh platform name; Heddle = the Work-with/Operate plane within it.** Requires a
  short ADR-071 amendment re-scoping "Heddle" from "the platform" down to "the control room." Clean
  conceptually; the platform name then sits *above* Heddle, Trust Spine, Execution Fabric, etc.
- **(2-of-3 agents) Heddle = the platform; name the sub-layers fresh.** Reuses shipped brand
  equity, no ADR amendment; costs you the fresh top-level name you wanted.

**Platform-name candidates (weaving family, coherent with Heddle + "Fabric" layers), if you take
your steer:**
- **Warp** — *recommended.* The foundational threads a loom is strung with *before any weaving
  begins*; the load-bearing base the whole fabric hangs from. Reads exactly as "the substrate
  everything else is built on." Short, ownable, semantically precise for a platform.
- **Weave** — the integrated whole; "everything woven together." Emphasizes integration over
  foundation; slightly softer as a product noun.
- **Atelier** — breaks the weaving metaphor deliberately: a workshop where things are *made from
  conception to finished piece*. Fits "develop agents" + the media/creative angle; the outlier
  option if you want the top-level name to feel like a studio, not infrastructure.

**Layer names (independent of the above, drawn from the inventories):** Bodies (keep), **Context
Fabric** (knowledge/memory), **Compositions**/"Teams" (multi-agent), **Media Toolchain**, **Trust
Spine** (certify), **Execution Fabric** (serve/route), **Heddle** (operate), **Privileged Core**
(vertical pattern), **Agent-System Bundle** (the artifact). "Tracks" stays reserved for the
research programs so research and product vocabularies don't blur.

## 7. Proposed new charter skeleton + drafted mission

Replace the amendment stack with:

1. **Mission** (two co-equal missions; drafted below).
2. **The method is the constitution** (pre-reg/trust/scoreboard/ExpRun — invariant across both
   missions; the anti-tinkering line stays).
3. **The platform** — the Agent-System Bundle as the unit; the six-stage lifecycle table with
   honest maturity; the layers (§4).
4. **The research tracks** — the six ADR-053 tracks + per-track bars (carried over, lightly
   edited; this content is still good).
5. **What "deployable" means** — keep the EXP-019-class real-drive bar and the tier model as
   *routing policy*, not product definition. Add `deployable-vertical` for editions.
6. **What we have not built** (§5 gaps, stated plainly — the charter as roadmap).
7. **What does not change** — method invariant; local-first as a *routing preference* and the
   privacy floor; agent-scoped invariants (ADR-039) stay agent-scoped.
8. **Cross-references** — current ADRs (018 not 002; 053; 065; 066; 071; 077; 078).

**Drafted mission statement:**

> The lab builds — and is the research environment behind — a **platform for the whole life of an
> agent**: conceiving, developing, composing, certifying, deploying, and working with agents and
> multi-agent systems of every kind (local, cloud, and frontier; single models and teams). Each
> agent is an inspectable, certified, versioned artifact — an **Agent-System Bundle** — that can
> carry its own tools, its own knowledge base, and its own guarantees. The lab has two co-equal
> missions: **(1)** build that platform, and **(2)** advance the AI/ML research tracks whose
> findings become its capabilities. One method governs both and admits no exemption:
> pre-registration, the trust ladder, the objective scoreboard, and ExpRun persistence. Local
> execution stays the default where it clears the bar — for cost, privacy, and control — but it
> is a routing preference, not the definition of the product.

## 8. Drift the rewrite must fix (consolidated from all three inventories)

Loom→Heddle everywhere incl. home/status/TUI/event-bus/pipeline-delivery names (inv-a #2-6,
#13; inv-b #2-5; inv-c); ADR-002→ADR-018 routing (inv-c); result-boundary now SHIPPED, not
missing (inv-a #7, inv-b #6); EXP-072 = KILL not pending (inv-a #5, inv-c); stale cloud roster
(Qwen3.6-27B removed) (inv-c); body count is 41 active + 18 archived, generate it don't hardcode
(inv-a #10); ADR-049 superseded by ADR-078 — don't reproduce H1-H6 tiers (inv-b #9); ADR index
is a stale ADR-060 snapshot, read frontmatter not the index (inv-a #12, inv-b #11); F-043 ≠ the
LanceDB 10-row bug (inv-b #12); apps README says 13 TUIs but lists 14, over ADR-059 cap (inv-c).
Fix these in the source docs *before* they propagate into the new charter.
