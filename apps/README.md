---
doc_id: apps-readme
title: '`apps/` — the lab''s TUI suite + Streamlit dashboard'
zone: lab
kind: readme
status: active
owner: m
created: '2026-07-08'
last_updated: '2026-07-08'
last_verified: '2026-07-09'
tags:
- lab
- index
depends_on:
- kind: doc
  target: code-readme
  mode: reference
---
# `apps/` — the lab's TUI suite + Streamlit dashboard

This directory hosts the operator-facing user interfaces for the lab. Each
app owns its own venv and dependencies so a single dependency change in one
TUI can't cascade through the rest.

## Layout

```
apps/
├── README.md                  this file
├── _smoke_all.{py,sh}         "do all the TUIs still launch?" smoke runner
├── eval-dashboard/            Streamlit dashboard (tracked, longer-running)
└── <tui>/                     13 Textual TUIs, each in its own venv:
    ├── pyproject.toml         dependencies for this TUI only
    ├── uv.lock                (added by Phase 3 audit work)
    ├── src/                   the TUI source
    ├── tests/                 the TUI tests (if any)
    └── .venv/                 gitignored — created by `uv sync` here
```

The 14 Textual TUIs (the original 11 replaced the old `bridge` operator
console 2026-06-15; `labjobs` was added as the 12th, `council` the 13th, and
`crew` the 14th):

| TUI       | What it shows                                                |
|-----------|--------------------------------------------------------------|
| `bench`   | model × experiment score matrix + ADR-009 scoreboard tier view |
| `docs`    | `m docs` doc-graph browser (orphans / gap / verify)           |
| `expctl`  | experiments + findings + ADRs (parses `docs/{exp,findings,adr}/`) |
| `models`  | model registry across ollama / llama-swap / HF cache / gguf / lab-ft |
| `papers`  | reading queue for `~/lab/papers/` (launcher is `paperq` to avoid GNOME's PDF viewer) |
| `proxy`   | llama-swap + litellm live state, request counters, log tail   |
| `runs`    | MLflow experiments + runs; mark/diff, copy run_id             |
| `sweep`   | browse + dispatch `conf/sweep/*.yaml` sweeps; status poll     |
| `today`   | daily-log composer with commits/MLflow/touched-doc suggestions |
| `traj`    | agent trajectories from `runs/harbor-jobs/*` (ATIF parser)    |
| `vram`    | live GPU + per-proc VRAM + loaded models (ollama/llama-swap/SGLang) |
| `labjobs` | durable semantic job board (ADR-077 v2): PG-backed registry + Valkey live layer; one card per unit of work, queue→explicit-clear; `labjobs-tui` binary, launched via `labjobs tui` |
| `council` | live model-council usage: consults, agent spawns, per-model cost, outcome hit-rate |
| `crew`    | cross-session coordination (ADR-069): roster, claims (collisions), live event stream, messages; evict/release/broadcast |

The `eval-dashboard/` is a Streamlit app for share-friendly remote views;
scope split with the TUIs is pending the 2026-06-22 decision (see
`docs/roadmap-2026-06.md`).

## Per-app venv pattern

Each TUI:

- has its own `pyproject.toml` and `.venv/` so dependency drift is local
- gets installed via `cd apps/<name> && uv sync` (or `just apps-sync <name>`
  if that recipe lands)
- exposes its launcher on PATH via `~/scripts/<name>` (outside the repo;
  not version-controlled here)
- can be composed into one tmux ops session via `lab-tui` (composite
  launcher; see `docs/runbooks/lab-tui.md`)

`.venv/` is gitignored (`/data/lab/code/.gitignore` line 5); per-app
`uv.lock` files **are** tracked (added by the 2026-06-15 audit P3.9 work
to pin TUI deps).

## Smoke-runner

`_smoke_all.sh` and `_smoke_all.py` exercise each TUI's `--help` path so a
PR touching the suite gets a quick "do they all start?" signal. Run via:

```
just smoke-apps   # if the recipe exists, else
apps/_smoke_all.sh
```

## Adding a new app

1. `cd apps && uv init <name> --package`
2. Add to the table above + write `apps/<name>/README.md`
3. Add a launcher in `~/scripts/<name>`
4. Add a window to `lab-tui` if it should be in the composite session
5. Smoke it via `_smoke_all.sh`

## Status

- 11 TUIs committed 2026-06-15 (Phase 1 of the 2026-06-15 audit). Prior
  to that they lived untracked on `main` per `~/lab/CLAUDE.md`.
- Per-TUI READMEs and the `lab-tui` runbook are Phase 6 of the audit
  remediation (see `_audit/20260615T164700Z/PLAN.md`).
