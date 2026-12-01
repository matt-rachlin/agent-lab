---
doc_id: design-heddle-2026-07-14
title: 'Heddle design — Loom absorption + unified GUI, Phases 0-1 engineering design'
zone: lab
kind: plan
status: active
owner: m
created: '2026-07-14'
last_updated: '2026-07-14'
last_verified: '2026-07-14'
tags: [lab, gui, heddle, loom, design, platform, control-plane]
depends_on:
- kind: doc
  target: spec-unified-lab-gui-2026-07-14
- kind: doc
  target: adr-062-loom-event-sourced-backbone
- kind: doc
  target: adr-064-loom-control-plane-protocol
- kind: doc
  target: adr-017-workspace-package-boundaries
---

# Heddle design — absorption + Phases 0-1

Engineering design for the spec (`spec-unified-lab-gui-2026-07-14`). Covers: code layout,
the Loom lift (Phase 0a), the backend service and frontend (Phase 0b), and the interaction
phase (Phase 1: Run Cockpit, Approval Inbox, Chat Switchboard). Later phases get their own
design docs as they approach.

## 1. Code layout

```
packages/lab-heddle/                       # 14th uv workspace member
  src/lab/heddle/                          # PEP 420, import as lab.heddle.*
    runs/                                  # ← the absorbed Loom substrate (§2)
      events.py store.py bus.py commands.py worker.py steering in commands.py,
      projections (store.py), registry.py spec_store.py supervisor.py policy.py
      signing.py remote.py command_journal.py audit.py diff.py fork.py query.py
      stats.py compaction.py liveness.py sentinel.py alerts.py bundle.py
      artifacts.py container.py eval.py pipeline.py pipeline_run.py pipelines/
      skills.py hooks.py hook_scripts/ mcp_host.py lab_bridge.py scaffold.py
    server/                                # the GUI backend (§4)
      app.py            # FastAPI factory + lifespan (adapters start/stop)
      envelope.py       # HeddleEvent + fidelity/freshness enums
      topics.py         # topic registry + subscription manager
      ws.py             # WebSocket endpoint + per-client fanout/coalescing
      adapters/         # one module per source (§4.2)
      actions/          # gated write-path wrappers (§4.4)
      approvals.py      # broker server side (§6)
      indexer.py        # materialized run/fleet index (§4.3)
      trajectories.py   # normalizer over the 4 trajectory formats (Phase 2 stub)
      auth.py           # roles, tokens, mTLS glue (§7)
      static.py         # serves apps/heddle build output
    control_server.py   # MCP surface, re-registered as `heddle-control`
    cli.py              # `heddle` typer entry (absorbed loom CLI + `heddle serve`)
    tui.py dashboard.py # kept through Phase 1 as fallback, then retired
  tests/                # ported loom suite (733 tests) + server tests
apps/heddle/                               # React frontend (Vite; scaffolded from
  src/ …                                   #  ~/templates/react-app via copier)
  dist/                                    # built bundle, served by heddle-server
```

Decisions:
- **D1 — one package, two subpackages.** `runs/` (substrate) and `server/` (GUI backend)
  stay in one workspace member. The DAG cost of splitting isn't paid until something below
  the top of the DAG needs to import the substrate; today nothing does (the lab side keeps
  emitting through `set_action_sink`, never importing heddle).
- **D2 — DAG position: top.** `lab-heddle` imports lab-core, lab-platform, lab-crew,
  lab-observability, lab-sweep (analyze reads), lab-eval (scorer metadata). Nothing imports
  `lab.heddle` (import-linter contract added). lab-cli does NOT grow a `lab heddle` subapp —
  `heddle` is a standalone entry point (the crew precedent).
- **D3 — new-package registration** (known gotcha): root `pyproject.toml` deps + uv.sources,
  `mypy_path`, pyright `extraPaths` — all three or the type gates false-fail.
- **D4 — heddle-server is a trusted host service, not an agent.** No model gets a tool
  surface through it, so ADR-039 does not apply; it runs like mlflow: a systemd user unit
  (`heddle.service`), host-side, unsandboxed, with scoped credentials (§7).

## 2. Phase 0a — the lift, module by module

Mechanical rename `loom.* → lab.heddle.runs.*` with these deliberate deltas:

