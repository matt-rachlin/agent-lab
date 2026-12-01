---
doc_id: diffusion-domain-survey-2026-07-15-heddle-map
title: 'Recon: Heddle GUI extension map'
zone: lab
kind: guide
status: active
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags:
- lab
- research
- survey
- diffusion
---

# Heddle GUI architecture map — for planning diffusion views (READ-ONLY survey)

**Date:** 2026-07-15 · **Status of Heddle:** hardening COMPLETE on `main` (794 tests green;
ruff/format/mypy/pyright/biome/tsc clean — see `docs/plans/heddle-hardening-2026-07-14.md`
header). Another session owns Heddle edits. This note maps the architecture so new
diffusion views can be *planned* without touching it.

Heddle is the lab's single unified web operator surface ("control room") at `:8180`,
built by absorbing the archived Loom event-sourced substrate into the 14th uv workspace
member (ADR-071). Backend lives at `packages/lab-heddle/`; frontend at `apps/heddle/`.

---

## 1. Backend framework + how routers/adapters register

- **Framework:** FastAPI + uvicorn, single app factory `build_app()` in
  `packages/lab-heddle/src/lab/heddle/server/app.py`. One `APIRouter` built by
  `build_router(substrate, hub, indexer)` in `server/rest.py` (~483 lines, **all 24
  REST routes on one router**, `/api/*`). Started by the `heddle serve` Typer CLI
  (`cli.py`), bind default `127.0.0.1:8180` (refuses `0.0.0.0`/`::`; loopback or explicit
  tailnet IP only), `proxy_headers=False` so the loopback control-guard can't be spoofed.

- **Two backend planes, cleanly split:**
  1. **Live event plane (WS):** a `Hub` fanned-out from a set of **source adapters**.
     Adapters are registered by *appending to a tuple* in `build_app()`:
     `RunsAdapter, LabjobsAdapter, CrewAdapter, PueueAdapter, PodmanAdapter,
     PgCursorsAdapter, FilesAdapter, ApprovalsAdapter` → `hub.add_adapter(a)`. Each
     adapter subclasses `PollingAdapter` (`adapters/base.py`): implement `name`,
     `interval_s`, and `poll() -> list[HeddleEvent]` (runs in a worker thread via
     `asyncio.to_thread`; freshness bookkeeping is inherited). Push sources override
     `start()`. Events carry a `Source` enum (`envelope.py`: runs/labjobs/crew/pueue/
     podman/pg/files/server), a `Fidelity`, and an `entity` string; `topics_for(event)`
     routes them to WS topics (`fleet` always, plus `run:<id>`, `exp:<slug>`, `infra`,
     `crew`, `approvals`).
  2. **REST read plane:** each route is a thin `@router.get`/`@router.post` that
     lazy-imports a **data-helper module** and returns its dict. The five helper modules
     are the real seam:
     - `labdata.py` — experiments/cells, trajectory, queue+spend, dispatch dry-run,
       container-specs (reads Postgres db `lab`).
     - `labops.py` — GPU console + model catalog, container detail/logs/stop, service
       health, network topology (nvidia-smi, podman, ollama/llama-swap/litellm).
     - `labknow.py` — findings, trust ledger, action log, scoreboard, attention.
     - `labstudio.py` — bodies, tools, prompts, pipelines.
     - `labinstr.py` — failure clusters, corpus search, behavior rollup, actors.
     Every helper is **defensive**: a down PG / missing table returns an empty/degraded
     shape, never raises into a request.

- **Control (write) chokepoint:** `_require_control(request, action)` in `rest.py` 403s
  any non-loopback caller. All 5 mutating routes call it — spawn (`POST /api/runs`),
  steer (`POST /api/runs/{id}/steer`), resolve-approval, container-stop, fork. Steer
  publishes a `Command` onto the substrate bus (CQRS); the observed fact returns on the
  event feed, not the HTTP response.

## 2. Frontend framework + how the ~19 views register

- **Framework as built:** React 19 + TypeScript + Vite 6, **no router library and no
  Tailwind** (the design doc named TanStack Router/Query + Tailwind, but the shipped app
  uses a hand-rolled hash router `src/router.ts` and a single `src/styles.css`). Biome for
  lint/format; vitest for store tests. Dev server `:5173` proxies `/api` + `/ws` to `:8180`;
  production serves the built `apps/heddle/dist` bundle straight from FastAPI
  (`app.mount("/assets", StaticFiles(...))` + a catch-all SPA route).

