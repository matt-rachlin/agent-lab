---
doc_id: app-models
title: models — model registry across ollama / llama-swap / HF / gguf / lab-ft
kind: app-readme
status: active
last_verified: 2026-06-15
zone: lab
owner: m
created: '2026-06-15'
last_updated: '2026-06-15'
---

# models

> Cross-source model inventory: ollama tags, llama-swap declared
> models, Hugging Face cache, local GGUFs under `/data/lab/`, and
> lab-trained fine-tunes under `/data/lab/ft/`.

## What it shows

Filterable list with six source-views (`1`…`6`):

- **all** — every model across sources.
- **ollama** — `GET http://localhost:11434/api/tags`.
- **llama-swap** — `GET http://localhost:8080/v1/models`.
- **hf-cache** — walk of `~/.cache/huggingface/hub/`.
- **local-gguf** — recursive walk of `/data/lab/ft/out` +
  `/data/lab/models` for `*.gguf` files. Quant detected by filename
  pattern.
- **lab-ft** — LoRA adapters + merged checkpoints under `/data/lab/ft/`.

Columns: source, name, path/id, size, quant, family.

## What it queries

Read-only across the five sources above (httpx for HTTP, `pathlib`
walks for filesystem).

Read-write (action keys):

- `d` deletes:
  - ollama → `POST /api/delete`.
  - local-gguf → `Path.unlink()` on the file.
  - llama-swap → no-op (deletion happens by editing
    `conf/llama-swap.yaml`).
- `P` (capital) → `POST /api/pull` against ollama for the selected
  model name.
- `p` (lowercase) → pin selected model (annotate in registry — TUI
  state).

## Keybindings

| Key | Action |
|-----|--------|
| `1` … `6` | Filter source: all / ollama / llama-swap / hf / gguf / lab-ft |
| `/` | Filter by name |
| `esc` | Clear filter |
| `p` | Pin |
| `P` | Pull (ollama) |
| `d` | Delete |
| `r` | Refresh |
| `q` / `ctrl+c` | Quit |

## How to launch / relaunch

- Launcher script: `~/scripts/models` (outside repo).
- Standalone: `cd apps/models && uv run python -m lab_models`.
- Composite: own window in the `lab-tui` tmux session — see
  `docs/runbooks/lab-tui.md`.

## Owner

m. Last-verified date in frontmatter.

## When to use this vs. `vram`

Use **models** for "what's *available* across all sources" — the
catalogue. Use **vram** for "what's *loaded* right now." A GGUF file
on disk shows up in models but not in vram unless something has it
mmaped. models is the right place to delete an unused ollama tag or
spot a stale fine-tune; vram is the right place to free VRAM.