| Loom module | Disposition |
|---|---|
| `events store bus commands worker registry spec_store supervisor policy signing remote command_journal audit diff fork query stats compaction liveness bundle artifacts container eval pipeline pipeline_run pipelines skills hooks mcp_host scaffold` | move verbatim (imports + env prefix only) |
| `web.py` | **split**: JSON/SSE API routes → `server/` (they seed the §4.5 REST table); the inline `DASHBOARD_HTML` page is deleted (frontend replaces it) |
| `tui.py`, `dashboard.py` | move, kept as `heddle watch` / `heddle top` fallbacks through Phase 1 |
| `cli.py`, `agent_cli.py`, `bridge_cli.py` | merge into `lab.heddle.cli` (`heddle` entry point; verbs unchanged, plus `heddle serve`) |
| `control_server.py` | move up to `lab.heddle.control_server`; re-register with Claude Code as **heddle-control** |
| `lab_bridge.py` | move; drop the "lab never imports loom" indirection *comment* but keep the sink seam mechanics unchanged (audit-commit-then-emit) |
| `job.py` (labjobs shim) | **delete** — in-tree we import `lab.platform.labjobs.Job` directly |
| `sentinel.py`, `alerts.py` | move; alerts keep routing to gpuw say / notify-send / labjobs, later also into the G2 attention inbox |
| `metrics.py` | move; exporter keeps port :9179 |

Renames applied atomically in the lift commit:
- Env: `LOOM_PG_DSN→HEDDLE_PG_DSN`, `LOOM_REDIS_URL→HEDDLE_REDIS_URL`,
  `LOOM_LITELLM_URL→HEDDLE_LITELLM_URL`, `LOOM_POLICY_FILE→HEDDLE_POLICY_FILE`,
  `LOOM_OBSERVE_TOKEN/CONTROL_TOKEN→HEDDLE_*`, `LOOM_AGENTS_PATH→HEDDLE_AGENTS_PATH`,
  `LOOM_ARTIFACT_ROOT→HEDDLE_ARTIFACT_ROOT`, `LOOM_CONFIG_DIR→HEDDLE_CONFIG_DIR`.
  Settings read through `lab.core.settings` additions, `.env` updated.
- Valkey: `loom:events:<run_id>→heddle:events:<run_id>`, `loom:commands:<run_id>→
  heddle:commands:<run_id>`. All producers/consumers are in this commit; no dual-read window.
- Postgres: `ALTER DATABASE loom RENAME TO heddle` (consumers stopped for the minute).
  History replays unchanged.
- Config/output dirs: `~/.config/loom→~/.config/heddle`, `~/outputs/loom→~/outputs/heddle`
  (move + back-compat symlinks).
- **Worker LLM client stays as-is in 0a** (litellm proxy direct). Flagged follow-up (D5,
  Phase 2): route worker model calls through the audited `lab_chat_completion` chokepoint so
  heddle runs get real spend/tier accounting — this also delivers spec §4.5.5 (real token
  accounting) for substrate runs.
- mypy: loom is `--strict`; the lab gate runs mypy+pyright with repo config. Keep strictness
  via per-package overrides rather than diluting.

Archive step (after gates green + MCP re-registered + one live steer smoke):
`~/code/experimental/loom → ~/code/_archive/loom-2026-07-NN/` + tombstone README; repoint
memory notes and doc references; ADR amendments (062-065) + the absorption ADR land in the
same series of commits.

## 3. ADR + migration artifacts

- **ADR-071 (new): "Heddle absorbs Loom; the unified GUI is the lab's operator surface."**
  Records: absorption + archival, code home, name retirement, ADR-059 consolidation
  satisfaction, the D1-D5 decisions above.
- **Amendments** to ADR-062/063/064/065: one paragraph each — home/import path/surface names.
- **Migration 021** (`lab` db): `approval_requests` table (§6).
- No schema change to db `heddle` beyond the rename.

## 4. heddle-server (Phase 0b)

### 4.1 Envelope

```python
class HeddleEvent(BaseModel, frozen=True):
    id: str                      # ULID (source-native id where one exists)
    source: Source               # runs|labjobs|crew|council|pueue|podman|files|mlflow|spend|gpu
    entity: str                  # canonical ref: "run:01H…", "job:pueue:42", "exp:EXP-072",
                                 # "container:lab-pueue-42", "session:crew:opal-walrus"
    seq: int | None              # per-entity ordering where the source provides it
    type: str                    # namespaced: "runs.ToolRequested", "labjobs.bar.update", …
    ts: AwareDatetime
    caused_by: str | None
    fidelity: Fidelity           # live-exact | live-estimated | live-action-only | post-hoc
    payload: dict[str, Any]
```

Substrate events pass through 1:1 (their Event fields map directly). Other sources are
adapted; the adapter is responsible for stamping `fidelity` honestly.

### 4.2 Adapters (Phase 0b set)

Common protocol: `async def snapshot(topic) -> State`, `async def stream() ->
AsyncIterator[HeddleEvent]`, plus a `freshness()` report (`live|durable-only|stale|
unreachable|unknown` + age) the status frame carries. Each adapter degrades independently.

