---
doc_id: plan-layers-to-shipped-2026-07-16
title: 'Campaign plan: bring every platform layer to SHIPPED (pre-Bundle hardening)'
zone: lab
kind: plan
status: active
owner: m
created: '2026-07-16'
last_updated: '2026-07-16'
tags: [lab, plan, campaign, platform, heddle, shipped, layers, pre-bundle]
depends_on:
- kind: doc
  target: lab-charter
- kind: doc
  target: charter-recommendation-2026-07-16
- kind: doc
  target: adr-071-heddle-absorbs-loom
---

# Campaign: every platform layer to SHIPPED

**One-line goal.** Take every partial platform layer to a defensible **SHIPPED** state so the
next campaign — the **Agent-System Bundle** — is built on solid ground, not on caveats.

**Why this shape.** We do not yet know the exact fix-list for each layer, and guessing it now
would be waste. So this plan is deliberately **generalized**: it defines the *bar* (what SHIPPED
means), the *machinery* (a repeatable explore→plan→build→certify loop), and the *exploration
briefs* — and it **defers the detailed fix-planning to a per-layer PLAN phase that runs only after
a scoped EXPLORE phase has reduced the unknowns.** The only detailed thing produced now is how to
look; what to build is produced per layer, just-in-time.

```
   ┌─────────┐   scoped, read-only    ┌──────────┐  detailed, gated   ┌────────┐   codex+verify   ┌─────────┐
   │ EXPLORE │ ─────────────────────▶ │   PLAN   │ ─────────────────▶ │ BUILD  │ ───────────────▶ │ CERTIFY │
   │ a layer │  → gap-to-shipped rpt  │ a layer  │  → ordered tasks   │ a layer│  worktrees+merge │ a layer │
   └─────────┘                        └──────────┘                    └────────┘                  └─────────┘
        every layer runs the SAME loop; the loop is the plan, the fixes are discovered inside it
```

## 1. Mission & done-definition

**Done = the maturity map in the platform white paper flips from mostly-amber to green.** Concretely:
every layer in scope (§3) has (a) a written SHIPPED-definition met, (b) its invariants *enforced*
rather than soft/opt-in, (c) real tests on the real code path, (d) no outstanding "PARTIAL because
X" caveat, and (e) — where the lab's own trust discipline applies — a certification artifact. When
the last layer certifies, the Bundle campaign opens.

**Completeness gate = a disposition table (§8):** every layer, and every gap found during its
EXPLORE phase, ends as exactly one of **shipped** · **deferred (named successor + reason)** ·
**killed (explicit)** · **out-of-scope (recorded)**. A deferral with a reason is valid; a silent
omission is not. This mirrors the audit-remediation campaign's discipline.

## 2. The universal SHIPPED bar

A layer is SHIPPED when a skeptical reviewer cannot truthfully attach any of these caveats to it:

1. **Contract complete.** The layer's public interface does what it claims — no "exists but the
   real route isn't wired," no stub standing in for the thing.
2. **Invariant enforced, not requested.** Where the layer has a rule (containerize, persist,
   pre-register, sign, gate), the rule is mechanically enforced with no soft/opt-in bypass that a
   caller can silently take. Research escape hatches, if kept, are explicit and logged.
3. **Real-path tested.** Tests exercise the actual code path (real model/container/DB where the
   claim is about those), not a mock that could pass while the real path is broken. The lab's own
   "no smoke-test substitution" delivery standard applies.
4. **No known correctness gap.** Any bug the inventories or audits flagged for this layer is fixed
   and regression-tested (e.g. the LanceDB ten-row class), and historical evidence that the bug
   tainted is re-verified or explicitly quarantined.
5. **Coverage adequate for its job.** Not "every conceivable case," but every case the layer's
   contract promises. Gaps are enumerated and either closed or deferred-with-reason.
6. **Certified where the ladder applies.** If the layer produces claims that feed the scoreboard or
   a deployable assertion, at least one real verification driver mints the relevant trust state; the
   generic runner's structural inability to certify is not counted as certification.
