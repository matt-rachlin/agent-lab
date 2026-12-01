---
doc_id: app-bench
title: bench — model × experiment scoreboard matrix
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

# bench

> Aggregate MLflow runs into a model × experiment score matrix and
> overlay the ADR-009 scoreboard tier status (per-tier accept / pending
> / fail tags).

## What it shows

- Wide table: rows are experiments (slug + title), columns are models.
- Each cell summarises n_runs, mean_score, pass_rate, latency_ms.
- ADR-009 scoreboard tier tags rendered alongside — pulled from MLflow
  experiment tags `scoreboard.tier-N-LABEL.status` and `.detail`.

Aggregates "is this model deployable per the scoreboard" at a glance.

## What it queries

Read-only against the MLflow REST API at
`$MLFLOW_TRACKING_URI` (default `http://localhost:5050`):

- `POST /api/2.0/mlflow/experiments/search` — pulls all experiments
  with tags, filters to ones with `scoreboard.*` tags.
- `POST /api/2.0/mlflow/runs/search` — pulls runs per experiment to
  build the cells.

No writes.

## Keybindings

| Key | Action |
|-----|--------|
| `r` | Refresh |
| `q` | Quit |

Minimal — bench is a read-and-view TUI; drilldown happens in `runs`.

## How to launch / relaunch

- Launcher script: `~/scripts/bench` (outside repo).
- Standalone: `cd apps/bench && uv run python -m bench`.
- Composite: own window in the `lab-tui` tmux session — see
  `docs/runbooks/lab-tui.md`.

## Owner

m. Last-verified date in frontmatter.

## When to use this vs. `runs`

Use **bench** to answer "is qwen3-4b-ft-toolcall through the scoreboard
gates yet" — it's the aggregate scoreboard view, ADR-009 tier-by-tier.
Use **runs** to drill into "what run produced that 0.87 in cell
(EXP-013, qwen3-4b-ft)." bench reads MLflow's tag layer (scoreboard
state); runs reads the underlying executions. bench is the gating
decision, runs is the evidence.