- **Registration of a view is 3 edits in `src/App.tsx` + 1 in `src/api.ts`:**
  1. Add `{ label, view }` to the `RAILS` array (left-nav rail order).
  2. Add a branch to `Stage({view, arg})`: `if (view === "gallery") return <Gallery/>;`.
  3. `import { Gallery } from "./Gallery";` at top of `App.tsx`.
  4. Add a typed fetch wrapper to the `api` object in `src/api.ts` (+ its interface).
  There is **no route table or plugin registry** — the `Stage` if-chain *is* the registry.
  Deep-link routes are `#/<view>/<arg>` over `location.hash` (`parseHash`/`navigate`/
  `useRoute`). Two views take an arg (`run/<id>` → `RunCockpit`, `trajectory/<id>` →
  `TrajectoryViewer`); the rest are argless.

- **View component pattern (uniform):** a function component that `useState`s its data +
  error, `useEffect`s a `pull()` that calls `api.foo()`, and either polls on a
  `setInterval` (e.g. `GpuModels` every 3s) or subscribes to a WS topic. On fetch failure
  it degrades to the last snapshot rather than throwing. Shared idioms: `StatTile`,
  `lane-title`, `pane-title`, `empty`, `mono-dim`, `stage`. All 19 view files are flat in
  `src/`, one file per view.

- **Live store:** `src/store.ts` (`HeddleStore`) opens one WebSocket, keeps a topic set,
  re-subscribes on reconnect, and bumps `runTick[id]` / `approvalsTick` so a view can
  cheaply re-fetch REST detail when its topic sees an event. `useStore.ts` bridges it to
  React. Snapshot-on-subscribe then batched events, ≤30 fps coalesced (substrate-TUI
  discipline).

## 3. WebSocket / live-update pattern

- Single endpoint `GET /ws`. Client frames: `{op:"sub"|"unsub", topic}`. Server frames:
  `snapshot` (on sub, when a provider covers the topic), `event` (batched per topic), and a
  `status` freshness frame every 5s. `ws.py` is hardened: binary frames (`KeyError`) and
  non-dict JSON are skipped; topic length capped 256, subscriptions capped 200/client.
- **Backpressure (`hub.py`):** per-(client,topic) queue capped 2000, drops **oldest-first**
  when full (durable store backfills). `drain()` only returns still-subscribed topics.
- **Snapshot providers:** `hub.snapshot_providers[prefix]` — the indexer registers `"fleet"`
  → `indexer.snapshot()`. A new topic family wanting snapshot-on-subscribe adds a provider.
- The `FleetIndexer` is a hub **tap** (`hub.add_tap(indexer.ingest)`) that sees every event
  and materializes the whole-lab fleet index; `/api/fleet` and the `fleet` WS snapshot both
  read it.

## 4. Approval broker (the human-in-the-loop capability) + how a new capability uses it

This is the "genuinely new" capability Heddle added (design §6). Any diffusion action that
must pause for a human (e.g. "spend $X on a cloud render", "run this ComfyUI graph") reuses
it **without new UI plumbing**:

- **Yield point already exists:** `lab.platform.agent_runtime.run_agent` calls an `approver`
  callback synchronously inside `_execute_tool`. When a container sets `HEDDLE_APPROVALS=1`,
  the default approver becomes `lab.platform.approvals.BrokerApprover(run_ref=actor)`
  (fail-closed to deny when unset/unreachable — `agent_runtime.py:~349-362`).
- **Broker flow:** on `require_approval` → INSERT a `pending` row into `approval_requests`
  (migration 021, db `lab`) → publish a `heddle:approvals` valkey event (fail-soft) → block
  on the row (poll + `BRPOP` fast-path) → timeout N s → default **deny** (recorded as
  `timeout`). The decision then flows through the existing `record_action` ADR-013 gate
  downstream — untouched.
- **Server side:** `ApprovalsAdapter` (polls `approval_requests` every 2s, emits
  `approvals.pending`/`approvals.resolved` deltas on the `approvals` topic);
  `GET /api/approvals` returns both lanes (`lab` broker rows + `loom` substrate
  `ConfirmationRequested` runs); `POST /api/approvals/{id}/resolve` (control-gated) with
  `{approved, note}`, supports arg-edit-on-approve (re-runs the gate). Frontend
  `ApprovalInbox.tsx` + `AttentionInbox.tsx` render both lanes already.