1. **runs** — in-process imports of `lab.heddle.runs` (store replay, incremental
   `apply_event` projections) + `XREAD BLOCK` on `heddle:events:*` via a key-scan
   subscription refresh; feeds `run:<id>` topics and the indexer.
2. **labjobs** — state keys snapshot + `labjobs:events` pub/sub (both valkeys; host first).
3. **crew** — PG `crew_session/claim/message` snapshot + `crew:events` pub/sub.
4. **pueue** — the `lab_pueue_mirror` labjobs keys (no socket dependency); task↔container
   join via the `lab-pueue-<id>` convention.
5. **pg-cursors** — bigserial cursor polling (2-5 s) of `agent_action_log`,
   `trust_transitions`, `experiment_runs`, `actor_spend`; emits deltas as events.
6. **podman** — `podman ps/stats --format json` poll (5 s) + `podman events` stream;
   orphan detection = ps set minus pueue-running set.
7. **files** — watchfiles on `analysis/EXP-*/trace-*.jsonl` (per-cell live progress) and
   docs frontmatter dirs. (EXP-030b fence: `/data/lab/exp030b/shadow/**` is denylisted at
   the adapter root.)

Deferred to their phases: mlflow (REST detail on demand), council, gpu (nvidia-smi +
lease key), spend rollups.

### 4.3 Indexer

Materialized fleet/run index (in-memory + periodic PG snapshot in db `heddle`): one row per
entity with status, attention flags, last_seq, token/cost tallies. Built by folding adapter
events; serves `/api/fleet` and the `fleet` topic push — this is the aggregate API the
substrate lacked, and what keeps `list_runs`-style full-log replays off the hot path.

### 4.4 Actions (write paths)

`server/actions/` wraps exactly the §4.2-spec table: `steer.py` (publish Command →
`heddle:commands:<run_id>`; render published→observed-fact by matching command id in the
event stream), `spawn.py` (RunSupervisor), `dispatch.py` (lab.platform.dispatch battery),
`kill.py` (the verified kill: interrupt + pueue kill + labjobs terminate + podman stop +
survivor rescan, per-layer receipts), `control.py` (kill switch/budgets), `crewops.py`,
`models.py` (ollama/llama-swap/litellm, lease verbs from `lab.core.gpu_lease`). Every action
logs an audit record (the substrate journal for commands; `record_action` where the lab
plane is touched; a heddle action log table is NOT added — existing audit paths suffice).

### 4.5 API (Phase 0b-1 routes)

WS: `GET /ws` — frames: client `{op:"sub"|"unsub", topic}`; server `{op:"snapshot", topic,
state}`, `{op:"event", topic, events:[HeddleEvent,…]}` (batched, ≤30 fps/topic, tiered
backpressure: lossless text / lossy ephemera), `{op:"status", sources:{name:freshness}}`
every 5 s. Topics: `fleet`, `run:<id>`, `exp:<slug>`, `approvals`, `containers`, `infra`.

REST (carrying the loom-web contract forward): `GET /api/fleet`, `GET /api/runs`,
`GET /api/runs/{id}` (projection + aggregates), `GET /api/runs/{id}/events?since_seq`,
`GET /api/runs/{id}/stream` (SSE fallback), `POST /api/runs` (spawn; loopback/control),
`POST /api/runs/{id}/steer`, `GET /api/agents`, `GET|POST /api/approvals(/{id}/resolve)`,
`GET /api/exps(/{slug})`, `GET /api/containers`, `POST /api/containers/{name}/stop`,
`GET /api/search?q=`, `GET /healthz`.

## 5. Frontend (apps/heddle)

Vite + React + TS + Tailwind; TanStack Router (URL = entity model) + Query (REST) + a thin
WS store (per-topic ring buffers, coalesced setState ≤30 fps — the substrate-TUI discipline
ported to the browser); virtualized lists for event logs. Built bundle served by
heddle-server; `just heddle-dev` runs Vite with proxy.

Phase 0b screens: shell (left rail, context ribbon with role/GPU/spend/kill-switch/approvals
count, Cmd+K palette, deep-link router) + Fleet Situation Board (read-only) + service-status
strip. Phase 1 screens: Run Cockpit (header / causal timeline / conversation panes, steering
verbs with published→observed rendering, fidelity badges), Approval Inbox, Chat Switchboard
(model picker with tier badges, params panel, dual-model compare; conversations recorded as
substrate runs). Shared components: FidelityBadge, FreshnessDot, EntityLink (nullable
composite refs), CommandReceipt, ConfirmationBanner.

## 6. Approval broker (Phase 1, the genuinely new capability)

Finding from this design pass: **`run_agent` already has the yield point** — the `approver`
callback blocks `_execute_tool` synchronously. What's missing is a broker implementation and
a durable request/resolution record. Design:

