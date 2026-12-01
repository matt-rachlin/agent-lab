---
doc_id: labjobs-runbook
title: 'labjobs v2 — operate + debug runbook'
zone: lab
kind: runbook
status: active
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
tags: [lab, runbook, observability, jobs, labjobs, dispatch, postgres, valkey]
depends_on:
- kind: doc
  target: adr-077-labjobs-v2
---

# labjobs v2 — operate + debug runbook

## What it is (1 paragraph)

**labjobs** is the lab's durable semantic job registry: every heavy unit of work
(a sweep, a pipeline run, a scheduled agent run, a model load) is one **card**
with identity, kind, description, issuer, links, and a full lifecycle — from
dispatch to an *explicit* clear. Postgres db `lab` (tables `labjob` +
`labjob_event`) is the **source of truth**; Valkey (`labjobs:*`) is a fail-soft
**live layer** (bar/box updates, heartbeats, the `labjobs:events` firehose Heddle
reads). A single daemon `labjobsd` reconciles pueue state, snapshots progress,
reaps stale jobs, delivers callbacks, and enforces retention. Both stores are
fail-soft: a workload never crashes because labjobs is down. Design + rationale:
[ADR-077](../adr/ADR-077-labjobs-v2.md).

## Client contract

### Python — `lab.platform.labjobs`

```python
from lab.platform.labjobs import Job, CrewMsg

with Job.submit(
    title="EXP-078 fault sweep", kind="experiment",
    description="128-cell fault sweep; grounds H2/H3.",
    links={"exp": "EXP-078"}, est_seconds=5400,
    callback=[CrewMsg("opal-walrus")],
) as job:
    bar = job.bar("cells", total=128)
    for cell in cells:
        job.wait_if_paused()
        ...
        bar.advance(message=cell.slug)   # or bar.fail(...) on a failed cell
        job.log(f"cell {cell.slug} ok")
```

- `Job.adopt()` takes over a job registered upstream (env `LABJOBS_JOB_ID`); the
  adopter becomes the lifecycle owner (`queued → running` on enter). This is how
  a dispatched child inherits its dispatch-time card — **one card, queue→done**.
- `Job(label=...)` / `Job.attach(...)` are v1 shims — still present, time-boxed for
  deletion at ADR-077 phase 5. Don't write new code against them.
- `job.set_link("mlflow_run", run_id)` records a cross-link once known.
- `current_job()` returns the active job (contextvar) — used by the GPU-lease
  holder stamp.

**You rarely hand-wire this.** `ExpRun` already owns a `Job` (adopts
`LABJOBS_JOB_ID` or submits an `experiment` job, drives a `cells` bar when
`total_cells=` is passed, and links the MLflow run). `dispatch()` /
`~/scripts/lab-dispatch` register the job and inject `LABJOBS_JOB_ID` for you.

### Bash — `~/scripts/labjobs.sh`

`source ~/scripts/labjobs.sh` then `lj_submit --title ... --kind ...`,
`lj_bar_create/update/fail/done`, `lj_log`, and the terminal verbs
`lj_job_done` / `lj_job_fail` / `lj_job_terminate`, plus
`lj_install_default_traps`. When `LABJOBS_JOB_ID` is already exported (a
lab-dispatch pre-minted card), `lj_submit` ADOPTS it instead of minting a
second card. Both bash chokepoints (`~/scripts/lab-dispatch --bash` and
`lab.platform.dispatch.dispatch_bash`) accept `lj_submit` (and still the
deprecated `js_job_start` alias, and the `LAB_GATES: exempt=` / `LABJOBS_EXEMPT`
markers). `~/scripts/jobs-status.sh` is a one-line deprecation shim.

The 5 s heartbeat subshell **polls its owner and exits when the owner dies**, so
a job killed outside the traps (`kill -9` on the tree, a crashed session, a
logout) stops heartbeating within one interval and its hash TTLs out — no
immortal card. Before that guard, a disowned loop kept a dead job's hash warm
indefinitely and the daemon read it as life: 37 zombies on 2026-07-15. Still
prefer `lj_job_terminate` so the card reaches a terminal state promptly rather
than via the stale reaper.

### CLI — `labjobs`

`list [--all|--cleared|--kind]`, `show <id>`, `wait <id> [--timeout <s>]`
(exit 0 done / 1 failed / 2 terminated / 3 timeout; one line per transition —
`Monitor`-friendly), `clear <id> | --done [--older-than <dur>]`,
`terminate <id>`, `pause <id>`, `resume <id>`, `submit ...` (prints the job_id;
`--running` for self-executing jobs; the bash/one-liner entry),
`finish <id> --status done|failed|terminated [--error ...]` (terminal
transition for external issuers), `link <id> k=v ...` (merge cross-links, e.g.
`pueue_task=341`), `adopt [id]` (flip a dispatch-pre-minted card to running;
defaults to `$LABJOBS_JOB_ID`), `doctor`, `tui` (execs `labjobs-tui`). Note:
`doctor`'s Valkey line reflects the CALLING process's connection; the daemon
logs its own live-layer state to the journal (`journalctl --user -u labjobsd`)
and retries a dead Valkey every 30 s.

## Issuer lifecycle contract — register → callback → harvest → clear

An **issuer** (a Claude session, an orchestrating agent, a timer) owns the whole
lifecycle of the jobs it starts:

1. **register** — the job is created at dispatch/submit time (`queued`), issuer
   resolved from `$CLAUDE_CODE_SESSION_ID` → crew name.
