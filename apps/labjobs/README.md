# labjobs-tui — durable job board (v2)

TUI for the labjobs v2 **durable semantic job registry** (ADR-077). Rebuilt on
the house crew/council TUI pattern: a Textual 8.x app in its own venv that reads
Postgres db `lab` directly (source of truth) and folds in the Valkey `labjobs:*`
live layer. It does **not** import `lab.platform.labjobs` — `data.py` re-implements
`dsn()` / `redis_url()` and queries the `labjob` / `labjob_event` tables with
short-lived `psycopg.connect(dsn(), connect_timeout=3)` calls.

## What it shows

Four regions + a substrate status bar:

1. **Jobs** (60%, top-left) — a `DataTable` of registered jobs: title, kind,
   issuer, status, progress, eta, gpu, age. Sorted running → paused → queued →
   terminal-uncleared, then recency. Unregistered pueue tasks (`kind=unregistered`)
   render dim-red at the bottom — a visible gate-evasion signal, not a normal card.
2. **Detail** (40%, top-right) — the job card for the cursor row: description,
   issuer + schedule, cross-linked links (`EXP-NNN` / `F-NNN` / `ADR-NNN` /
   `pueue#N` / short SHAs colored), a Textual `ProgressBar` per bar (live from
   Valkey, PG `progress` snapshot fallback), resource line, error tail on failure.
3. **Event stream** (55%, bottom-left) — `labjob_event` history + live
   `labjobs:events` (survives TUI restarts, unlike v1).
4. **Job log** (45%, bottom-right) — the selected job's Valkey text boxes.

Status colors: running = yellow, queued = cyan, paused = magenta, done = green,
failed = bold red, terminated = dim red, stale badge = dim yellow, cleared = dim.

## Refresh model (crew-identical)

3 s Postgres poll = source of truth; a daemon `labjobs:events` listener thread
triggers a prompt refresh via `call_from_thread`; a 5 s supervisor restarts a
dead listener; a down Valkey degrades to poll-only silently (shown in the bar).

## Keys

`r` refresh · `x` clear job · `X` clear all done · `K` terminate · `p` pause /
`P` resume · `enter` full card · `f` filter by kind · `g` jump to GPU holder ·
`q` quit.

## Launch

    cd apps/labjobs && uv run labjobs-tui        # or: .venv/bin/labjobs-tui
    labjobs-tui --check                          # headless probe: PG / labjob table / Valkey
    labjobs-tui --help

Env: `LABJOBS_PG_DSN`, `LAB_PG_DSN`, `LABJOBS_REDIS_URL`, `LAB_REDIS_URL`,
`LAB_VALKEY_PASSWORD`. Via the `lab-tui` composite the window is `labjobs`.

The v2 client library (`lab.platform.labjobs.Job` / `~/scripts/labjobs.sh`) and
the `labjobsd` daemon live in the engine package, not here.
