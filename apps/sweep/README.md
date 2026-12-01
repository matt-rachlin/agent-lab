---
doc_id: app-sweep
title: sweep — Hydra sweep browser + dispatch + status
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

# sweep

> Browse the configured sweep grid under `conf/sweep/`, dispatch a
> sweep (with dry-run + pre-registration toggles), and poll status of
> running sweeps.

## What it shows

- List of sweep configs (`conf/sweep/*.yaml`) with name, target, seeds,
  and pre-registration / dry-run flags.
- Status of running sweeps via `lab sweep status` underneath.
- Dispatch confirmation + log path on launch.

## What it queries

Read-only:

- Filesystem walk of `/data/lab/code/conf/sweep/*.yaml` with
  `yaml.safe_load`.

Read-write:

- Shells out to `/data/lab/code/.venv/bin/lab sweep run …` (with
  `--dry-run` / `--no-prereg` toggles per the UI flags) using
  `subprocess.Popen` with `cwd=/data/lab/code` and `PYTHONUNBUFFERED=1`.
  Stdout is captured into `/data/lab/runs/logs/`.
- `lab sweep cancel <id>` to cancel a running sweep.

## Keybindings

| Key | Action |
|-----|--------|
| `/` | Filter sweep list |
| `esc` | Clear filter |
| `d` | Toggle dry-run on dispatch |
| `p` | Toggle pre-registration on dispatch |
| `R` | Dispatch selected sweep (capital R) |
| `c` | Cancel running sweep |
| `r` | Refresh |
| `q` | Quit |

## How to launch / relaunch

- Launcher script: `~/scripts/sweep` (outside repo).
- Standalone: `cd apps/sweep && uv run python -m lab_sweep_tui`.
- Composite: own window in the `lab-tui` tmux session — see
  `docs/runbooks/lab-tui.md`.

Note: dispatch requires the lab CLI installed at
`/data/lab/code/.venv/bin/lab`. The TUI errors visibly otherwise.

## Owner

m. Last-verified date in frontmatter.

## When to use this vs. `lab sweep run` CLI

The CLI is right for scripted / one-off dispatch. The TUI is right when
browsing the grid first, toggling pre-reg / dry-run by eye, and
watching multiple sweeps' status interactively. The two are equivalent
in effect — sweep shells out to the CLI.