- **So a new capability needs zero broker code:** declare the gated tool with
  `require_approval`, run under a container spec with `HEDDLE_APPROVALS=1`, and it shows up
  in the inbox automatically. (Known open bug FE2: `run_ref` is the bare actor name, so the
  inbox's run-link 404s — render as plain text or pass the real substrate run id.)

## 5. Auth / ports / tests / gates

- **Auth:** loopback = implicit control role; the whole write surface is
  loopback-only via `_require_control`. Remote roles (observe token / control mTLS-CN /
  signed steer commands) are carried from the absorbed `remote.py` + `signing.py` but the
  live bind is loopback/tailnet. Secret **values never serialize** into any frame (container
  detail exposes env **names** only). Service creds: `HEDDLE_PG_DSN`, a read-only
  `lab_gui_ro` PG role for lab reads, valkey password file, a readonly litellm key.
- **Port:** `:8180` (loom-web's `:8178` kept free as fallback).
- **Tests:** `packages/lab-heddle/tests/` — 55 test files, **778 `def test_` (794 collected
  w/ parametrization)**. Split: substrate (`test_commands`, `test_steering`, `test_fork`,
  `test_diff`, `test_supervisor`, `test_signing`, `test_policy`, pipelines…) + server
  (`test_server.py` — route contract + adapter contract tests against fake sources; WS
  fanout/backpressure). Frontend: vitest on the store. **Gate:** `just check` (whole-repo
  ruff+format+mypy+pyright+pytest+pre-commit) is the exit criterion; `apps/heddle` gates via
  biome + `tsc -b`. Known-red `test_mcp::test_excluded_tools` is from an unrelated campaign
  commit — not Heddle's.
- **MCP seam:** the substrate re-registers as `heddle-control` (observe + steer + spawn from
  a Claude session); unchanged by the GUI.

---

## 6. THE EXTENSION RECIPE — add a diffusion view + API adapter

To add one read-only diffusion view (say **Gallery**), touching only new registration points:

**Backend (read plane):**
1. Create `packages/lab-heddle/src/lab/heddle/server/labdiffusion.py` (new helper module,
   mirrors `labdata.py`: defensive reads, returns plain dicts/lists, never raises). This is
   the correct home — do **not** grow the five existing helpers.
2. Add routes to `build_router` in `rest.py`, each a 3-line lazy-import delegate:
   ```python
   @router.get("/api/gallery")
   async def gallery() -> list[dict[str, Any]]:
       from lab.heddle.server import labdiffusion
       return labdiffusion.list_images()
   ```
   Any **write** route (e.g. enqueue a generation) MUST call `_require_control(request, ...)`
   and route the side-effect through an action wrapper / the command bus — never a raw write
   in the route.
3. (Optional live updates) Create `adapters/diffusion.py` subclassing `PollingAdapter` with
   `poll()` emitting `HeddleEvent`s, and register it in `build_app()`'s adapter tuple. Its
   events land on `fleet` by default; to get a dedicated topic (`gen:<id>`, `gallery`) add a
   branch to `topics_for` in `envelope.py` and, for snapshot-on-subscribe, a
   `hub.snapshot_providers["gallery"] = …` in `build_app`. **Adding a new `Source` enum
   value in `envelope.py` is the only edit to a shared file** — keep it minimal.

**Frontend (view):**
4. Add `gallery: () => jget<GalleryItem[]>("/api/gallery")` + a `GalleryItem` interface to
   `src/api.ts`.
5. Create `src/Gallery.tsx` copying the `GpuModels.tsx` skeleton (useState data+error,
   useEffect poll or `store.subscribeTopic("gallery")`, degrade-on-error).
6. In `src/App.tsx`: import it, add `{label:"Gallery", view:"gallery"}` to `RAILS`, add
   `if (view === "gallery") return <Gallery/>;` to `Stage`.
7. `just check` (backend) + `pnpm build` (frontend, i.e. `tsc -b && vite build`) — the built
   `dist` is what the running server serves.

**Registration points, exhaustively:** REST route (`rest.py`), helper module (new file),
optional adapter (`app.py` tuple) + optional `Source`/`topics_for`/snapshot-provider
(`envelope.py`,`app.py`), api wrapper (`api.ts`), view file (new), and the `RAILS`+`Stage`+
`import` triple in `App.tsx`. No central manifest to update beyond these.

## 7. Risky / in-flux parts (per hardening doc)

- **Spawn→visible race (F3/FE3):** a queued-but-not-started run 404s identically to a bogus
  id; the supervisor state (max_concurrent 4 / max_queue 16) isn't exposed on `/api/runs/{id}`
  yet. Any diffusion "generation queue" that spawns substrate runs inherits this — plan the
  202-queued read + client retry from the start.
- **Approval `run_ref` = actor name (FE2):** inbox deep-links 404; pass a real run id.
- **`ollama_loaded` is `(string | object)[]`** — GpuModels normalizes; a diffusion model
  panel reading GPU state must do the same or it crashes the app (that was FE5, a real
  whole-app blank).
- **No auth beyond loopback** for control — a remote-usable diffusion write path needs the
  observe/control token story finished first.
- **Frontend has no router lib / no component test harness beyond the store** — every view is
  hand-wired; there's no lazy-loading, so ~30 views is the practical ceiling before the
  single `App.tsx` if-chain and one CSS file get unwieldy.

## 8. First-pass diffusion views that fit Heddle's architecture

| Proposed view | Reuses Heddle pattern | Notes |
|---|---|---|
| **Gallery** (generated images grid) | `FilesAdapter` (tail output dir) + `GpuModels` poll skeleton; new `labdiffusion.list_images()` reads an outputs manifest / `~/outputs` | Read-only; serve thumbnails as static files or base64. Pure additive. |
| **Generation queue** | `QueuesBudgets` (pueue tasks as `FleetRow`) + the substrate spawn/supervisor path; `RunCockpit` for per-gen drill-in | **Inherits the F3 queued-404 race** — build the 202/retry in. Enqueue is a control-gated write. |
| **Model / LoRA registry** | `GpuModels` catalog columns + `ToolCatalog`/`labstudio.list_*` inventory pattern | New `labdiffusion.list_models()` scanning `store/models`; add a "LoRA" column beside ollama/llama-swap/litellm. Read-only. |
| **Workflow runs** (ComfyUI-graph / pipeline runs) | `PipelineBuilder` + `SweepMatrix` cell-grid + `TrajectoryViewer` step-through | Model a diffusion workflow as an ADR-065 pipeline or a substrate run; reuse the event log + diff/fork machinery verbatim. |
| **Eval scoreboard** (image-quality / aesthetic / CLIP metrics) | `KnowledgeNav` findings + `Scoreboard` (`labknow.scoreboard()`) | Same trust-rung rollup; a diffusion eval writes findings the existing scoreboard reads for free. |
| **Cloud-spend approvals** (approve a paid cloud render) | **Approval broker unchanged** — declare the render tool `require_approval`, container `HEDDLE_APPROVALS=1`; `ApprovalInbox`/`AttentionInbox` render it | Zero new UI. Pair with `QueuesBudgets` kill-switch + per-actor spend caps already in `labdata.spend_today()`. Fix FE2 run_ref first. |

**Best fit / lowest risk:** Gallery, Model/LoRA registry, Eval scoreboard (all pure read
additions reusing existing helpers). **Reuses the most machinery:** Workflow runs (event-
sourced substrate = free diff/fork/trajectory). **Free capability:** Cloud-spend approvals
(broker already built). **Highest care:** Generation queue (spawn→visible race is a known
open bug).

---

## Sources
All paths under `/home/user/lab/code/` (repo root, symlinked from `~/lab`):
- `docs/adr/ADR-071-heddle-absorbs-loom.md`
- `docs/plans/heddle-hardening-2026-07-14.md`
- `docs/plans/design-heddle-2026-07-14.md`
- `docs/plans/spec-unified-lab-gui-2026-07-14.md`
- `packages/lab-heddle/src/lab/heddle/server/{app.py,rest.py,hub.py,ws.py,envelope.py,indexer.py}`
- `packages/lab-heddle/src/lab/heddle/server/adapters/{base.py,approvals.py}`
- `packages/lab-heddle/src/lab/heddle/server/{labdata.py,labops.py,labknow.py,labstudio.py,labinstr.py}`
- `packages/lab-heddle/src/lab/heddle/cli.py`
- `apps/heddle/src/{App.tsx,api.ts,router.ts,store.ts,GpuModels.tsx}`
- `apps/heddle/{package.json,vite.config.ts,justfile}`
- `packages/lab-heddle/tests/` (55 files; `test_server.py` for route/adapter contracts)
