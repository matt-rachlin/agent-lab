---
doc_id: app-council
title: council — live model-council observability
kind: app-readme
status: active
last_verified: 2026-07-07
zone: lab
owner: m
created: '2026-07-07'
last_updated: '2026-07-07'
depends_on:
- kind: doc
  target: apps-readme
  mode: reference
---

# council

> The 13th lab TUI: watch the model council live — consults, agent spawns,
> per-model cost, and the outcome hit-rate that grades the registry.

## What it shows

Four panes (design §11, R36):

1. **Live event stream** — tail of the `council:events` Valkey firehose,
   newest at the bottom, colour-coded by family (consult green, agent blue,
   executor magenta, errors red).
2. **Orchestration tree** — grouped by `session_id`, nested by `parent_id`
   (session → spawned agents → consults → executors), reconstructed from the
   correlation spine (R22). Seeded from `council.events` history (last 24 h)
   on startup, then extended live.
3. **Per-model aggregates** — calls / tokens in-out / cost / p50 latency per
   model, two rows each (today / this week), from `council.consultations`.
4. **Outcome ledger** — outcome hit-rate per model × tag (R25/R38): the
   fraction of consultations marked `changed`, the empirical grade on each
   registry routing.

The TUI also **embeds the collector**: a background thread subscribes to the
bus and best-effort persists `agent.*` events into `council.events` so the
orchestration tree has durable history. It takes a Postgres advisory lock
(`pg_try_advisory_lock(hashtext('council-collector'))`) so it never
double-writes with a standalone `council collector`; the write is
`on conflict (event_id) do nothing`, so the lock is only an optimisation.

## What it queries

- **Postgres** (db `m`, schema `council`, read-only for panes 2-4;
  read-write only for the embedded collector's `council.events` inserts):
  `council.events`, `council.consultations`, `council.outcomes`.
- **Valkey** `council:events` pub/sub (live, read-only subscribe).
- No filesystem or HTTP reads.

## Keybindings

| Key | Action |
|-----|--------|
| `r` | refresh aggregates + re-seed the tree from history |
| `q` | quit |

## How to launch / relaunch

- Launcher script: `~/scripts/council-tui` (outside repo)
- Via the CLI: `council tui` (execs the venv binary)
- Standalone: `cd apps/council && uv run python -m council_tui`
- Composite: `council` window of the `lab-tui` tmux session — see
  `docs/runbooks/lab-tui.md`

Environment overrides: `COUNCIL_PG_DSN` (default `postgresql://m@/m`),
`COUNCIL_REDIS_URL` (falls back to `LABJOBS_REDIS_URL`, then
`redis://127.0.0.1:6379/0`).

## Owner

m. Last-verified date in frontmatter.

## When to use this vs. `labjobs`

`labjobs` shows generic long-running job progress bars (the labjobs
protocol). `council` is council-specific: it shows the economics and
orchestration of model consults and agent/executor spawns — per-model cost
and the outcome hit-rate that no other TUI surfaces. Use `labjobs` to watch a
job finish; use `council` to see which models are being consulted, what they
cost, and whether their advice actually changes outcomes.
