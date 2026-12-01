---
doc_id: runbook-lab-tui
title: lab-tui — composite TUI launcher
kind: runbook
status: active
last_verified: 2026-07-07
zone: lab
owner: m
created: '2026-06-15'
last_updated: '2026-07-07'
---

# `lab-tui` — composite TUI launcher

`lab-tui` is a bash wrapper that opens a single tmux session named
`lab-tui` with the lab's TUI suite pre-arranged: a 2×2 ops window for
constant-monitor TUIs, plus one window per heavier browser.

The launcher itself lives at `~/scripts/lab-tui` (outside this repo).

## What it does

On first run, it builds the tmux session and lays out:

**Window 0 `ops`** — 2×2 grid of constantly-useful watchers:

```
┌──────────────┬──────────────┐
│ vram         │ proxy        │
├──────────────┼──────────────┤
│ expctl       │ traj         │
└──────────────┴──────────────┘
```

**Heavier browsers** — one window each:

| Window  | TUI      | README                                  |
|---------|----------|------------------------------------------|
| `ops/TL`  | vram   | `apps/vram/README.md` |
| `ops/TR`  | proxy  | `apps/proxy/README.md` |
| `ops/BL`  | expctl | `apps/expctl/README.md` |
| `ops/BR`  | traj   | `apps/traj/README.md` |
| `models`  | models | `apps/models/README.md` |
| `runs`    | runs   | `apps/runs/README.md` |
| `docs`    | docs   | `apps/docs/README.md` |
| `today`   | today  | `apps/today/README.md` |
| `bench`   | bench  | `apps/bench/README.md` |
| `sweep`   | sweep  | `apps/sweep/README.md` |
| `paperq`  | papers | `apps/papers/README.md` |
| `labjobs-tui` | labjobs | `apps/labjobs/README.md` |
| `council` | council | `apps/council/README.md` |
| `crew`    | crew   | `apps/crew/README.md` |

Window names are the binary names. `paperq` is named after the
launcher (not `papers`) — see the per-app README for the GNOME
collision rationale. The `council` window runs the `council-tui`
launcher; the `labjobs` window runs the `labjobs-tui` launcher (rebuilt for
ADR-077 v2 — durable board; also reachable as `labjobs tui`). `labjobs` was the
12th TUI, `council` the 13th, `crew` the 14th.

## Re-attach behavior

Re-running `lab-tui` does **not** rebuild. The script checks for an
existing `lab-tui` tmux session and, if found, switches to / attaches
to it. To force a rebuild, kill the session first:

```bash
tmux kill-session -t lab-tui
lab-tui
```

If you're already inside a different tmux session, `lab-tui` calls
`tmux switch-client -t lab-tui` (no nested-tmux trap).

## Per-window TUI launch dependencies

Each window simply runs the named binary (`vram`, `proxy`, etc.). Each
binary is a thin wrapper script at `~/scripts/<name>` that activates
the per-app venv and runs `uv run python -m <pkg>`. If a TUI fails to
launch, troubleshoot in isolation first:

```bash
cd /data/lab/code/apps/<name>
uv sync
uv run python -m <pkg> --help
```

`apps/_smoke_all.sh` exercises each `--help` path as a regression check.

## How to add a new app to the composite

1. Author the TUI under `apps/<name>/` (per-app venv, `pyproject.toml`,
   `src/<pkg>/app.py`). Follow the per-app venv pattern in
   `apps/README.md`.
2. Add a row to the canonical table in `apps/README.md`.
3. Write `apps/<name>/README.md` from `apps/_README_template.md`.
4. Add an entry to this runbook's per-window table above.
5. Edit `~/scripts/lab-tui` to add either a `new-window` for a heavier
   browser or a `split-window` if the TUI belongs in the `ops` grid.
6. Add a launcher shim at `~/scripts/<name>` that runs the TUI.
7. Smoke it: `apps/_smoke_all.sh`.

## Where the launcher lives

`~/scripts/lab-tui` — outside this repo, not version-controlled here.
Treat it as the source of truth for which TUIs the composite launches;
this runbook documents intent and links to per-app READMEs but does
not duplicate the script. If the layout drifts, sync this runbook
back to whatever the script does.
