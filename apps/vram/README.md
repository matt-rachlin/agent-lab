---
doc_id: app-vram
title: vram — live GPU + per-proc VRAM + loaded models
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

# vram

> Live RTX 3080 Ti dashboard: GPU stats, per-process VRAM usage, and what
> ollama / llama-swap / SGLang have loaded right now.

## What it shows

Three stacked panes, refresh every 2 s:

- **GPU card** — name, VRAM used / total / free, util %, temp °C,
  power W / limit W. Colored green / yellow / red by threshold.
- **VRAM-using processes** — table of PIDs with MiB held + process name.
- **Loaded models** — per-provider table (ollama / llama-swap / sglang)
  with model id, VRAM MiB, quant, context length, family.

## What it queries

Read-only on a 2 s timer:

- `nvidia-smi` (subprocess) for GPU + per-PID memory.
- `http://localhost:11434/api/ps` (ollama) for currently-loaded models.
- llama-swap and SGLang HTTP endpoints for their loaded-model lists.

Read-write (action keys):

- `POST` to `ollama /api/generate` with `keep_alive=0` (unload single).
- Same call across each known loaded ollama model (unload all).

## Keybindings

| Key | Action |
|-----|--------|
| `r` | Refresh now (otherwise auto every 2 s) |
| `u` | Unload selected model (ollama) |
| `U` | Unload all known loaded models |
| `q` / `ctrl+c` | Quit |

## How to launch / relaunch

- Launcher script: `~/scripts/vram` (outside repo).
- Standalone: `cd apps/vram && uv run python -m vram`.
- `vram --check` prints a one-shot CLI snapshot (no TUI) — useful in
  scripts / SSH where a TUI would be wrong.
- Composite: top-left pane of the `ops` window in the `lab-tui` tmux
  session — see `docs/runbooks/lab-tui.md`.

## Owner

m. Last-verified date in frontmatter.

## When to use this vs. `proxy`

Use **vram** for "what's on the card right now and which model do I
need to unload to free space." Use **proxy** for "are llama-swap and
litellm healthy and what models do they expose to clients" — proxy
reflects routing configuration, vram reflects actual VRAM occupancy.
The two often disagree (a model can be declared in llama-swap but not
yet loaded into VRAM).
