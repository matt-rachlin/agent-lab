---
doc_id: app-proxy
title: proxy — llama-swap + litellm live state
kind: app-readme
status: active
last_verified: 2026-06-15
zone: lab
owner: m
created: '2026-06-15'
last_updated: '2026-06-15'
depends_on:
- kind: doc
  target: apps-readme
  mode: reference
---

# proxy

> Service health, currently-loaded models, and a request-counter +
> log-tail view for the two local LLM proxies: llama-swap (`:8080`)
> and litellm (`:4000`).

## What it shows

- Service status row per proxy: up/down, base URL, last response time.
- Per-proxy model list — what each one announces via `/v1/models`.
- llama-swap currently-running model from `/running`.
- A tail of recent llama-swap log lines.

## What it queries

Read-only HTTP polls:

- `GET http://localhost:8080/running` (llama-swap)
- `GET http://localhost:8080/v1/models` (llama-swap)
- `GET http://localhost:4000/v1/models` (litellm, with bearer key)
- `GET http://localhost:4000/health/liveliness` (litellm)

The litellm master key is read from `$LITELLM_MASTER_KEY` or, falling
back, parsed from `/data/lab/services/.env`.

Log tail is read from llama-swap's log file (process output captured
via subprocess pipe).

No writes. proxy never reconfigures the routers — config edits go in
`conf/llama-swap.yaml` and `conf/litellm-config.yaml` directly.

## Keybindings

| Key | Action |
|-----|--------|
| `r` | Refresh |
| `q` | Quit |

Minimal — proxy is a read-and-watch TUI. Config changes happen
elsewhere.

## How to launch / relaunch

- Launcher script: `~/scripts/proxy` (outside repo).
- Standalone: `cd apps/proxy && uv run python -m proxy`.
- Composite: top-right pane of the `ops` window in the `lab-tui` tmux
  session — see `docs/runbooks/lab-tui.md`.

## Owner

m. Last-verified date in frontmatter.

## When to use this vs. `vram`

Use **proxy** for "are llama-swap and litellm answering and what
models do they expose to clients" — routing-layer truth. Use **vram**
for "what's actually consuming VRAM right now" — hardware-layer truth.
A model can be declared in llama-swap (proxy shows it) but not yet
loaded into VRAM (vram doesn't show it). Both views together make
serving issues debuggable.
