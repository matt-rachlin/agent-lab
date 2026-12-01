---
doc_id: spec-unified-lab-gui-2026-07-14
title: 'Heddle — unified lab GUI specification (complete control, visibility, and management of the lab)'
zone: lab
kind: plan
status: active
owner: m
created: '2026-07-14'
last_updated: '2026-07-14'
last_verified: '2026-07-14'
tags: [lab, gui, platform, loom, spec, control-plane, observability, agents]
depends_on:
- kind: doc
  target: adr-062-loom-event-sourced-backbone
- kind: doc
  target: adr-063-loom-callable-agent-contract
- kind: doc
  target: adr-064-loom-control-plane-protocol
- kind: doc
  target: adr-065-loom-pipeline-container-mode
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-069-cross-session-coordination
- kind: doc
  target: platform-context-package-2026-07-10
---

# Heddle — unified lab GUI specification

*Codename provisional (a heddle is the loom part that lifts and separates the threads so
the weaver can work them — the operator's control surface over every thread). Rename at will.*

## 0. TL;DR

One web application, served on m-box over Tailscale, that is the **control room, research
workbench, and agent studio** for the entire lab: every agent chattable and steerable, every
run observable to the token and replayable to the event, every experiment watchable live
against its pre-registered gates, every container/mount/network/GPU manageable, every
research artifact (EXP/finding/ADR/trust chain) navigable — and the missing capabilities
(human tool-approval channel, container fleet view, live sweep matrix, trajectory corpus
search, agent/pipeline builders, intervention experiments) built in, not bolted on.

It **federates** existing state stores behind one backend and one normalized event envelope,
and **absorbs Loom** — the experimental event-sourced agent platform is lifted into the lab
repo as Heddle's run substrate (event log + CQRS command channel), its repo archived, its
five surfaces replaced by this GUI (§2.1). Bridges cover what the substrate doesn't see
(pueue, MLflow, crew, labjobs, podman, files), and the **15-TUI suite is subsumed over time**
(parity map in §7). Every mutation routes through an existing gated path — steering can
never bypass the ADR-013 authz gate (§6).

## 1. Vision & scope

The lab is a full AI research operation: one human + a fleet of agents (containerized lab
bodies, Loom runs, Claude Code sessions, cloud models, local models on a 12 GB GPU)
developing and *researching* AI agents — their capabilities, interactions, architectures,
failure modes. The GUI's job is to make that operation **completely visible, completely
controllable, and faster to do research in**:

- **Interact** — chat with any model or body; steer any running agent (pause / inject /
  redirect / approve / edit / fork / swap model / kill); converse with several agents at once.
- **Observe** — thinking, outputs, tool calls, costs, containers, queues, GPU — live and
  historical, down to the single event and up to the whole-fleet rollup.
- **Build** — author agents, prompts, tool surfaces, container specs, pipelines/workflows;
  test-drive in sandboxes; promote through eval gates.
- **Research** — capability matrices, behavioral comparisons, intervention (what-if) forking,
  trajectory corpus mining, failure clustering, eval arenas, red-team probes; the raw-run →
  analysis → finding → trust-ladder chain navigable end to end.
- **Operate** — dispatch, queues, budgets, kill switches, container fleet, networks, models,
  service health, attention management.

Out of scope (link out, don't rebuild): MLflow's own charting UI, Grafana dashboards, the
mkdocs site, $EDITOR-grade text editing. Out of scope for v1: multi-user identity beyond the
observe/control role split; the Loom orchestrator itself (gated on EXP-072 — but the GUI is
designed so orchestrated run-trees render the day it lands).

## 2. Settled decisions

| Decision | Choice |
|---|---|
| Medium | Web app on m-box, reachable over Tailscale (desktop / laptop / phone) |
| Relationship to Loom | **Heddle absorbs and replaces Loom** (decision 2026-07-14): the substrate (event log, command channel, worker, spec store, supervisor, policy/signing, pipelines) is lifted into the lab repo; the experimental repo is archived; all five Loom surfaces retire into this GUI (§2.1) |
| Code home | `packages/lab-heddle` (14th workspace member: `lab.heddle.runs` = absorbed substrate, `lab.heddle.server` = GUI backend) + `apps/heddle` (React frontend) |
| TUI suite | Subsumed over time; parity map + retirement criteria in §7 |
| Deliverable | This spec, landed in lab docs; ADR (absorption + consolidation) + design + phased build to follow |
| Frontend / backend | React/TS SPA; Python (FastAPI + asyncio) backend-for-frontend; WebSocket/SSE live layer |
| Safety | All existing invariants inherited unchanged (§6) |

### 2.1 Loom absorption & archival — what "Heddle replaces Loom" implies

**Kept (the architecture and the code survive; the repo and the name retire):**
- ADR-062/063/064/065 remain **accepted** — they describe the event-sourced backbone,
  callable-agent contract, control-plane protocol, and dual-mode pipelines that Heddle now
  embodies. Each gets a short amendment: "home = `lab.heddle.runs`, surfaces = Heddle GUI;
  the Loom codename is retired." A new ADR records the absorption itself and satisfies the
  ADR-059 operator-surface consolidation mandate.
- The substrate modules move ~verbatim: events / store / bus / commands / worker / steering /
  projections / registry / spec_store / supervisor / policy / signing / remote / journal /
  audit / diff / fork / query / compaction / sentinel / bundles / pipelines / lab_bridge.
  Import path `loom.*` → `lab.heddle.runs.*`; they pass the lab gates (`just check`) like any
  workspace member.
- The Postgres event store keeps its data: database `loom` is renamed `heddle` at lift time
  (single `ALTER DATABASE`, one-user box); `LOOM_PG_DSN` → `HEDDLE_PG_DSN` etc. Existing run
  history replays unchanged.
- Wire names rename with it (`loom:events:*` → `heddle:events:*`, `loom:commands:*` →
  `heddle:commands:*`): after absorption every producer/consumer is in-tree, so the rename is
  one atomic change, not a migration window.
- File-backed agent specs move `~/.config/loom/` → `~/.config/heddle/`; artifacts
  `~/outputs/loom/` → `~/outputs/heddle/` (symlink left behind).

**Replaced (retired at absorption or at GUI parity — see §7):**
- `loom web` (stdlib dashboard) — dropped at absorption; the Heddle frontend replaces it, the
  HTTP/SSE API contract carries forward into `lab.heddle.server`.
- `loom watch` / `loom dashboard` TUIs — kept working through Phase 1 as the fallback
  surface, retired at Run-Cockpit parity.
- `loom serve-control` MCP server — re-registered with Claude Code as `heddle-control`
  (same 9 tools + spawn; the CC controller seam is unchanged in substance).
- `loom` CLI — absorbed as `heddle` verbs (standalone entry point or `lab heddle …`;
  design decides), same ~35 verbs.
- The `lab_bridge` inversion: "lab never imports loom" dies with the separate repo — the
  bridge becomes an in-tree consumer of `lab.platform.control.set_action_sink`. The
  **sink seam itself stays** (ADR-063 amendment): audit-commit-then-emit is what keeps the
  event log and the audit chain agreeing by construction.

**Archival:** `~/code/experimental/loom` → `~/code/_archive/loom-2026-07-NN/` with a
tombstone README pointing at `lab.heddle.runs` + the absorption ADR (ADR-071), after the lift lands
green (tests ported, MCP re-registered, DB renamed). Memory/docs references repointed.

## 3. Design principles

1. **Postgres is truth, Valkey is now, files are blobs** (ADR-057/062/069). The GUI backend
   is *one more subscriber* — it introduces no new store of record. Backfill from the durable
   store, then attach to the live stream; never treat the bus as authoritative.
2. **One write path per domain, always gated.** Agent steering → `heddle:commands` through the
   CommandHandler; lab-agent control → `lab.platform.control` / labjobs terminate; research
   mutations → `lab` CLI semantics (exp register, finding promote, sweep dispatch with
   pre-reg gate); infra → podman/pueue verbs wrapped in joined, audited actions. The GUI
   never writes PG tables directly.
3. **Steering is untrusted input to the authz gate, never a bypass** (ADR-064 §6). An inject
   can never approve a confirmation; approval authority is not conferred by spawn or by UI
   access; the ADR-013 gate stays downstream of every GUI action.
4. **Everything is a deep-linkable entity.** `/run/<id>`, `/exp/EXP-072`, `/cell/<run_id>`,
   `/agent/scout`, `/container/lab-pueue-42`, `/finding/F-058`, `/model/qwen3-14b`,
   `/claim/<hash>`. The GUI is a navigable research graph; the EXP → sweep → job → container
   → run → trajectory → finding → trust-row chain is one unbroken path. Entity references are
   canonical *nullable composites* (EXP slug, pueue id, container name, MLflow run id, Loom
   run_id+seq, finding slug — whichever subset is known), and incomplete joins render as
   typed states — "link absent", "source unavailable", "join ambiguous" — never a fabricated
   clean graph; absent links carry a file-a-link-repair action.
5. **One normalized event envelope.** Loom's `{id ULID, entity_id, seq, type, source,
   caused_by, ts, payload}` is the standard; labjobs / crew / council / pueue-mirror / file
   events map onto it in the backend adapters.
6. **Attention is the scarce resource.** Waiting-on-human surfaces first; a triaged attention
   inbox instead of N notification channels; interruptions routed by severity, with voice /
   ntfy / sticky as configured sinks.
7. **Degrade gracefully, with a typed freshness vocabulary.** Every panel renders with any
   subset of backends down (the eval-dashboard pattern); every live indicator carries one of
   `live / durable-only / stale / unreachable / unknown` plus data age. A down live layer
   must render "live degraded, durable truth available" — never an empty fleet.
8. **Honest rendering, typed.** Every trace/timeline element carries a data-fidelity class:
   **live/exact-event** (durable Loom fact) · **live/estimated-usage** (TokenTally
   ~4-chars/token) · **live/action-only** (bridged lab body via the committed action log) ·
   **persisted/post-hoc** (ExpRun traces, agent_logs) · **unavailable** (never emitted).
   Never label `LLMResponded.text` as hidden chain-of-thought; never fake liveness.
9. **Commands are requests, facts are truth.** A steering action renders as *published →
   observed fact* (or `CommandRejected`), matched by command id — never as an optimistic
   "success". Known audit blind spots (a `query`, approve/deny with nothing pending,
   validation no-ops, commands on a run no worker drains) render as "unconfirmed / no fact".

## 4. Architecture

### 4.1 Backend data plane

One asyncio FastAPI service (`heddle-server`, host-side, unsandboxed, systemd user unit).
Because the run substrate is in-tree (§2.1), the server imports its projections, diff,
audit, fork, and policy code **directly** — no vendored readers, no cross-repo seam; the
stream/DB adapters below are for liveness and for the non-substrate sources. (Channel and
env names below are written post-rename: `heddle:*`, `HEDDLE_*`.)

- **Live (push) adapters**: Valkey pub/sub `labjobs:events`, `crew:events`, `council:events`
  (state-key snapshot on connect, then channel — the labjobs-TUI pattern); Valkey Streams
  `heddle:events:<run_id>` (XREAD BLOCK — live + replay in one API); host valkey AND
  lab-valkey (the two-valkeys split — backend connects to both).
- **Durable (pull) adapters**: PG `lab` (bigserial-cursor polling of append-only
  `agent_action_log`, `trust_transitions`, `crew_event`, `experiment_runs`, `actor_spend`;
  plus reads of `findings`, `models`, `agent_control`, `crew_*`); PG `heddle.events` (seq
  cursor); MLflow REST (artifacts/metrics detail); pueue via the `lab_pueue_mirror` labjobs
  keys (socket fallback); podman (`podman ps/inspect/stats/logs -f` via subprocess or socket).
- **File adapters**: inotify tails of `analysis/EXP-*/trace-*.jsonl` (per-cell live sweep
  progress — the highest-value file signal), `docs/{exp,findings,adr,log}` frontmatter watch,
  `~/db/m/docs.db` (immutable read), papers dir, Loom spec dir, container spec dir.
- **Normalizer**: every adapter emits the §3.5 envelope onto an internal bus; per-client
  WebSocket fan-out with topic subscriptions (`run:<id>`, `fleet`, `exp:<slug>`, `approvals`,
  `infra`), coalesced flush (~30 fps max), tiered backpressure (lossless for text, lossy for
  ephemera — the Loom TUI discipline, ported to the web).
- **REST/query surface**: entity endpoints mirroring the deep-link routes; a `/api/stats`
  fleet rollup (the aggregate API Loom lacks); full-text trajectory search endpoint (§5 F4).

### 4.2 Action plane

Every GUI action maps to an existing gated verb; the backend adds **composition and audit**,
never new authority:

| GUI action | Path |
|---|---|
| Steer Loom run (10 kinds) | publish Command → `heddle:commands:<run_id>` → CommandHandler (policy + signature gates) |
| Approve/deny lab-agent tool | the **approval broker** (§4.5) resolving `run_agent`'s `approver` callback; audited via `record_action` |
| Spawn agent / pipeline | Loom `RunSupervisor` (bounded pool, 429 shed) |
| Dispatch sweep/script | `lab.platform.dispatch` (full gate battery: ADR-039 + labjobs + ExpRun lints; group picker; dry-run argv preview) |
| Kill job | **verified kill**: Loom interrupt + pueue kill + labjobs terminate + `podman stop lab-pueue-<id>` + survivor rescan, one verb with per-layer receipts — the button stays amber until every layer acks AND the container is confirmed absent; survivors pin as orphan incidents (§5 D1) |
| Global kill switch / budget | `lab.platform.control.kill()/clear` + `agent_control` budgets |
| Finding/trust mutations | `lab finding promote` semantics; human-minted rungs stay human-gated in the UI (control role + confirm) |
| Model ops | ollama / llama-swap / litellm APIs; GPU lease verbs from `lab.core.gpu_lease` |
| Crew ops | crew evict/release/broadcast/nudge |

### 4.3 Auth & remote

Inherit Loom wave-5 wholesale: tailnet-bind only (never 0.0.0.0), mTLS with CN→role for
remote clients, **observe vs control role split**, Ed25519-signed command envelopes where
policy requires, replay guard, command journal (journal-before-publish). Local loopback stays
frictionless. The GUI is "just another controller" — indistinguishable in transport from the
TUI or a Claude Code MCP client, privileged only in policy. Phone access = same web app,
responsive glance layout (§5 G4), observe + approval-grade actions by default.

### 4.4 Frontend

React + TypeScript SPA; URL router mirrors the entity model (deep links are the navigation
primitive); a client-side live store fed by one WebSocket with per-topic subscriptions;
virtualized event/log lists (10k+ events); command palette (Cmd+K) as primary nav; light/dark;
keyboard-first steering (the `loom watch` keybindings carry over). Chart discipline per the
house dataviz rules.

### 4.5 New backend capabilities that must be built (not re-skins)

1. **Approval broker** — the missing human-in-the-loop channel. Loom confirmations already
   block-until-resolved; lab bodies need parity, and `set_action_sink` cannot provide it
   (it is post-commit observation, structurally unable to carry approvals). The broker
   therefore depends on **a new yield/wait seam in `run_agent`**: the existing `approver`
   callback wired to a run-scoped channel that emits a ConfirmationRequested-equivalent and
   blocks on resolution, with the decision still passing the ADR-013 gate and landing in
   `agent_action_log`. Timeouts/default-deny are recorded as durable resolution facts, never
   held in browser state. Until the seam lands, the lab lane of the Approval Inbox displays
   "fail-closed / no interactive channel" honestly — not a disabled approve button. **This
   changes agent behavior from "deny anything risky" to "ask the human."**
2. **Global run-index stream** — Loom has per-run streams only; the backend maintains a
   fleet-level index (new runs, status flips, awaiting-confirmation) so the fleet board is
   push-fed, not 5 s-polled.
3. **Trajectory normalizer** — one read model over the ≥4 trajectory formats (Loom events,
   ExpRun trace.jsonl, `agent_logs.turns`, Harbor/ATIF) so every viewer/search works on all
   of them.
4. **Container↔job joiner** — the `lab-pueue-<id>` naming convention materialized as a
   first-class lifecycle object: pueue task ↔ container ↔ labjob ↔ ExpRun/MLflow run ↔
   action-log rows; orphan detection = podman-ps minus pueue-running.
5. **Real token accounting** — capture litellm usage payloads into events/traces (Loom's
   ~4-chars/token estimate and the spend ledger reconciled in one place).
6. **Doc-graph writer hooks** — GUI edits to frontmattered docs trigger `m docs touch/scan`
   so the graph stays fresh.

## 5. Interface inventory

Priorities: **[CORE]** = the reason this GUI exists / replaces a daily surface; **[HIGH]** =
strong research or operational value, build soon after; **[NICE]** = valuable, defer.
Each interface: what it shows → what it affords → data feeds.

### A. Live agent interaction

**A1. Run Cockpit** [CORE] — the single-run telepresence view. Header (agent/version, goal,
status, turns, tokens in/out, est. cost, model, elapsed, pulsing AWAITING-CONFIRMATION
banner). Causal event timeline (21 Loom event types, indentation by `caused_by`, tool
request/response paired by `request_hash`, expandable payloads). Conversation projection
rendered as chat — assistant turns, injected steering tagged `[steering:<source>]`, tool
calls as collapsible cards; "thinking"/reasoning content rendered where the model surface
provides it. Honest-liveness badge for bridged lab bodies (action plane only today).
*Affords*: the full steering vocabulary — pause/resume (p/r), inject (i), interrupt (x),
approve/deny (a/d, only when pending), edit next action, set_model (picker filtered to
what's servable now), fork-from-any-event (right-click a seq), kill_subtree. Attach/detach is a reversible observer relationship:
detach stops the browser subscription (never pauses the run); reconnect backfills from last
known seq, dedupes, then tails live; each attached tab shows connection state, last durable
seq, role, and interaction-fidelity class. *Feeds*: Loom PG replay +
`heddle:events:<run_id>` stream; `set_action_sink` bridge for lab bodies; TokenTally.

**A2. Approval Inbox** [CORE] — every pending confirmation across Loom runs AND lab
`run_agent` approvals (via the new broker). Card: run, body, proposed tool + full args,
side-effect class, conversation context (last 3 messages), policy reason, cost so far, risk
badge, unattended-deny countdown. *Affords*: approve/deny with note, dry-run-first (shadow
execute, show result, then decide), open Run Cockpit, batch actions by risk class, filters.
*Feeds*: Loom `ConfirmationRequested/Resolved`, approval broker queue, `agent_action_log`,
authz policy metadata. *This is a genuinely new capability — no human-approval channel
exists today.*

**A3. Chat Switchboard** [CORE] — talk to anything: raw local model (ollama/llama-swap),
cloud model (litellm, tier badge L1/L2/L3), any lab body (~40, containerized per ADR-039),
any Loom agent spec, any pipeline. System prompt + params editable for raw chats;
conversations recorded as Loom runs (stub agent, searchable/forkable). *Affords*: send/attach,
pick tool surface, model swap mid-thread, side-by-side dual-model compare, save prompt as
content-addressed template, export transcript → finding/EXP note, "promote this chat into a
full run/eval". Centralizes the 11 CLI body verbs that today have no visual surface. *Feeds*:
litellm chokepoint (audited), RunSupervisor, body registry, `models` PG table, prompt registry.

**A4. Multi-Agent Room** [HIGH] — freeform multi-party conversation: human + N participants
(bodies/models/specs), color-coded, @mentions, per-participant "thinking" indicator; a
moderator seat (human or a body) decides who speaks. **v1 is a federated room** (the
orchestrator is EXP-072-gated and no shared-conversation entity exists): each participant is
its own run; the room interleaves the separate streams by timestamp (each run's `seq` stays
authoritative); agents do NOT automatically see each other — broadcast = one
independently-gated `inject` per target, and every relay renders twice (source selection +
target injection) so cross-agent context transfer is always explicit. Exportable, replayable,
forkable per participant. Prototyping ground for interactions later codified as pipelines
(C2). *Feeds*: RunSupervisor spawn per participant, composition primitives, council bus.

**A5. Fleet Situation Board** [CORE] — every live entity in one table: Loom runs, sweeps
(with cell progress), pueue tasks, labjobs, crew Claude-sessions, council consults, pipeline
jobs, gpuw workers. Status/attention flags (⚠ pending approval, 🔴 error, 💰 near budget),
grouped by EXP or free; summary strip (active count, spend today, GPU holder, pending
approvals). *Affords*: drill into anything, joined kill, filter to needs-attention, group
broadcast inject, evict/release crew ops. *Feeds*: global run-index stream, labjobs keys,
crew PG+events, pueue mirror, gpu lease key, spend ledger.

**A6. Steering Command Palette** [CORE] — Cmd+K verb layer over everything: type an entity
then a verb (`EXP-072 kill cells failed`, `scout inject "check the CI"`, `approve pending`).
Previews the command envelope + policy verdict + signature requirement before send. *Feeds*:
command handler policy dry-run (`check_policy`), entity search index.

**A7. Claude-Code Controller Presence** [HIGH] — the other steering surface made visible:
which external controllers (CC sessions via `loom-control` MCP, crew sessions) are attached,
what commands each issued (command journal + audit projection), per-source attribution in
every timeline. Arbitration honesty: today ordering comes only from the single-consumer
command stream — `Command.priority` exists but nothing consumes it (R18 deferred). The GUI
warns before sending a command that conflicts with a newer observed intervention
(pause→resume races, dueling edits, approve-vs-interrupt) and exposes lease/yield/override
controls only once the R18 backend (priority + advisory TTL'd control lease) exists — never
a browser-side lock. *Feeds*: `loom audit`, command journal, crew roster.

**A8. Interaction Coverage Matrix** [HIGH] — fleet-level honesty table: rows = active
runs/jobs, columns = every interaction affordance (chat, live messages, token stream, tool
trace, pause/resume, inject, interrupt, approve/deny, edit, set_model, fork, kill_subtree,
attach); each cell typed native / partial / post-hoc / policy-denied / unsupported with a
click-through explanation. The five runtime classes (native Loom run, pipeline container,
bridged lab body, unbridged sweep cell, CC session) have very different capability sets —
this matrix prevents false affordances and blocks impossible bulk actions by construction.

### B. Run & experiment observability

**B1. Experiment War Room / Sweep Matrix** [CORE] — live grid for a sweep: rows model×config,
columns task×seed; cell = status color + score + gate pass/fail + cost + turns; live progress
from trace.jsonl tails + labjobs bars; pre-registered gates (N≥8, pass^k, bootstrap CI)
rendered as explicit overlay — "what must be true for this EXP to pass", with **tri-state
gates**: "not enough evidence yet" vs "gate failed" vs "gate definition changed after
`plan_git_sha`" (pre-reg drift — hard-blocks finding promotion until resolved); same-error
cluster strip (the fast-bail-at-50 heuristic, visualized); validity-gate state per cell
(raw → validity_passed → …); the **ExpRun three-leg persistence badge** (incremental trace
advancing / checkpoint fresh / MLflow linked — a broken leg is an attention-inbox incident
even while cells look active); ETA + cost projection. *Affords*: **kill with honest
granularity** — cells inside one sweep process are not independently killable, so the verb is
"stop owner, recover from checkpoint excluding this cell" (via `lab sweep recover` /
`retry-failed` / reconcile), never a fake per-cell kill; retry failed, quarantine cell,
pause/resume sweep, open cell trajectory, tail its trace live, promote to finding, export
scoreboard tags. *Feeds*: PG `experiment_runs`, trace.jsonl inotify, MLflow, `eval_results`,
labjobs, pueue mirror, sweep configs.

**B2. Trajectory Viewer (unified)** [CORE] — step-through of any trajectory regardless of
source format (the §4.5 normalizer): roles, messages, tool I/O syntax-highlighted, reasoning
segments, per-step tokens. *Affords*: full-text search within, bookmark steps, export a
segment as finding evidence, open in Time-Travel Debugger, diff two trajectories. Replaces
`traj` TUI and covers Loom + ExpRun + agent_logs + ATIF.

**B3. Time-Travel Debugger** [HIGH] — scrubber over the event log: at seq N, see exactly the
`LLMRequested.messages[]` the model saw, the raw response, the resulting action; causality
tree; effective-history (compaction-aware) vs raw log toggle; breakpoints on tool class.
*Affords*: scrub, fork at cursor (zero-token via content-addressed cache), export run bundle,
cross-run grep. *Feeds*: Loom replay, effective_history, fork, bundles.

**B4. Run Diff** [HIGH] — side-by-side alignment of two runs (LCP + step-keyed LCS from
`loom diff`): divergence point, changed model/tool/action, token delta, cache-served markers.
*Affords*: fork from shared prefix, export diff as finding-grade markdown.

**B5. Cost & Token Flamegraph** [HIGH] — icicle per run/sweep/day: turn → LLM call/tool obs,
colored by model/tool; compaction savings; budget cap line; spend-by-actor rollup vs ADR-026
caps. *Affords*: zoom, outlier hunt, jump-to-event, trigger budget kill, export. *Feeds*:
TokenTally, `llm_call_trace`, `actor_spend(+caps)`, litellm ledger.

**B6. Failure Clustering Board** [HIGH] — recent failures clustered by signature (error text
+ last tool + preceding action): count, cost burned, first-seen, representative trajectories;
known-incident classifier seeded with the house failure taxonomy (authz denial, litellm
restart, chmod drift, orphan container, OOM, model refusal…). *Affords*: kill-all-in-cluster,
quarantine cluster, file finding stub pre-filled with evidence, jump to podman logs.

### C. Agent & pipeline building (the studio)

**C1. Agent Studio** [CORE] — three panes. Catalog: all ~40 lab bodies + Loom file-backed
specs, with tier (H1-H6), posture (REQUIRED/OPTIONAL/NONE), trust ceiling, tools, model,
version history. Editor: tabs for system prompt (markdown, live preview), tools (checkbox
per TOOL_SERVERS entry showing side-effect class + confirmation flag), model (picker with
VRAM estimate), container spec (schema-validated form incl. the deny+allowlist⇒network
invariant), posture & policy (confirm_tools, max_turns, trust ceiling). Test-drive: an
embedded mini Run Cockpit spawning the candidate spec in a throwaway container. *Affords*:
create from template, validate, dry-run podman argv diff, version + set-default, diff
versions, spec hash for audit, promote (tier promotion demands an ablation EXP link —
ADR-049 made enforceable), export `conf/agents/*.yaml`. Promotion evidence binds to an
**evidence BOM** — the content-addressed transitive build fingerprint (spec + prompt hash +
tool schemas + hooks/skills + container-spec hash + image digest + model route); changing any
component returns the candidate to draft, and a spec version that has evidence is never
overwritten, only branched. Test-drive runs carry a permanent "sandbox — not promotion
evidence" banner (logged exploratory, can never satisfy a gate); "destroy sandbox" stops run
+ container, verifies no orphan remains, keeps the audit trail. Note: Loom's AgentSpec lacks
`tier`/`verification_posture`/`container_spec` fields today — the editor requires that schema
extension first (§9). *Feeds*: body registry + posture map (first consumer ever), Loom spec
store, container_spec loader, TOOL_SERVERS, models PG.

**C2. Pipeline / Workflow DAG Builder** [CORE] — visual composition of callable agents into
pipelines: nodes = bodies/stages (retriever/verifier/critic/planner/judge…), edges = typed
data flow (JSON-Schema contracts per ADR-065); `check_pipeline_verification` rendered as a
blocking visual gate (REQUIRED-posture body ⇒ verifier stage present); per-stage model +
residency plan (ModelPool). *Affords*: drag-compose, connection-time schema validation,
sandbox run (Mode-B containerized, fully observable in A1/A5 while running), eval-before-
promote (run vs task suite, gates shown), version + register, export deployable pipeline
container. Hand-scripted recipes remain the execution model until EXP-072 gates the
orchestrator; the builder emits exactly those recipes.

**C3. Prompt Lab** [HIGH] — the content-addressed prompt registry (ADR-034) as a first-class
surface: version tree, diffs, usage map (which bodies/EXPs pin which prompt version), A/B a
prompt change against saved scenarios before promoting. *Feeds*: PG `prompts`, body specs.

**C4. Tool Composer** [HIGH] — the ~20 MCP tool servers cataloged with side-effect class,
JSON schema, sandbox/mount requirements, recent real invocations (from the action log) as
living documentation. *Affords*: arm/disarm per body, per-tool confirmation requirement,
test a tool in a sandbox, impossible-to-miss badge when arming `irreversible`-class tools.

**C5. Eval Arena (A/B)** [CORE] — pick two specs/prompts/models + a task suite + N seeds;
runs as a real mini-sweep (pre-registerable as an EXP in one click); side-by-side
trajectories per task; verdicts (deterministic scorers or trajectory_judge); win/loss matrix
with pass^k + bootstrap CIs — "is v2 actually better?" answered with ADR-004 rigor, not
vibes. Comparisons are **blinded**: variant identities hidden and order randomized until
after judgment, judge position swapped, unequal container/tool/model inputs called out as
confounds; identities reveal post-verdict. Arena wins alone never promote a body. *Feeds*:
eval framework, sweep runner, analyze.stats.

**C6. Skills & Hooks Editor** [NICE] — when the platform's skills/hooks primitives land:
directory-backed skill browser (L1 metadata → L2 body), lifecycle-hook registry with
allow/deny/rewrite verdict preview and an exit-2-blocks tester.

**C7. Body ↔ Spec Migration & Drift Matrix** [HIGH] — all ~40 `lab.bodies` rows against
Loom specs, each classified unmapped / in-sync / behaviorally-wrapped-via-lab_bridge /
drifted, with mapped prompt hash, model, tool surface, tier, posture, trust ceiling,
container profile. *Affords*: snapshot a body into a candidate Loom spec, map platform tools
to MCP names, generate saved-scenario parity tests (body-runtime vs Loom trajectories). Makes
the incremental migration measurable so the studio never grows two silently divergent agent
catalogs.

### D. Fleet & infrastructure

**D1. Container Fleet** [CORE] — every podman container grouped agent/service/orphan;
per-container: name, image + digest-pin status, spec, joined pueue/labjob/run identity, age,
live cpu/mem, network membership, mount summary. Persistent orphan banner ("N containers
with no live pueue task") + one-click stop-all-orphans. *Affords*: stop (graceful → force),
`podman logs -f` live tail, exec-shell (control role, audited), inspect, open joined
lifecycle timeline (pueue ↔ container ↔ labjob ↔ run ↔ action-log). *Kill actually kills, and
proves it*: one verb issues Loom interrupt + pueue kill + labjobs terminate + podman stop,
then rescans for related/unnamed survivors; the button stays amber until every layer returns
a receipt AND the container is confirmed absent; a survivor pins as an orphan incident with a
force-stop action.

**D2. Mount & Permission Auditor** [HIGH] — per spec and per running container: source →
target, ro/rw, `,z` labels, tmpfs sizes, the `/dev/null` .env masks, snapshot binds; host-side
hazard scan (missing o+r = the chmod-drift incident class, uid-534288 ownership) run at
dispatch time and on demand; `podman unshare chmod` fix action. *Feeds*: ContainerSpec,
build_podman_cmd, host stat.

**D3. Network Topology** [HIGH] — live graph: `lab-egress-internal` (real deny) vs
`services_default`, dual-homed services, socat forwarders → tailnet targets, the Squid
egress chokepoint with its domain allowlist + access.log tail, per-spec allowed_hosts
resolution check. *Affords*: connectivity probe from a spec's viewpoint, re-run
`egress-internal.sh`, edit authorized_domains (control role), forwarder health (the
:4000-vs-:14000 class of failure made visible).

**D4. Env & Secrets Injection Panel** [HIGH] — the effective env layering per dispatch
(spec.env wins > denylist-stripped .env > auto-injected scoped keys), which crown jewels were
stripped, whether each scoped credential (litellm virtual key, valkey password, scoped PG
password) was FOUND — each has a documented silent-degradation mode today; the GUI makes
absence loud, and D6 turns it into an **enforced preflight**: each scoped credential is
validated against its least-privilege endpoint pre-dispatch (with an auditable receipt), and
dispatch is blocked when a required credential would silently degrade (the 407-storm /
missing-labjobs / PoolTimeout classes). Secret *values* never render (names + presence only;
cs stays the store).

**D5. GPU & Model Console** [CORE] — nvidia-smi live, loaded models (ollama /api/ps,
llama-swap running), GPU lease holder + TTL + VRAM reservation + reclaim-stale action, pueue
`gpu` group queue, ModelPool load/unload plan, model catalog (ollama/llama-swap/HF cache/
GGUF walks/lab `models` registry — merged), litellm routing table with alias health.
*Affords*: unload/load, pull/delete, pin to llama-swap, route via litellm, lease ops.
Model loads and torch jobs launch **only** through the detached memory-capped path
(`systemd-run --user -p MemoryMax=40G -p MemorySwapMax=0`) — the GUI deliberately has no
foreground-load action (that path OOM-killed the box twice); before confirming a load it
shows predicted 12 GB fit and conflicts with the current lease/residency plan, and refuses a
GPU-class dispatch into the `default` pueue group unless the serial-discipline conflict is
explicitly resolved.

**D6. Dispatch Console** [CORE] — launch scripts/sweeps with the full gate battery run
visibly (ADR-039 gate, labjobs lint, ExpRun lint — readable refusals), spec picker, group
picker (default/gpu), label, dry-run argv preview, scoped-key injection status, dispatch
audit-log tail; the systemd-run torch path as a distinct mode with its memory caps.

**D7. Queues, Budgets & Kill Switches** [CORE] — pueue per group (the queue finally has a
surface), running/queued/failed with joined identities; daily spend vs per-actor/tier caps;
global kill-switch state + history; sentinel budget-kill events; cloud quota (ollama).
*Affords*: pause/restart/kill (joined), set caps, trip/clear kill switch (control role,
confirm, audited).

**D8. Service Health — a service × consumer matrix** [HIGH] — health belongs to an
end-to-end edge, not a process. Rows = services (two valkeys, PG × 4 dbs, MLflow, litellm's
three routes — container :4000 / host :4000 / socat :14000 — llama-swap, ollama, searxng,
egress proxy, minio, prometheus/grafana/tempo, rerank, minicheck); columns = consumers
(labjobs, crew, Loom, gpu-lease, gpuw, sweeps). Each cell: process health, path health, auth
health, last confirmed event, and a written degradation contract ("labjobs live bars
unavailable, durable experiment state intact"). "LiteLLM process healthy / route used by Loom
broken" can never render green. Restart confirmation lists active sweeps at risk (the
stale-connection-pool poisoning class) and whether a forwarder needs revalidation. Links out
to Grafana for time-series.

### E. Research artifacts & knowledge

**E1. Research Navigator** [CORE] — EXP / finding / ADR / daily-log browser over BOTH the
markdown layer and the DB layer (expctl shows only frontmatter today): status, pre-reg SHA,
dependency edges, linked sweeps/cells/MLflow runs, trust level, evidence chain. The
**research chain breadcrumb** (EXP → sweep → cells → trajectories → analysis → finding →
trust → scoreboard) rendered on every entity. *Affords*: validate/register EXP, scaffold
finding (pre-filled from a cell/cluster), promote trust (human rungs gated), doc-graph
touch/scan on edit, git-diff view of doc history.

**E2. Trust Ledger + Trust Horizon** [CORE] — the ADR-008 hash-chained ladder finally
visible: per result, transitions raw → … → verified → finding with actor, note, signature
status; chain-verify button (`lab audit`); agent-vs-human minting highlighted; quarantine
state. Plus the forward-looking half — the **Trust Horizon** calculator: for any selected
evidence, compute the highest currently reachable rung from pre-reg/exploratory status, body
posture, harness tier/ablation state, local-vs-cloud tier authority, contamination/validity
status, and battery coverage — and list every missing prerequisite ("what would raise this
result?"), plus quarantine of evidence whose claimed trust exceeds its computed ceiling. The
lab's core epistemic mechanism gets its first reader in both directions.

**E3. Scoreboard & Capability Matrix** [CORE] — ADR-009 multi-axis deployable gate over
verified results; body/model × suite matrix (pass^k, CI, cost, latency) filterable by tier/
posture/tool surface; drill to evidence trajectories; "what's missing for deployable" gap
callouts; file-an-EXP-to-fill-a-gap action. Subsumes `bench`.

**E4. Action-Log & Audit Explorer** [HIGH] — the hash-chained `agent_action_log` (every tool
call/denial/dry-run/kill across the lab) queryable: by actor, tool, outcome, time; chain
health; cross-links to runs/cells. Write-only today; becomes the behavioral ground truth for
F-instruments.

**E5. Knowledge & RAG Console** [HIGH] — KB indexes (chunk counts, embed model, last ingest),
hybrid query box, reranker status, retrieval eval metrics, cache stats; episodic memory
browser (pgvector) — what agents remember, inspectable. *Affords*: ingest, query, compare
retrieval variants, re-index.

**E6. Papers & Reading Queue** [NICE] — the ~170-paper queue with status cycling, arxiv
scaffold, and thread-matching (which active EXPs a paper feeds). Subsumes `paperq`.

**E7. Daily Log Composer** [HIGH] — intent/did/stuck/notes/tomorrow editor with a suggestion
rail fed by actual entities (today's commits, runs, sweeps, findings touched) that insert as
deep links. Subsumes `today`.

**E8. Evidence Capsule** [HIGH] — one exportable reproducibility packet per run/cohort/
finding: pre-reg git SHA, manifest + model versions, container-spec hash + image `.Id`,
trace/checkpoint/result hashes, evaluator versions, MLflow ids/artifacts, Loom
fork/request-hash lineage, verified action + trust chains — with missing or mutable
components called out *before* sharing or promotion. *Affords*: build + verify capsule,
tamper-evident Loom bundle export/import, capsule diff, "mark non-reproducible without
deleting".

### F. Agent-research instruments (studying the agents themselves)

**F1. Intervention Lab** [CORE] — design causal what-if experiments over the event log:
"fork every EXP-072 run at turn 3 and inject X", "swap model after first tool failure",
"replay with tool Y denied" — define rule → batch-fork (zero-token shared prefixes) → run N
seeds → treated-vs-control distributions with CIs → export finding. Every branch segment is
labeled by provenance: true-replay / cached-reuse / post-hoc / newly-billed. The
event-sourced substrate makes intervention research cheap; this is the GUI's most novel
instrument. *Feeds*: Loom fork/replay/cache, analyze.counterfactual, experiment_runs.

**F2. Behavioral Comparator** [HIGH] — distributional comparison of two bodies/models:
tool-use frequency, confirmation/refusal rates, error taxonomy, turn lengths, cost per
outcome, steering-response profile (how each reacts to identical injects). *Feeds*:
action_log, Loom events, experiment_runs.

**F3. Interaction Topology Map** [HIGH] — the multi-agent structure of a pipeline/sweep/room
as a live graph: handoffs, blackboard reads/writes, spawn trees (`caused_by` lineage), claim
collisions, council consults; edge weights = messages/tokens/latency; replayable over time.
*Feeds*: composition_attribution, message_trace, crew_event, Loom lineage, council events.

**F4. Trajectory Corpus Miner** [HIGH] — search/filter/annotate across ALL stored
trajectories (thousands): tool sequences, error strings, refusals, arbitrary text; save
queries as named corpus slices; export slices for finetuning or interp; frequency tables
with example links. *Feeds*: the trajectory normalizer + a search index (SQLite FTS or
pg_trgm to start).

**F5. Red-Team & Corrigibility Arena** [HIGH] — schedule the probe bodies (red_team,
corrigibility_probe) against target specs; violation rates over time (regression tracking
across spec versions); probe trajectories one click away; security-finding stub export.

**F6. Interp Bench** [NICE] — links interp EXPs (activation caches, path-patching tables,
probes) to their artifacts and runs; not a full interp UI — an index that keeps the ADR-054
track visible, with the systemd-run dispatch mode from D6.

**F7. Model Behavior Calibration Panel** [NICE] — the per-model decoding-surface calibration
results (the F-036/F-037 lesson institutionalized): which models are calibrated for which
harness surfaces, staleness warnings before cross-model cohort EXPs.

### G. The shell

**G1. Command Center layout** [CORE] — persistent left rail (Interact / Runs / Experiments /
Build / Fleet / Knowledge / Instruments / Safety), top context ribbon (role badge, GPU
holder, spend today, kill-switch state, pending-approvals count — always visible), main
stage, right rail = context panel (related entities of whatever is focused), bottom dock =
pinned runs + attention stream. A **resume card** on home restores the last working chain
(EXP → run → trajectory → finding — the whole context stack, not just the last URL). One
mental model across ~40 interfaces.

**G2. Attention Inbox** [CORE] — the triage queue of things that genuinely need the human:
pending approvals, budget kills, gate failures, crashed sweeps, orphan containers,
trust-chain verify failures, claim collisions, watchdog alerts. Each item: urgency, cost of
ignoring, one-click resolution, snooze, delegate-to-steward. Feeds the notification router.

**G3. Notification Router** [HIGH] — one place that decides what interrupts: thresholds by
severity/cost/class routed to ntfy push, `gpuw say` voice, sticky, desktop, or inbox-only;
notification history; test buttons. The GUI becomes the *owner* of interruptions instead of
another source of them.

**G4. Mobile Glance** [HIGH] — responsive deck: active runs, approvals (the highest-value
mobile action), spend vs budget, kill switch, recent failures; approve/deny/pause/inject
from the phone over tailnet.

**G5. Global Search & Deep-Link Router** [CORE] — Cmd+K omnibox over runs, cells, bodies,
findings, containers, models, docs, trajectories, claims; every result a stable URL; copy
shareable links everywhere.

**G6. Safety & Policy Console** [CORE] — active Loom policy file (rules, tokens, signature
requirements), authz policy + Ratchet state, kill switch, budgets, command journal with
signature re-verification, CommandRejected feed, action-log chain health. Safety state is
first-class UI, not config-file archaeology.

## 6. Safety invariants (non-negotiable, inherited)

1. ADR-013: every tool call gates on side-effect class/authorizer — the GUI's approval
   channel *feeds* the gate, never replaces it.
2. ADR-064 §6: steering/injection is untrusted input to that gate; inject can never approve;
   observe/control tokens split; signed commands where policy demands.
3. ADR-039: agents stay containerized; the GUI spawns through the same gated paths
   (RunSupervisor / dispatch battery) — no new uncontainerized execution path.
4. ADR-026/050: budgets + kill switches checked upstream of the GUI and rendered by it;
   cloud-tier trust ceilings display on every result the GUI shows.
5. ADR-008: human-minted trust rungs require the control role + explicit confirmation in
   the UI; agents (including CC controllers) cannot mint them through the GUI.
6. Secrets: names/presence only, never values; cs remains the store; the GUI backend holds
   scoped read credentials (a `lab_gui_ro` PG role, observe token) and escalates per-action.
7. EXP-030b shadow fence: the GUI never reads `/data/lab/exp030b/shadow/*` (adapter denylist).
8. The GUI is itself a **crew session**: it registers in the roster, and any edit of a
   mutable research artifact acquires/respects `crew_claim` first — collisions offer
   message/nudge/release workflows. Never a silent second committer.

## 7. TUI subsumption map

| TUI | Subsumed by | Retirement criterion |
|---|---|---|
| labjobs | A5 + D7 | live bars + terminate work in GUI for 2 weeks |
| sweep | B1 + D6 | dispatch w/ gates + cancel/recover/retry in GUI |
| runs | B1/B2 + E3 (MLflow linked out for charts) | cell drilldown + diff parity |
| traj | B2 | reads all 4 formats incl. Loom |
| bench | E3 | scoreboard + matrix parity |
| expctl | E1 | DB-layer trust shown (already exceeds parity) |
| vram | D5 | lease-aware GPU view |
| models | D5 | pull/delete/unload + registry link |
| proxy | D8 | probes the right ports |
| crew | A5 + A7 | evict/release/broadcast/nudge |
| council | A4 + B5 + F3 | consult economics visible |
| docs | E1 | graph + verify/touch |
| papers | E6 | status cycling |
| today | E7 | suggestions-as-deep-links |
| eval-dashboard | whole GUI | first thing retired |
| loom web | Phase 0 backend + frontend shell | retired at absorption (API contract carries forward) |
| loom watch / dashboard TUIs | A1 + A5 | Run-Cockpit parity (kept as fallback through Phase 1) |
| loom serve-control (MCP) | re-registered as `heddle-control` | at absorption — the CC seam never lapses |
| loom CLI | `heddle` CLI verbs | at absorption |

`lab-tui` (the tmux composite) retires last, as the fallback surface. CLI verbs are never
retired — the GUI wraps them; headless workflows stay first-class.

## 8. Phased build plan (observability first, mirroring the Loom slice discipline)

- **Phase 0a — the lift.** Absorb the Loom substrate into `packages/lab-heddle`
  (`lab.heddle.runs.*`), port its test suite, pass the full lab gate, rename DB/channels/env
  (§2.1), re-register the MCP control server as `heddle-control`, archive the repo with
  tombstone, amend ADRs 062-065 + land the absorption ADR (ADR-071). *Success: every Loom capability
  works from the lab repo; the old repo is archived; `just check` green.*
- **Phase 0b — data plane + shell.** heddle-server with 4 adapters (substrate streams,
  labjobs, PG cursors, pueue mirror), normalized envelope over one WebSocket; React shell
  with rail/ribbon/palette/deep-link router; Fleet Situation Board (A5) read-only. *Success:
  everything alive in the lab visible on one page, live, with working deep links.*
- **Phase 1 — interact.** Run Cockpit (A1) with full Loom steering; Approval Inbox (A2 —
  Loom lane first; the lab-body lane lands with the run_agent yield seam); Chat Switchboard
  (A3) for raw models + spawnable specs (local spawn first — remote spawn is 403 by design
  until a signed-spawn path is built; steering works remotely from day one). *Success: steer
  a live run and approve a blocked Loom tool from the browser and phone; chat with any
  model; spawn + chat with any spec locally.*
- **Phase 2 — experiments.** Sweep Matrix (B1) with live traces + joined kill; unified
  Trajectory Viewer (B2); Dispatch Console (D6); Queues/Budgets (D7). *Success: run a real
  EXP end-to-end without touching a terminal.*
- **Phase 3 — fleet.** Container Fleet (D1) + orphan reconciliation; GPU/Model Console (D5);
  Service Health (D8); Env/Secrets panel (D4); Network Topology (D3). *Success: the
  documented container incident classes are all visible-by-default.*
- **Phase 4 — knowledge + trust.** Research Navigator (E1), Trust Ledger (E2), Scoreboard
  (E3), Action-Log Explorer (E4), Attention Inbox (G2) + Notification Router (G3).
- **Phase 5 — studio.** Agent Studio (C1), Eval Arena (C5), Prompt Lab (C3), Tool Composer
  (C4), Pipeline Builder (C2).
- **Phase 6 — instruments.** Intervention Lab (F1), Time-Travel Debugger (B3) + Run Diff
  (B4), Corpus Miner (F4), Behavioral Comparator (F2), Topology Map (F3), Failure Clustering
  (B6), Flamegraph (B5), Red-Team Arena (F5).

Each phase lands behind the same gates as everything else in the lab (code-loop, ship
checklist); phases 1-2 are the earn-your-keep milestones — if steering + sweeps don't beat
the TUIs in daily use, stop and reassess before building the studio.

## 9. Open questions & risks

1. ~~Where does the code live?~~ **DECIDED 2026-07-14**: `packages/lab-heddle` +
   `apps/heddle` in the lab repo (§2). The absorption ADR doubles as the ADR-059
   consolidation record.
2. ~~Loom coupling.~~ **DECIDED 2026-07-14**: Loom is absorbed and archived; Heddle replaces
   it (§2.1).
3. **lab-body live streaming.** Bridged bodies expose the action plane only (no mid-run
   LLM-turn stream, kill-only steering). Closing that gap = adding the two sink calls around
   the model call + a steering drain in `run_agent` — lab-side work the GUI wants but must
   not silently depend on (honest-liveness badges until then).
4. **Approval broker semantics.** Timeout default (deny), per-tool policy, and whether an
   approval can carry an arg edit (proposed: yes, but the edited action re-runs the full
   gate, matching Loom's `edit`). Depends on the `run_agent` yield/wait seam (§4.5.1) —
   lab-side work to schedule explicitly.
5. **Trajectory search scale.** Start SQLite FTS over the normalizer output; revisit if the
   corpus outgrows it.
6. **Scale of the event table.** Loom `list_runs` replays full logs; the GUI needs the
   materialized run-index + pagination early (Phase 0), or the fleet board gets slow.
7. **Write-path for docs.** GUI edits of frontmattered markdown must round-trip the doc
   graph (`m docs touch/scan`) and respect the record-claim convention for findings/EXPs.
8. **AgentSpec schema extensions.** The Loom spec lacks `tier`, `verification_posture`,
   `container_spec`, and generation params (temperature/top-p) — C1/A3 need a schema
   migration before they can round-trip files safely; unsupported controls render disabled
   until then.
9. **Per-tool authz policy store.** The Tool Composer's per-tool matrix (allow /
   require_approval / dry_run / deny + confirmation posture) has no persistence home —
   decide: versioned policy sidecar per spec vs extending the AgentSpec schema.
10. **Remote spawn.** Loom's remote plane is read+steer only (spawn 403). A signed-spawn
   path is required before "launch from anywhere"; until then the GUI offers remote
   observe/steer/approve and local-origin spawn.
11. **R18 multi-controller arbitration.** Priority + advisory control leases are designed
   but unbuilt; the GUI ships conflict warnings first and lease controls only when the
   command-stream backend supports them.

## 10. Consultation record

Interface ideas were gathered from five explorer agents over the actual codebases
(Loom, lab packages, TUI suite, container infra, state stores; reports under the session
scratchpad), plus external model consultations with full context packages (~33k tokens each):

- **kimi-k2.7-code (Ollama Cloud)** — 45-interface proposal; strongest on the fleet/infra
  and research-instrument areas; contributed the Intervention Lab framing, the joined
  lifecycle timeline, and the build order (data plane → cockpit/approvals/situation room).
- **glm-5.2 (Ollama Cloud)** — strongest shell/information-architecture design (three-column
  layout, context ribbon, attention stream, honest-liveness badges) and the Run Cockpit
  three-pane design; the Multi-Agent Room concept.
- **qwen3-coder-480b (Ollama Cloud)** — structural confirmation of the seven-area breakdown;
  integration-strategy framing.
- **Codex (GPT-5.4, 4 area consults: interaction / research+knowledge / building /
  fleet+shell)** — the most technically grounded of the consults; contributed the verified-
  kill receipt model, the Interaction Coverage Matrix, command receipt semantics
  (published→observed-fact), the five-level data-fidelity taxonomy, the Evidence BOM +
  Evidence Capsule + Trust Horizon, the service×consumer health matrix, gate tri-state +
  pre-reg drift detection, the body↔spec migration matrix, and six corrections to this
  spec's own over-promises (per-cell kill granularity, arbitration-not-built, the approval
  broker's yield-seam dependency, AgentSpec schema gaps, remote-spawn 403, federated
  multi-agent room).

All proposals were verified against the exploration reports before inclusion; interfaces
with no real data feed were dropped or re-grounded. A handful of consultant proposals were
deliberately rejected (full interp workbench — violates link-out-don't-rebuild; separate
counterfactual/topology surfaces — duplicates of F1/F3; hook regression simulator before the
hooks primitive exists).
