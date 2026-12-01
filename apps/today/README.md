---
doc_id: app-today
title: today — daily log composer with live suggestions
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

# today

> Compose `docs/log/YYYY-MM-DD.md` with a side panel of auto-suggested
> bullets pulled from today's git commits, MLflow runs, and touched docs.

## What it shows

Five-section daily log on the left (Intent today / Did / Stuck / Notes
/ Tomorrow). A live suggestion panel on the right with three sources:

- **Commits** — `git log --since=<date> 00:00:00 --pretty=%h\t%s\t%an
  --no-merges` against `/data/lab/code`.
- **MLflow runs** — runs whose `start_time` falls in today, joined to
  their experiment's `lab.slug` tag.
- **Touched docs** — files under `docs/{exp,findings,adr}/` whose mtime
  is today.

`ctrl+i` inserts the selected suggestion as a markdown bullet at the
cursor.

## What it queries

Read-only on a manual refresh (`ctrl+r`):

- `git log` subprocess against `/data/lab/code`.
- `POST` against MLflow at `$MLFLOW_TRACKING_URI`
  (default `http://localhost:5050`) — search experiments + runs.
- Filesystem walk + `stat()` of `docs/exp/`, `docs/findings/`,
  `docs/adr/`.

Read-write:

- On `ctrl+s`, writes `docs/log/YYYY-MM-DD.md` (creates or overwrites
  with the in-buffer log file).

## Keybindings

| Key | Action |
|-----|--------|
| `ctrl+s` | Save log to `docs/log/YYYY-MM-DD.md` |
| `ctrl+r` | Refresh suggestions |
| `ctrl+n` | Next section |
| `ctrl+p` | Previous section |
| `ctrl+i` | Insert selected suggestion |
| `ctrl+q` | Quit |

## How to launch / relaunch

- Launcher script: `~/scripts/today` (outside repo).
- Standalone: `cd apps/today && uv run python -m today`. Pass a date
  arg (`YYYY-MM-DD`) to compose for a different day.
- Composite: own window in the `lab-tui` tmux session — see
  `docs/runbooks/lab-tui.md`.

## Owner

m. Last-verified date in frontmatter.

## When to use this vs. `lab today` CLI

`lab today` (the CLI in `lab-cli`) just opens the daily log in
`$EDITOR` — fast and one-shot. **today** is the right tool when you
want suggestions surfaced as you type: actionable when reviewing what
happened during the day with several touchpoints to fold in.
