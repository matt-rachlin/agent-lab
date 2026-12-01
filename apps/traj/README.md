---
doc_id: app-traj
title: traj — agent trajectory browser (Harbor / ATIF)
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

# traj

> Walk Harbor agent jobs, drill into a single trial's trajectory, and
> step through the agent's tool-call sequence one event at a time.

## What it shows

Three screens:

- **Jobs** — every harbor-job directory with task / model / score / status.
- **Trials** — per-trial rows for the selected job.
- **Trajectory** — one ATIF step at a time: role, content, tool call,
  tool result. Step through with `j` / `k`.

## What it queries

Read-only filesystem walk under `/data/lab/runs/harbor-jobs/`:

- Each `harbor-jobs/<job>/` is parsed for metadata.
- Per-trial JSONL trajectories conform to ATIF (agent trajectory
  interchange format) — see `docs/protocols/` for the schema.

No DBs, no HTTP. Pure JSONL + directory walk. No write paths.

## Keybindings

Jobs:

| Key | Action |
|-----|--------|
| `enter` | Open trials |
| `r` | Refresh |
| `q` | Quit |

Trials:

| Key | Action |
|-----|--------|
| `enter` | Open trajectory |
| `esc` | Back |
| `r` | Refresh |
| `q` | Quit |

Trajectory (single trial):

| Key | Action |
|-----|--------|
| `j` | Next step |
| `k` | Previous step |
| `esc` | Back |
| `q` | Quit |

## How to launch / relaunch

- Launcher script: `~/scripts/traj` (outside repo).
- Standalone: `cd apps/traj && uv run python -m traj`.
- Composite: bottom-right pane of the `ops` window in the `lab-tui`
  tmux session — see `docs/runbooks/lab-tui.md`.

## Owner

m. Last-verified date in frontmatter.

## When to use this vs. `runs`

Use **traj** to debug agent behavior step-by-step: which tool did it
call, what did the tool return, where did the loop go wrong. Use
**runs** for run-id-level metrics. traj reads the raw ATIF trajectories
on disk; runs reads aggregated metrics from MLflow. When an agent
underperforms in `runs`, traj is where you go to figure out *why*.