2. **callback** — on entry to any terminal state, `labjobsd` delivers the job's
   `callback` **exactly once** (crew-msg by default for session issuers; also
   `ntfy` / `publish` / constrained `command`). Complementary: `labjobs wait
   <id>` blocks and prints per-transition lines.
3. **harvest** — the issuer reads the results (trace, MLflow run, patches, …).
4. **clear** — the issuer runs `labjobs clear <id>` (or the TUI `x`). **Nothing
   auto-vanishes**: terminal jobs stay on the board until cleared, so an
   accumulating board is a visible signal that an issuer broke its contract.
   Cleared rows stay queryable (`labjobs list --cleared`) for 90 days.

Safety valve for abandoned boards: `labjobs clear --done --older-than 7d`.

## The daemon — `labjobsd`

One systemd **user** service, `labjobsd.service`
(`ExecStart=/data/lab/code/.venv/bin/labjobsd`, `Restart=on-failure`, `Nice=10`).
Subsystems (each try/except-isolated, fail-soft per tick):

| Subsystem | Does |
|---|---|
| presence | holds `labjobs:tui:alive` (v1-client back-compat) |
| pueue join | joins `pueue status --json` onto `links.pueue_task`; drives `queued→starting→terminated`; flags **unregistered** tasks; stops orphan `lab-pueue-<id>` containers |
| snapshotter | folds Valkey bar/box state into `labjob.progress` (≤1/5 s) so PG alone renders a board |
| reaper | derived-stale (heartbeat > 30 s) → `failed('heartbeat lost')` only once the process is provably gone (> 10 min + pid/host/pueue cross-check) |
| callbacks | delivers terminal callbacks once (PG `callback_delivered_at` guard) |
| retention | purges `cleared_at < now()-90d` (events cascade) |
| reconciliation | Valkey-only jobs (PG was down) backfilled to PG on recovery; running PG jobs re-published to Valkey on its recovery |

Manage: `systemctl --user {status,restart} labjobsd.service`;
`journalctl --user -u labjobsd.service -f`.

## Degradation modes

| Down | What still works | What degrades |
|---|---|---|
| **Valkey** | All lifecycle (register / transitions / clear) lands in PG; TUI polls PG (3 s) for the board + `progress` snapshot. | Live bar/log push, `labjobs:events` firehose, Heddle's live adapter, cooperative pause. Silent `_safe` degrade; `doctor` shows it. |
| **Postgres** | The client runs Valkey-only with a one-shot stderr warning + `degraded=true`; bars/logs/heartbeats still push; the TUI renders from Valkey. `labjobsd` backfills PG on recovery. | Durable identity/audit/retention/callbacks until PG returns. |
| **labjobsd** | The client still registers + updates jobs (PG + Valkey); the TUI still renders PG + Valkey truth. | pueue-join transitions, stale-reaping, callback delivery, progress snapshotting, retention — all stall until the daemon restarts. |

`labjobs doctor` reports PG / Valkey / `labjobsd` liveness / pueue socket
(crew-doctor style).

## The unregistered-pueue-task tripwire

Registration is the law for heavy work (ADR-077 §6). A pueue task with **no**
registered labjob is surfaced by `labjobsd` in a dedicated **"unregistered"**
board section (`dim red`) — gate evasion is made *visible*, not blended into the
normal cards. If you see one: the script was `pueue add`-ed directly instead of
through `~/scripts/lab-dispatch` / `lab.platform.dispatch` (which register + inject
`LABJOBS_JOB_ID`). Fix the dispatch path, don't hand-mint a card.

## Retention

Terminal jobs persist until cleared. Cleared rows + their `labjob_event` history
stay queryable for **90 days**, then `labjobsd` purges them hourly. Nothing is
TTL'd off the board behind your back (the v1 60-s-TTL amnesia is gone).

## Troubleshooting

| Symptom | Likely cause | Action |
|---|---|---|
| Board empty but sweeps running | Valkey down AND TUI can't reach PG | `labjobs doctor`; `systemctl --user start valkey` (host) / check PG DSN |
| Job stuck `queued`, task is Running | `labjobsd` down (no pueue-join) | `systemctl --user restart labjobsd.service` |
| Terminal job never sent its callback | `labjobsd` down, or bad callback spec | `journalctl --user -u labjobsd`; check `labjob_event` for `callback.error` |
| Card in `dim red` "unregistered" section | task `pueue add`-ed outside the dispatch chokepoint | re-dispatch via `lab-dispatch` / `dispatch()` |
| `job runs Valkey-only (labjobsd will reconcile)` on stderr | PG unreachable at submit | check PG; the daemon backfills on recovery — not fatal |
| Board keeps growing | issuers not clearing (broken contract) | `labjobs clear <id>`; bulk `labjobs clear --done --older-than 7d` |
| Two cards for one experiment | stale v1 mirror still running | it is retired — stop any leftover `lab_pueue_mirror` / `jobs-status-board` unit |
| GPU holder shows as unattributable | lease taken with no `current_job()` | wrap the loader in an `ExpRun`/`Job` so `with_gpu_for` can stamp the holder |
| `lab-dispatch` refuses a correct v2 script: "no `Job(...)` instantiation found" / "no `bar.update(...)` call inside a loop" | the labjobs lint matcher (`scripts/lint_lab_gates.py`) only recognises the `Job(...)` ctor + `bar.update(...)`; it does **not** yet match the v2 `Job.submit(...)` / `bar.advance(...)` forms this runbook teaches | prefer `ExpRun(...)` (accepted outright, and the right answer for any sweep); for a non-sweep, use `bar.update(...)` or exempt with `# LAB_GATES: exempt=labjobs reason=...`. Verified 2026-07-15 — gate lags the client API |
