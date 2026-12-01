---
doc_id: adr-025-tui-suite-replaces-bridge
title: 'ADR-025: TUI suite replaces the bridge operator console'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-06-15'
last_updated: '2026-06-15'
last_verified: '2026-06-15'
tags:
- lab
- adr
- tui
- operator-console
- observability
- accepted
depends_on:
- kind: doc
  target: runbook-lab-tui
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-015-sglang-serving
- kind: doc
  target: exp-013-r3-hard-n8
---

# ADR-025: TUI suite replaces the bridge operator console

## Status

Accepted — 2026-06-15.

## Context

The bridge-v0 operator console (`scripts/bridge.py` plus its tmux
launcher) tried to be the single pane of glass for everything: GPU and
per-process VRAM, model registry across ollama / llama-swap / HF cache,
MLflow experiments + runs, agent trajectories, sweep dispatch + status,
doc-graph health, and proxy state. Three problems compounded.

**Kitchen-drawer growth.** Each new lab capability — the model_pool, the
trajectory audit (Phase 6 of EXP-013), the doc-graph (Phase 14), the
SGLang serving spike (ADR-015) — added one more tab/section/keybinding
to a single console. Per-feature work was bottlenecked on touching the
same Python file, and dependency drift between sections (mlflow client
versions vs. textual vs. rich) became routine to resolve.

**Surface ownership was murky.** Sweep dispatch and sweep status lived
next to GPU monitoring and doc-graph in the same process. There was no
clear answer to "who owns this column when the layout changes" or
"which venv pins this dependency."

**The script was deleted, then reverted.** The bridge script was removed
once in this window; user pushback restored it (`docs/log/2026-06-15.md`
line 154: "Bridge script was removed once, reverted on user pushback.
Keeping it in tree; the runner's native integration covers new sweeps,
the bridge covers any sweep that started before 0f66bff loaded."). The
right path forward is therefore a *split*, not a removal.

Hardware frame: single workstation, one operator (m), tmux already the
default multiplexer. The cost of running multiple TUIs side-by-side is
near-zero (tmux panes/windows), and per-app venvs are cheap (uv is fast
to resolve and small on disk).

## Decision

Split the operator console into a suite of **11 focused TUIs**, each
living in its own venv under `code/apps/<name>/`, plus the **`lab-tui`
composite launcher** that opens a tmux session containing a 2×2 ops
window (vram / proxy / expctl / traj) plus one window per heavier
browser TUI.

The 11 TUIs (as enumerated in `~/lab/CLAUDE.md`):

| TUI | Surface |
|---|---|
| `expctl` | experiments + findings + ADRs |
| `runs` | MLflow experiments + runs; mark/diff, copy run_id |
| `vram` | live GPU + per-proc VRAM + loaded models |
| `models` | model registry across ollama / llama-swap / HF cache / gguf / lab-ft |
| `traj` | agent trajectories from `runs/harbor-jobs/*` (ATIF) |
| `docs` | doc-graph browser over `~/db/m/docs.db` |
| `today` | daily log composer with commits/MLflow/touched-doc suggestions |
| `sweep` | browse + dispatch `conf/sweep/*.yaml` sweeps; status poll |
| `proxy` | llama-swap + litellm live state, request counters, log tail |
| `bench` | model × experiment score matrix + ADR-009 scoreboard tier view |
| `paperq` | reading queue for `~/lab/papers/` |

The **bridge script** stays in tree (per the user-pushback reversal) as
a compatibility shim: the sweep runner's native jobs-status integration
covers sweeps started after commit `0f66bff`; the bridge script covers
any in-flight sweep started before that commit. Once no pre-`0f66bff`
sweep can plausibly still be running, the bridge script is a candidate
for retirement under a separate ADR.

## Consequences

**Good.**

- Each TUI ships independently, owns its venv, and bounds its
  dependency surface. Upgrading textual for `traj` doesn't risk
  breaking `models`.
- The 2×2 ops window (vram / proxy / expctl / traj) covers the
  highest-frequency operator views without context switches, and the
  composite launcher means one command (`lab-tui`) reproduces the
  layout deterministically.
- Per-app venvs make each TUI legible on its own — a new contributor
  reading `apps/vram/` doesn't have to skim 11 surfaces' worth of
  imports to find the GPU code.
- Smaller blast radius per change. A bug in `sweep` can't crash `vram`.

**Bad.**

- 11 surfaces × small per-app overhead (venv resolve, README, tests,
  packaging discipline). The per-app doc burden is addressed by P6.5
  (per-app READMEs, separate audit task).
- Brief redundancy: until pre-`0f66bff` sweeps fully drain, both
  `scripts/jobs_status_sweep_bridge.py` (the bridge integration shim)
  and the sweep runner's native jobs-status integration exist in
  parallel. Documented in `scripts/jobs_status_sweep_bridge.py` per
  audit P7.10.
- Discovery cost: an operator new to the box has to learn 11 TUI
  names. Mitigated by `lab-tui` being the single entry point and by
  the table in `~/lab/CLAUDE.md`.

## Cross-links

- Composite launcher runbook: [Runbook — lab-tui composite launcher](../runbooks/lab-tui.md) (authored by P6.5).
- Jobs-status integration contract: [Runbook — jobs-status integration](../runbooks/jobs-status-integration.md).
- Bridge ↔ runner overlap: `scripts/jobs_status_sweep_bridge.py` (audit P7.10).
- CHANGELOG `[Unreleased]` entry "Removed: bridge operator console
  (replaced by 11-TUI suite + `lab-tui` launcher per ADR-025)" — the
  removal entry is the marketing line; the script itself stays in tree
  as documented above.