7. **Documented at the contract level.** The layer's README/ADR states what SHIPPED means for it and
   what is deliberately out of scope, so the next reviewer inherits the boundary, not a mystery.

Each layer specializes this bar in its EXPLORE brief (§6); the specialization is the layer's exit
criteria.

## 3. Scope — layers in, layers out, and three boundary decisions

### In scope (partial → shipped)
From the white-paper maturity map, these are the layers to lift:

| Layer | Current | Pending credit already in flight |
|---|---|---|
| **Execution Fabric** — serve + route across tiers | PARTIAL | — |
| **Trust Spine** — test + certify | PARTIAL | batch `c3-batch-G` (external eval loaders) unmerged |
| **Context Fabric** — knowledge, memory, retrieval (shared services only) | PARTIAL | batch `c3-batch-D` (EXP-051 scaffolding) unmerged |
| **Compositions** — multi-agent teams & pipelines | PARTIAL | — |
| **Media Toolchain** — generation + perception | PARTIAL | — |
| **Heddle · operate** — the substrate, not the final UI (see decision H) | PROTOTYPE | — |

Already SHIPPED but **re-verified** as part of this campaign (they underpin everything):

| Layer | Note |
|---|---|
| **Runtime Spine** | authz ratchet persistence lands via `c3-batch-F` (unmerged) — verify parity + enforcement before declaring it still SHIPPED |
| **Bodies** | verifier-stage wiring completed this session; verify the 6 reasoned exclusions are honestly recorded, not silent gaps |

### Out of scope (recorded, not silently dropped)
- **Privileged Core** — it is a *deployment pattern built on the platform*, not a foundational
  layer, and it is PLANNED as a downstream product. It does not gate the Bundle. **Out of scope**
  for this campaign; it gets its own campaign later.
- **The Agent-System Bundle itself and the per-agent knowledge base** — these are the *following*
  campaign. This campaign's job is to make their foundation solid, not to build them.

### Three boundary decisions (reasoned defaults — flagged for owner confirmation)

- **Decision H — what "Heddle to SHIPPED" means.** The owner has stated the current `:8180` app is a
  directional prototype and the platform's *final interface is an open design question*. Therefore
  "Heddle SHIPPED" in this campaign means the **substrate + full parity**, NOT a finished UI:
  the event backbone, control protocol, approval broker, and headless pipeline mode are complete
  and enforced; **every** active body is bridged (not just 4) and honors the full control command
  set; pipeline certification runs on the real path. **The final interface is a SEPARATE design
  track, explicitly excluded here.** `Default: ship the substrate + parity; interface stays open.`
- **Decision O — the general orchestrator stays killed.** EXP-072 killed the general hierarchical
  orchestrator (multi 0.083 vs single 0.417). "Compositions SHIPPED" does **not** mean rebuilding
  it. It means the composition *primitives* + a common *evidence envelope* (so composed systems can
  be certified) reach shipped, and the router's default-single posture is the correct production
  state. Re-opening multi-agent orchestration is a pre-registered EXP, not part of this campaign.
  `Default: primitives + evidence envelope ship; orchestrator stays killed.`
- **Decision K — Context Fabric excludes the per-agent KB.** The per-agent built-in vector database
  is the Bundle campaign's signature feature. "Context Fabric SHIPPED" here means the **shared**
  retrieval/memory/context path is solid (evidence debt cleared, query-rewrite production-wired,
  a context-pack schema exists) — the per-agent KB is deferred to the Bundle campaign by design.
  `Default: shared services ship; per-agent KB deferred to the next campaign.`

> These three decisions materially set the campaign's size. They are recorded here with recommended
> defaults so work can proceed; the owner should confirm or flip them at the first checkpoint.

## 4. The method — one repeatable loop per layer

This is the heart of the plan and the reason it can be written now without knowing the fixes. Every
layer runs the identical four-phase loop. Only the EXPLORE brief differs per layer (§6); the rest is
machinery that applies unchanged.

### Phase A — EXPLORE (scoped, read-only, cheap)
Dispatch a read-only agent per layer with that layer's brief (§6). It produces **one artifact**: a
`gap-to-shipped report` at `analysis/layers-to-shipped-2026-07-16/gap-<layer>.md` with this fixed
schema, so the PLAN phase is mechanical:

