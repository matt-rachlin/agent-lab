---
doc_id: runbook-jobs-status-integration
title: 'jobs-status integration — what the lab publishes to the TUI'
kind: runbook
status: superseded
last_verified: 2026-06-15
zone: lab
owner: m
created: '2026-06-15'
last_updated: '2026-07-10'
depends_on:
- kind: code
  target: packages/lab-core/src/lab/core/_jobs_shim.py
- kind: code
  target: packages/lab-sweep/src/lab/sweep/runner/orchestrator.py
- kind: code
  target: scripts/bfcl_perturbed_twin.py
- kind: code
  target: scripts/judge_calibration.py
- kind: code
  target: scripts/retrieval_sweep.py
- kind: code
  target: scripts/trajectory_audit.py
---

# Runbook — jobs-status integration

> **DEPRECATED (2026-06-19).** The legacy `jobs-status` system this runbook
> documents was subsumed by **labjobs** — Python `from lab.platform.labjobs
> import Job` (drop-in replacement), bash `source ~/scripts/labjobs.sh`,
> TUI binary `labjobs` (window in the `lab-tui` composite; see
> [lab-tui.md](lab-tui.md)). The TUI still subscribes to the legacy
> `jobs-status:*` channels for the migration window only. Do not wire new
> code against jobs-status; this doc is kept for the migration window.

## What it is

`jobs-status` is a private m-box TUI that displays live progress for any
script or job expected to run more than ~2 seconds. Lab code publishes
job lifecycle events (start, log lines, progress-bar updates, finish) to
the TUI via the `jobs_status` Python client; when the TUI is not
running, every client call silently no-ops, so the wiring is safe to
leave in production code paths.

Spec + client guide: `~/docs/specs/2026-05-28-jobs-status-spec.md`.

## Where the wiring lives in lab code

Authoritative integration points, current as of 2026-06-15. Adding new
long-running scripts? Pattern-match against any of these.

| File | Surface |
|---|---|
| `packages/lab-sweep/src/lab/sweep/runner/orchestrator.py` | Sweep runner — wraps every sweep cell, mirrors cell count + completion into the TUI's progress bar. The canonical integration; the bridge script (`scripts/jobs_status_sweep_bridge.py`) is a compatibility shim for sweeps started before commit `0f66bff`. |
| `scripts/retrieval_sweep.py` | RAG retrieval sweep driver. Two `Job` contexts: per-KB top-level (`retrieval-sweep {kb_name}`) and per-slug per-sweep (`retrieval-sweep {slug} ({len(cells_cfg)} cells)`). |
| `scripts/judge_calibration.py` | Judge calibration driver (`judge-calibration n={N} judges={M}`). |
| `scripts/trajectory_audit.py` | Mechanical + LLM trajectory audit (`trajectory-audit {slug} ({len(episodes)} episodes)`). |
| `scripts/bfcl_perturbed_twin.py` | BFCL perturbed-twin driver (`bfcl-twin {model} n={N}`). |

The canonical client surface is the Python `with Job("label") as job:`
context manager. Inside the block: `bar = job.bar(total=N, label="...")`
for progress bars, `job.log("...")` for one-line status, and the
contextmanager's `__exit__` reports completion (or exception). See the
spec for the full API.

## The shim — base install no longer carries `jobs-status` as a hard dep

`packages/lab-core/src/lab/core/_jobs_shim.py` (added by audit P1.4)
imports `jobs_status` if available; if not, it provides a no-op `Job`
class with the same surface area. The shim exists so the public
`agent-lab` repo (flipped public 2026-06-10) can be cloned and run by
external users who have never heard of jobs-status.

The base `lab` install does not pull `jobs-status` as a hard
dependency. It is declared under `[project.optional-dependencies]
jobs-status` in `pyproject.toml`. Installing with
`uv sync --extra jobs-status` from inside m-box wires the real client;
a vanilla external clone gets the no-op shim transparently.

The shim is the contract. Adding a new long-running script: import
`from lab.core._jobs_shim import Job` (not `from jobs_status import Job`
directly) so the no-op behavior is preserved for external clones.

## How to opt out

- `GPUW_DISABLE_JOBS_STATUS=1` — gpuw worker jobs honor this and skip
  the auto-wrapper. Set it when a worker is producing too much noise
  on the TUS, or when running under a profiler where the extra IPC
  matters.
- Removing the `with Job(...)` block entirely from a script suppresses
  publication unconditionally. Reserved for scripts that genuinely
  finish in <2 seconds where progress is meaningless.

## Verifying the wire is live

Launch the TUI (`jobs-status` attaches/creates the `jobs-status` tmux
session) and run any of the wired drivers — a card should appear within
a beat. The TUI not appearing means either:

1. The TUI session isn't running (start it: `jobs-status`).
2. The script imports `from jobs_status import Job` directly instead of
   going through `lab.core._jobs_shim` — fix the import.
3. `GPUW_DISABLE_JOBS_STATUS=1` is set in the calling environment.

## Public-repo caveat

`jobs-status` is a private m-box workstation tool. The contract is
documented here; the implementation is not part of `agent-lab`.
External contributors cloning the public repo will get the no-op shim
and will see no behavioral difference — every `Job(...)` and `.log()`
and `.bar()` call short-circuits to a no-op. The `[jobs-status]` extra
is intentionally absent from the published `pyproject.toml` consumed
externally; it only resolves inside m-box.
