---
doc_id: app-crew
title: crew — cross-session coordination TUI
kind: app-readme
status: active
last_verified: 2026-07-14
zone: lab
owner: m
created: '2026-07-14'
last_updated: '2026-07-14'
depends_on:
- kind: doc
  target: apps-readme
  mode: reference
- kind: doc
  target: adr-069-cross-session-coordination
---

# crew

> View and manage the crew coordination fabric — who is here, what each session
> is writing, and the message traffic between the human and parallel Claude
> instances. Replaces the old `nexus` TUI (ADR-069).

## What it shows

Four panes + a substrate status bar:

- **Crew roster** — live sessions: name / role / status / branch / GPU / activity / last-seen.
- **Claims** — active write/read claims; rows on a collided resource are red.
- **Live event stream** — tail of `crew:events` (joins, status flips, claims, messages).
- **Messages** — recent inbox traffic.
- **Status bar** — Postgres up/down (source of truth), Valkey up/down (live layer),
  GPU lease holder, session/claim counts.

## What it queries

- **Postgres** db `lab`, tables `crew_session` / `crew_claim` / `crew_message` /
  `crew_event` — short-lived `psycopg.connect` per poll (read). Source of truth.
- **Valkey** channel `crew:events` (subscribe, live) + key `lab:gpu:lease` (GPU holder).
  Optional: the TUI degrades to poll-only when Valkey is down.
- **Read-write**: `e` evict a session, `x` release a claim, `b` broadcast a message
  (the only writes; all other panes are read-only polls).

## Keybindings

| Key | Action |
|-----|--------|
| `r` | refresh now |
| `e` | evict the selected roster session (mark gone + release its claims) |
| `x` | release the selected claim |
| `b` | broadcast a message to the whole crew |
| `g` | toggle showing gone sessions |
| `q` | quit |

## How to launch / relaunch

```bash
crew tui              # via the crew CLI (execs this app's venv)
crew-tui              # direct (after `cd apps/crew && uv sync`)
crew-tui --check      # smoke: prints PG/Valkey availability + row counts
```

Env overrides: `CREW_PG_DSN` (default `postgresql://m@/lab`), `CREW_REDIS_URL`.