- **Current contract** — what the layer's public interface is today (cite files).
- **The SHIPPED bar for this layer** — the specialized exit criteria (from §6).
- **Gap list** — every delta between current and shipped, each as:
  `{id, title, class, evidence, size, risk, blocks}` where
  `class ∈ {correctness, enforcement, coverage, certification, cleanup, contract-completion}`,
  `size ∈ {S,M,L}` with a code-loop-rounds estimate (not human-days),
  `risk` = what breaks if we get it wrong, `blocks` = other gaps/layers this must precede.
- **Pending-credit reconciliation** — does an unmerged branch (F/D/G) already close a gap? Mark it.
- **"Is it secretly bigger?"** — one paragraph naming any gap that looks S but is L (the honest
  tail), and anything that turns out to belong to a *different* layer or to the Bundle campaign.
- **Executor hint per gap** — `codex` (bounded module behind a frozen interface + own tests, ≤600
  LOC) vs `claude` (policy/security/semantics/merge) vs `human` (a decision only the owner makes).

EXPLORE is read-only and does not touch the tree. This is what "reduces the scope of what we plan
now": we write six briefs, not six fix-lists.

### Phase B — PLAN (per layer, gated on that layer's gap report)
From the gap report, write `analysis/layers-to-shipped-2026-07-16/plan-<layer>.md`: the gaps ordered
by `blocks`, grouped into **disjoint-file-set batches** (the collision-avoidance discipline this
session proved is load-bearing on the shared tree), each batch a single owner. Each batch task
carries its own verification. The PLAN names, per batch: frozen file scope, executor, the test that
proves it, and the certify-criterion it advances. **No batch is authored until its gap exists.**

### Phase C — BUILD (per batch)
Execute with the session's proven pattern: **codex works in an isolated git worktree, one owner per
disjoint file set, Claude verifies against the real path and merges serially on a clean index.**
Non-negotiables carried from this session's hard-won lessons:
- Verify true scope via `git merge-base main <branch>`, never `main..HEAD` (branches cut before
  other merges misread).
- Confirm a commit is on `main` via `git branch --contains` before reclaiming a worktree.
- Never delete `.git/index.lock`; wait or crew-message the holder. Never stash another session's
  staged work — snapshot to a recoverable ref first if you must move it.
- Security-sensitive batches (authz, trust transitions, boundary) are **Claude-reviewed at merge**,
  never blind-landed.

