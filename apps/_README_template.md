---
doc_id: app-template
title: <name> — <one-line tagline>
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

# <name>

> One-line purpose.

## What it shows

What data is rendered? Source-of-truth panes / tabs?

## What it queries

- DBs hit (Postgres tables, SQLite paths, MLflow tracking URI)
- Filesystem reads (e.g. `docs/exp/EXP-*.md`, `runs/harbor-jobs/*`)
- HTTP endpoints (llama-swap, litellm, ollama)

Pin the read-only vs. read-write split clearly.

## Keybindings

| Key | Action |
|-----|--------|
| `q` | quit |
| ... | ... |

## How to launch / relaunch

- Launcher script: `~/scripts/<name>` (outside repo)
- Standalone: `cd apps/<name> && uv run python -m <name>`
- Composite: window N of `lab-tui` tmux session — see `docs/runbooks/lab-tui.md`

## Owner

m. Last-verified date in frontmatter.

## When to use this vs. <neighboring TUI>

Concrete comparison; helps users disambiguate.