- **Migration 021** (`lab` db): `approval_requests(id bigserial, created_at, actor, run_ref,
  tool, args jsonb, side_effect, context jsonb, status pending|approved|denied|timeout,
  resolved_at, resolved_by, note, resolution_source)` — append-only-ish (status transitions
  logged in the row; the authoritative audit stays `agent_action_log` via `record_action`).
- **`lab.platform.approvals.BrokerApprover`** (lab-platform, importable inside containers):
  on require_approval → INSERT pending row (scoped PG role gets INSERT/SELECT/UPDATE on this
  table only) → publish `heddle:approvals` event (lab-valkey; fail-soft) → block on the row
  with poll + `BRPOP heddle:approval:{id}` fast-path → timeout N s (spec-configurable,
  default **deny**, recorded as `timeout` resolution). The decision then flows through the
  existing `record_action` call in `_execute_tool` — ADR-013 gate untouched, downstream.
- **Server side**: `approvals.py` streams pending rows to the `approvals` topic; resolve
  endpoint requires control role; resolution row carries who/note. Arg-edit-on-approve is
  supported and re-runs the full gate (matches substrate `edit` semantics).
- **Wiring**: container specs opt in via `HEDDLE_APPROVALS=1` + broker as default approver
  in `run_agent` when the env is set (fail-closed to deny_approver when unset or unreachable
  — current behavior preserved exactly).
- The Loom lane needs none of this (ConfirmationRequested/Resolved already work); the inbox
  renders both lanes.
- Steering (pause/inject) for lab bodies remains out of scope — that needs a drain point in
  the loop, tracked as spec §9.3, not blocking approvals.

## 7. Auth & deployment

- Bind loopback + tailnet IP (never 0.0.0.0; `resolve_bind_host` carried over).
- Roles: observe (default for authenticated tailnet clients) / control (token; mTLS CN→role
  for remote per the absorbed `remote.py`; signed steer commands where policy requires —
  `require_signature` unchanged). Spawn stays loopback/control until a signed-spawn slice.
- Credentials held by the service: `HEDDLE_PG_DSN`, a **new read-only `lab_gui_ro` PG role**
  for lab-db reads (writes go through action wrappers with their own scoped paths),
  `LAB_VALKEY_PASSWORD_FILE`, litellm readonly key for model listings. Secret values never
  serialize into any frame.
- `heddle.service` systemd user unit (After=network + postgresql), `heddle serve` entry,
  port **:8180** (loom-web's :8178 stays free for the fallback during Phase 1).

## 8. Testing & gates

- Lift: the 733 ported tests must pass under the lab gate (`just check`) — this is the 0a
  exit criterion, plus one live smoke: spawn stub run → steer from `heddle watch` → verify
  facts in db `heddle` → MCP `heddle-control` list_runs from a CC session.
- Server: pytest (adapter contract tests with fake sources; WS fanout/backpressure;
  verified-kill receipt logic against a fake podman/pueue). Frontend: vitest for stores;
  one Playwright smoke (shell loads, fleet board renders a fake run, cockpit steers a stub
  run end-to-end against a test server).
- Phase exit = ship-checklist; no smoke-test substitutions on the real steer/approve paths.

## 9. Work breakdown (code-loop rounds; wall-clock items called out)

Phase 0a (lift): 1 round mechanical move+rename; 1-2 rounds gate-greening (mypy/pyright
interplay, 3-registration, import-linter contract); 1 round env/DB/channel rename + smoke;
archive + ADR/amendment authoring. Wall-clock: DB rename minutes; no GPU, no downloads.
Phase 0b: 1 round server skeleton (app/envelope/topics/ws/auth); 1 round per adapter (×7,
parallelizable across subagents with worktree isolation — single-committer discipline per
the house pattern); 1 round indexer; frontend scaffold + shell 1-2 rounds; fleet board 1
round. Phase 1: cockpit 2-3 rounds; broker (migration + BrokerApprover + server + inbox UI)
2 rounds; switchboard 1-2 rounds. Incompressible: none identified — no user decisions
pending beyond this design's approval, no model downloads, no GPU time.

## 10. Open items for this design

1. ~~ADR-070 numbering~~ RESOLVED: landed as ADR-071 (070 was taken by the single-vs-multi-agent-router ADR).
2. `lab_gui_ro` role grant list (SELECT on the read tables named in §4.2.5 + findings,
   models, agent_control; explicitly no secrets/trust-mint paths).
3. Whether `heddle watch`/`top` TUIs join `lab-tui` during the fallback window (lean: no —
   they're invoked ad hoc).
4. Frontend component library: Tailwind-only vs + shadcn/ui (lean: shadcn/ui, matches the
   react-app template).
5. AgentSpec schema extension (tier/posture/container_spec/gen-params — spec §9.8) is
   scheduled with C1 in Phase 5, not the lift.