### Phase D — CERTIFY (per layer)
Prove the layer meets its specialized SHIPPED bar: run the real-path tests and paste output; confirm
each invariant is enforced (attempt the bypass and show it's refused); where the ladder applies, run
the real verification driver and record the trust state; flip the layer's maturity to SHIPPED **with
an evidence link** in the disposition table and the white-paper maturity map. A layer that cannot
honestly certify stays PARTIAL with a named blocker — an honest "not yet" is a valid disposition.

### Gates between phases (hard)
- **G-explore:** all six gap reports exist and are reconciled against the unmerged branches. Only
  then does any PLAN phase start (so we plan against a complete picture and can resequence globally).
- **G-plan-per-layer:** a layer's plan is reviewed for disjoint file sets and correct dependency
  order before its BUILD starts.
- **G-certify-per-layer:** a layer flips to SHIPPED only on evidence, never on assertion.
- **G-final:** all in-scope layers SHIPPED (or honestly-blocked + dispositioned); the maturity map
  regenerated; the Bundle campaign is cleared to open.

### Why this is safe to under-specify now
The EXPLORE phase is cheap and read-only, so paying to look before planning is nearly free. The
PLAN phase is where detail is created, and it is created against *known* gaps, so it cannot
over-fit a guess. If EXPLORE reveals a layer is far larger than the map implied, we learn it before
committing build effort — and can re-scope, defer, or split with full information.

## 5. Starting map (what the inventories already told us)

This is the EXPLORE phase's head-start, not its conclusion — each brief (§6) verifies and extends it.
Sourced from `analysis/platform-charter-2026-07-16/inventory-{a,b,c}-*.md`.

- **Execution Fabric.** The 4-engine plane (LiteLLM → Ollama / llama-swap / SGLang / open-source
  cloud) is real. Suspected gaps: frontier tier reserved-but-inert; SGLang unvalidated for
  quality-sensitive traffic after ADR-015 withdrew its headline; stale model rosters in config; no
  provider-neutral route policy or cross-tier equivalence test; self-host is Phase-N (likely
  out-of-scope / defer).
- **Trust Spine.** Ladder, ExpRun, lab-eval, the BFCL battery (minted the first verified row) are
  real. Suspected gaps: the fault suite is a **stub** (degenerate under its own no-fire kill);
  contamination twins, verify-or-abstain, and signing are **soft/opt-in** not enforced; scoreboard
  aggregates at model grain, not `(model, config_hash)`; not every eval family has a promotion
  driver; pre-reg numeric checks are soft. `c3-batch-G` adds external eval loaders — reconcile.
- **Context Fabric (shared only).** ingest→chunk→embed→hybrid→rerank, `kb_query`, ADR-043 context
  packing are real. Suspected gaps: retrieval **evidence debt** (pre-`0ff9790` LanceDB-cap numbers
  need re-verify/quarantine); query-rewrite/HyDE exists but is a no-network stub, not
  production-wired; no typed cross-layer **context-pack schema**; episodic memory (ADR-030) parked
  at EXP-042. `c3-batch-D` adds EXP-051 scaffolding — reconcile. **Per-agent KB is out (Decision K).**
- **Compositions.** Composition blocks + six team-shape bodies run. Suspected gaps: no common
  **evidence envelope** (source spans / tool receipts / actor identity / verdicts / post-action
  state) — this is why six bodies were reasoned-*excluded* from verifier wiring, and it is likely
  the single highest-leverage gap in this layer; signed composition manifest + arbitrary topology
  PLANNED. **General orchestrator stays killed (Decision O).**
- **Media Toolchain.** lab-diffusion is a real multi-lane domain; `media_generator` is a real body.
  Suspected gaps: `media_generator` is **image-only** and its container path only does
  generate/critique/refine (edit/upscale/cutout/score raise `HostRouteUnavailable`); **lab-vision is
  uncommitted, un-gated worktree code** (the perception "eyes" — ~250 mypy errors, failing tests,
  rejected by its own review gate) — this is the biggest single item; the safety output classifier
  defaults to **no-op**; diffusion evals are smoke-only, not finding-grade; a cross-package
  `model_registry` extraction is uncommitted.
- **Heddle · operate (substrate only, Decision H).** Event backbone, approval broker, headless
  pipeline mechanics are real. Suspected gaps: the lab-body **bridge covers only 4 bodies**; the
  control protocol is partial because `run_agent` has **no general yield/resume** so bridged bodies
  can't honor the full pause/resume/inject command set; the callable-agent contract omits some
  ADR-063 fields; live pipeline certification is pending. **Final UI is out (Decision H).**
- **Runtime Spine + Bodies (re-verify, not rebuild).** authz ratchet persistence lands via
  `c3-batch-F` — verify it is *enforced* and survives restart before re-blessing Runtime Spine as
  SHIPPED. Bodies: confirm the six verifier exclusions are recorded as honest design boundaries.

## 6. The EXPLORE briefs (the generalized work produced now)

Each brief is dispatched read-only and returns the fixed-schema gap report (§4-A). Shared preamble
for every brief: *read `CLAUDE.md` + the charter + this plan §2 (the SHIPPED bar) + §4-A (the report
schema) + the cited inventory file; produce ONLY `analysis/layers-to-shipped-2026-07-16/gap-<layer>.md`;
read-only, no tree changes; do not read `/data/lab/exp030b/shadow/`; cite every claim.*

### 6.1 EXPLORE · Execution Fabric
Specialized SHIPPED bar to test against: **(a)** every tier is either actively serving or
structurally-ready with a passing smoke that proves a real call reaches it; **(b)** SGLang is either
re-validated (corrected-parser, N≥8 BFCL, per ADR-015) OR an *enforced* guard refuses
quality-sensitive certified traffic to it; **(c)** a provider-neutral route policy + a reproducible
cross-tier equivalence test exist; **(d)** model rosters come from live config, not hardcoded lists;
**(e)** spend caps + private-workload floor are enforced with a test that shows a violation refused.
Read: inventory-c "Deploy/serve/route"; `conf/serving/*`; `lab.platform.{model_tier,spend,
litellm_client,frontier_audit}`; ADR-018/026/015/035. Determine per gap whether self-host (Phase-N)
should be explicitly deferred here.

### 6.2 EXPLORE · Trust Spine
Specialized SHIPPED bar: **(a)** every suite that feeds a deployable claim is real (the fault suite
is rebuilt to fire on real faults, OR the safety axis is honestly re-scoped to what constraint +
injection cover, with the gap named on the board); **(b)** contamination (n≥100 stratified),
verify-or-abstain, and trust-transition signing are **enforced** at the gate, not opt-in;
**(c)** the scoreboard aggregates at `(model, config_hash)` grain per ADR-009, not model-level;
**(d)** every eval family that feeds the board has a real promotion driver (the generic runner's
inability to certify is documented, not a hidden gap); **(e)** pre-reg numeric checks (N≥8, BH-FDR,
contamination-probe-when-FT-adjacent) are enforced at commit. Read: inventory-c "Test/certify";
`lab-eval/*`; `lab.platform.{trust,verifier}`; `lab.analyze.scoreboard`; ADR-004/008/009/042;
`docs/registries/invariants.md`. Reconcile `c3-batch-G`. Flag anything that is really a *policy*
decision for the owner (e.g. "drop the fault axis vs fund a real fault suite").

### 6.3 EXPLORE · Context Fabric (shared services only)
Specialized SHIPPED bar: **(a)** the retrieval evidence debt is closed — pre-`0ff9790`
hybrid-retrieval findings (F-006/F-007/F-035/F-054 and any body run using `kb_query`) are
re-verified or explicitly quarantined DO-NOT-CITE; **(b)** query-rewrite is production-wired
(a real LLM caller, not the no-network stub) and its value is certified or it is turned off with a
reason; **(c)** a typed **context-pack schema** exists that can carry KB hits + memory + tool
evidence + provenance + token budget across council/pipeline calls; **(d)** episodic memory is
validated (EXP-042 unparked) or honestly scoped as experimental. **Explicitly exclude the per-agent
KB (Decision K) — if you find work that belongs to it, tag it `→bundle-campaign` and stop.** Read:
inventory-b Part 1; `lab-rag/*`; `lab.platform.{agent_memory,memory_store}`; ADR-030/041/043/047;
`docs/runbooks/kb-lifecycle.md`. Reconcile `c3-batch-D`.

### 6.4 EXPLORE · Compositions
Specialized SHIPPED bar: **(a)** the composition primitives (agent-as-tool, pipeline, blackboard,
handoff, guardrail, explore-then-verify, escalate) are complete and tested on the real path;
**(b)** a common **evidence envelope** exists — a typed structure preserved across every composition
edge carrying source spans, tool receipts, actor identity, verdicts, and post-action state — such
that the six currently-excluded team-shape bodies (supervisor, mixture-of-agents, chain-of-agents,
plan-then-execute, blackboard-researcher, gui-act) can now be *honestly* verifier-wired or are
*honestly* documented as unverifiable-by-construction; **(c)** the signed composition manifest +
arbitrary-topology runtime is either delivered or explicitly deferred with a successor.
**The general hierarchical orchestrator STAYS KILLED (Decision O)** — do not plan to build it; the
default-single router is the shipped production posture. Read: inventory-a "bodies to multi-agent
architectures"; `lab.platform.composition`; the six bodies + `_verifier_wiring.py`; ADR-014/050/070;
`F-064`. The evidence envelope is the likely keystone gap — size it carefully.

### 6.5 EXPLORE · Media Toolchain
Specialized SHIPPED bar: **(a)** `lab-vision` is committed, workspace-registered, and gate-clean
(mypy + tests green) — it cannot be SHIPPED as untracked worktree code; **(b)** `media_generator`'s
declared operations all work in the container path (host routes for edit/upscale/cutout/score
completed, or those ops removed from the contract with a reason); **(c)** the safety output
classifier is real (not a no-op) and provenance degradation paths are either closed or the claim is
narrowed to what actually holds; **(d)** at least one **finding-grade** diffusion eval exists
(EXP-080/081/082 promoted past smoke), so the media axis has real evidence; **(e)** the cross-package
`model_registry` extraction is committed and both diffusion + vision use one gate. **In the report,
decide explicitly** whether a *general media-agent authoring template* is in scope here or belongs
to the Bundle campaign — recommend the latter unless it is cheap. Read: inventory-b Part 2;
`lab-diffusion/*`; `packages/lab-vision/*` (note: another session owns the live vision build —
coordinate, do not collide); `media_generator/*`; ADR-072..076; the vision handoff in the
2026-07-15 daily log. **This is expected to be the largest layer** — flag if lab-vision alone is a
sub-campaign.

### 6.6 EXPLORE · Heddle · operate (substrate, Decision H)
Specialized SHIPPED bar (substrate + parity, **NOT** the final UI): **(a)** the event backbone,
control protocol, and approval broker are complete and their invariants enforced (a steer can never
bypass the tool-permission gate; approvals fail closed); **(b)** `run_agent` gains a general
yield/resume protocol so bridged bodies honor the *full* pause/resume/inject/edit/kill command set,
not a subset; **(c)** **every active body** is bridged and callable (not just the current 4), each
carrying all ADR-063 callable-agent-contract fields; **(d)** headless pipeline certification runs on
the real path (the pending spend job), and pipeline-calls-pipeline is delivered or deferred with a
successor. **The final operator interface is explicitly a SEPARATE design track, out of scope
here** — do not plan UI work; plan the substrate that any future UI will sit on. Read: inventory-a
"Heddle"; `lab-heddle/*` (runs/bridge/control/pipelines); ADR-062/063/064/065/071; the run_agent
runtime. Body-bridge parity across ~40 bodies + the yield/resume protocol are the likely big items.

### 6.7 EXPLORE · Runtime Spine + Bodies (re-verify)
Lighter, since these are already SHIPPED — the job is to *confirm they still are* after this
session's changes, not to rebuild. **(a)** Verify the authz ratchet (`c3-batch-F`) is enforced and
survives a simulated restart; **(b)** confirm ADR-039 containerization has no new bypass; **(c)**
confirm the six Bodies verifier-exclusions are recorded as deliberate boundaries, and that the 13
wired bodies actually enforce their verifier at compose time. Produce a short gap report; most
entries should be "verified SHIPPED, evidence: …". Read: inventory-a "runtime/authz/bodies";
`lab.platform.{agent_runtime,authz,control}`; `lab-bodies/_verification_registry.py`; `c3-batch-F`.

## 7. Sequencing — dependency-ordered waves

EXPLORE all seven layers **in parallel first** (read-only, no collisions, cheap) so we plan against
a complete picture (gate G-explore). Then BUILD in dependency order — later layers depend on earlier
ones being solid enough to certify against:

- **Wave 0 — reconcile.** Merge the four in-flight batches first (F→Runtime, D→Context, G→Trust,
  B→gpu_lease), reviewing F's authz semantics. This removes pending credit from every gap report
  before BUILD sizing.
- **Wave 1 — the base.** Runtime Spine (re-verify) → Trust Spine. *Rationale:* the Trust Spine is
  how every other layer certifies; it must be real and enforced before we can honestly certify
  anything else. Execution Fabric runs alongside (independent files).
- **Wave 2 — the middle.** Context Fabric + Compositions. Both depend on a solid runtime and a real
  Trust Spine to certify against. The composition evidence envelope may touch the runtime — sequence
  it after Runtime re-verify.
- **Wave 3 — the heavy edge.** Media Toolchain (likely the largest; lab-vision may itself be a
  sub-campaign) + Heddle substrate. Both consume the lower layers; both are big enough to warrant
  their own internal batching. Coordinate Media with the other session already building lab-vision.
- **Wave 4 — final certify.** Re-run every layer's CERTIFY, regenerate the white-paper maturity map,
  flip the board, and open the Bundle campaign (gate G-final).

Within a wave, layers with disjoint file sets parallelize; the single-committer discipline serializes
merges. Re-sequence freely after G-explore if a gap report reveals a cross-layer dependency.

## 8. Governance, state & disposition (stateless, resumable)

- **Ledger** `analysis/layers-to-shipped-2026-07-16/campaign.jsonl`, append-only, one line per phase
  transition per layer/gap: `{ts, layer, gap_id?, phase: explore|plan|build|certify, status, agent,
  worktree?, commit?, note}`. Recovery = replay. Committed + pushed at each gate.
- **Per-layer artifacts** live under `analysis/layers-to-shipped-2026-07-16/`: `gap-<layer>.md`
  (explore), `plan-<layer>.md` (plan), and the CERTIFY evidence.
- **Disposition table** (below) — every layer AND every gap ends in exactly one terminal state.
  Seeded at layer grain now; gap rows added as EXPLORE produces them.

| Item | Disposition |
|---|---|
| Execution Fabric | OPEN — explore not yet run |
| Trust Spine | OPEN — explore not yet run (batch G reconcile pending) |
| Context Fabric (shared) | OPEN — explore not yet run (batch D reconcile pending) |
| Compositions | OPEN — explore not yet run |
| Media Toolchain | OPEN — explore not yet run (coordinate lab-vision with other session) |
| Heddle · operate (substrate) | OPEN — explore not yet run |
| Runtime Spine + Bodies (re-verify) | OPEN — explore not yet run (batch F reconcile pending) |
| Decision H / O / K | RECOMMENDED-DEFAULT recorded — owner confirmation pending |
| Privileged Core | OUT-OF-SCOPE (own campaign) |
| Agent-System Bundle + per-agent KB | DEFERRED — the following campaign |

## 9. What this campaign explicitly does NOT do (fences)

- **Does not build the Agent-System Bundle or the per-agent KB.** That is the next campaign; this one
  makes its foundation solid. Work that belongs to it is tagged `→bundle-campaign` and stopped.
- **Does not rebuild the general orchestrator** (EXP-072 KILL stands; Decision O).
- **Does not design or ship the final Heddle interface** (Decision H — separate design track).
- **Does not change the method invariant** — pre-registration, trust ladder, scoreboard, ExpRun
  remain the constitution; a "layer SHIPPED" claim is itself gated on real evidence.
- **Does not fast-track by lowering the bar.** A layer that cannot honestly certify stays PARTIAL
  with a named blocker; an honest "not yet" beats a green light that isn't earned.

## 10. Risks

1. **A layer is secretly a sub-campaign** (lab-vision is the prime suspect). Mitigation: the
   "is it secretly bigger?" paragraph in every gap report; re-scope at G-explore before committing.
2. **Shared-tree contention** (the defining friction of the 2026-07-15/16 session). Mitigation:
   worktrees + disjoint file sets + single-committer + the never-delete-index.lock /
   snapshot-before-unstage discipline (§4-C).
3. **Cross-session collision on lab-vision** — another session owns the live build. Mitigation:
   crew-coordinate before Media BUILD; do not collide.
4. **Certification is circular** — certifying a layer with a Trust Spine that isn't itself shipped.
   Mitigation: Wave-1 orders Trust Spine before the layers that certify against it.
5. **Scope creep from "shipped" perfectionism.** Mitigation: the SHIPPED bar (§2) is "no truthful
   caveat," not "every conceivable case"; coverage is "what the contract promises," and gaps beyond
   that are deferred-with-reason, not chased.

## 11. Immediate next actions (once this plan is approved)
1. Owner confirms/flips Decisions H, O, K (§3).
2. Merge Wave-0 batches (F/D/G/B), reviewing F.
3. Dispatch all seven EXPLORE briefs (§6) read-only, in parallel → seven gap reports.
4. At G-explore: read the reports, resequence if needed, then author per-layer PLANs just-in-time.
5. Execute Waves 1→4, certifying each layer on evidence.
