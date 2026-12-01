---
doc_id: app-runs
title: runs — MLflow experiments + runs viewer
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

# runs

> Three-screen drilldown over the local MLflow tracking server:
> experiments → runs → run detail. Supports mark / diff and copy run_id.

## What it shows

- **Experiments screen** — id, name, lab.slug, n_runs, creation time.
  Enter to drill into a single experiment.
- **Runs screen** — run_id, status, start_time, primary metric (score),
  duration, model. Mark two runs for diff.
- **Run detail** — params, metrics, tags, and an artifacts pointer.
- **Diff screen** — side-by-side compare of two marked runs.

## What it queries

Read-only against the MLflow REST API at
`$MLFLOW_TRACKING_URI` (default `http://localhost:5050`):

- `POST /api/2.0/mlflow/experiments/search`
- `POST /api/2.0/mlflow/runs/search`
- `GET  /api/2.0/mlflow/runs/get?run_id=...`

No writes. `y` copies run_id into the clipboard (via xclip / wl-copy);
that's the only side effect.

## Keybindings

Experiments:

| Key | Action |
|-----|--------|
| `enter` | Open runs for selected experiment |
| `/` | Filter |
| `esc` | Clear filter |
| `r` | Refresh |
| `q` | Quit |

Runs (per-experiment):

| Key | Action |
|-----|--------|
| `enter` | Show run detail |
| `y` | Copy run_id |
| `m` | Mark run for diff |
| `d` | Diff two marked runs |
| `r` | Refresh |
| `esc` / `q` | Back / quit |

Run detail & diff:

| Key | Action |
|-----|--------|
| `y` | Copy run_id (detail only) |
| `esc` | Back |
| `q` | Quit |

## How to launch / relaunch

- Launcher script: `~/scripts/runs` (outside repo).
- Standalone: `cd apps/runs && uv run python -m lab_runs`.
- Composite: own window in the `lab-tui` tmux session — see
  `docs/runbooks/lab-tui.md`.

## Owner

m. Last-verified date in frontmatter.

## When to use this vs. `bench` / `expctl`

Use **runs** for run-id-level drilldown: "what params did this run use,
what was its loss curve." Use **bench** for the score matrix view
across all models × experiments + scoreboard tier status (the
aggregate). Use **expctl** for the doc-level "what did EXP-013 claim."
runs ↔ bench is the per-row vs. aggregate split of the same MLflow data.
