---
doc_id: labjobs-v2-implementation-2026-07-15
title: labjobs v2 — module design + implementation plan
zone: lab
kind: plan
status: active
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
tags: [lab, plan, labjobs, observability, dispatch]
depends_on:
- kind: doc
  target: adr-077-labjobs-v2
---

# labjobs v2 — module design + implementation plan

Executes ADR-077. This doc pins the module-level design (file tree, signatures,
behavioral details the ADR leaves open) and the build phases. Branch:
`labjobs-v2` (worktree `.claude/worktrees/labjobs-v2`); single-committer.

## 1. Module design

### 1.1 Engine package — `packages/lab-platform/src/lab/platform/labjobs/`

```
labjobs/
├── __init__.py     # exports: Job, Bar, TextBox, JobTerminated, current_job,
│                   #          CrewMsg, Ntfy, Publish, Command (callback specs)
├── _protocol.py    # SINGLE source: channel/key names, event types, statuses,
│                   #   redis_url(), new_job_id() (stdlib ULID, 26-char Crockford)
├── _store.py       # PG via lab.core.pg_pool (crew _store pattern, raw psycopg3,
│                   #   dataclass rows, explicit commit): submit_job, adopt_info,
│                   #   set_status, set_progress, set_links, heartbeat, get_job,
│                   #   list_jobs(cleared=False), clear_job, append_event,
│                   #   events_since, undelivered_terminal, mark_callback_delivered,
│                   #   stale_candidates, purge_cleared, ensure_schema
├── _live.py        # fail-soft Valkey layer (_Redis + _safe disable-on-first-
│                   #   failure): job hash/SET upkeep, bar/box writes, publish,
│                   #   heartbeat, control subscribe
├── _client.py      # Job / Bar / TextBox; threads (heartbeat, control listener);
│                   #   pause Event + wait_if_paused(); v1 shims
├── _callbacks.py   # normalize + deliver: publish | crew-msg | ntfy | command
├── _daemon.py      # labjobsd main loop (§1.4)
└── cli.py          # typer CLI (§1.5)
```

`pyproject.toml` of lab-platform gains
`[project.scripts] labjobs = "lab.platform.labjobs.cli:main"`,
`labjobsd = "lab.platform.labjobs._daemon:main"`.

Client API (final):

```python
Job.submit(*, title, kind="adhoc", description=None, links=None,
           est_seconds=None, callback=None, resources=None, issuer=None,
           job_id=None, meta=None) -> Job          # context manager
Job.adopt(job_id=None) -> Job    # env LABJOBS_JOB_ID / JOBS_STATUS_JOB_ID;
                                 # adopter becomes lifecycle owner (queued→running on enter)
Job(label, ...)                  # v1 shim → submit(title=label, kind="adhoc")
Job.attach(job_id, label)        # v1 shim → adopt(job_id) without lifecycle ownership
job.bar(name, total) -> Bar      # Bar.update/advance/fail/complete (v1-compatible)
job.box(name="log") / job.log(line)
job.set_link(key, value)         # e.g. mlflow_run once known
job.wait_if_paused()             # blocks while paused; publishes transitions
job.pause_requested: bool
current_job() -> Job | None      # contextvar
```

Write-path split: **PG on lifecycle** (submit / status transitions / links /
clear + `labjob_event` rows), **Valkey on hot path** (bars, boxes, heartbeat,
`labjobs:events` publish). PG failure → stderr warning once, `degraded=true`
in the Valkey hash, keep running Valkey-only (daemon reconciles). Valkey
failure → `_safe` silent degrade, PG lifecycle still lands. Both down → no-op
(never crash the workload).

Heddle/back-compat: the Valkey job hash keeps the v1 field `label` (= title)
plus v1 keys/TTLs unchanged; new fields (`title`, `kind`, `descr`, `issuer`)
are additive. Events keep v1 types; new `job.update {status}` added. Control
actions: `terminate` (v1), `pause`, `resume`.

### 1.2 Migration — `packages/lab-core/src/lab/migrations/024_labjobs_durable.sql`

Exactly the DDL in ADR-077 §Schema, plus the crew-style guarded grants:
`SELECT, INSERT, UPDATE` on `labjob`, `labjob_event` + sequence usage to
`lab_agent_runtime`; `schema_migrations` self-record. Idempotent.

### 1.3 Status machine (authoritative)

`queued → starting → running ⇄ paused → done | failed | terminated`.
Client `__enter__`: submit→`running` directly for self-submitted jobs
(`starting` is only used by adopted/dispatched jobs between adopt and first
heartbeat). Illegal transitions are ignored with a `labjob_event`
`transition.rejected` row (never raise into the workload). `stale` is derived
(heartbeat age > 30 s) — never stored in `status`.

### 1.4 Daemon — `labjobsd` (one loop, 2 s tick; each subsystem try/except-isolated)

1. presence: `SETEX labjobs:tui:alive 10 labjobsd` every 3 s (v1-client compat).
2. pueue join: `pueue status --json` every 3 s (handle string AND object
   status shapes — memory: pueue≥3); join on `links.pueue_task`; drive
   `queued→starting` (task Running, job still queued), `→terminated` (killed),
   `→failed` (task failed AND job never reached terminal itself). Unregistered
   pueue tasks → upsert `labjob` rows `kind='unregistered'`, `issuer='pueue'`,
   auto-cleared (`cleared_by='labjobsd'`) when the task leaves pueue. Orphan
   `lab-pueue-<id>` container check kept from v1 mirror (`podman ps` name scan,
   stop + event on orphan).
3. snapshotter: fold Valkey bars/boxes → `labjob.progress` jsonb
   (`{"bars": {name: {current,total,failed,message}}, "log_tail": [...5]}`)
   ≤1/5 s per job + on every observed status transition.
4. reaper: running/starting + heartbeat > 30 s → stale (derived; event row
   once); > 10 min AND pid/host provably gone (same-host `kill -0` / pueue says
   not running) → `failed('heartbeat lost')`.
5. callbacks: PG rows in terminal status with `callback IS NOT NULL AND
   callback_delivered_at IS NULL` → deliver each spec, then stamp. Command
   kind: argv[0] realpath must be under `/data/lab/code/scripts/` or
   `~/scripts/`; 60 s timeout; no shell. Global option:
   `LABJOBS_NTFY_ON_FAIL=<topic>` daemon-level push for any `failed` job.
6. retention: hourly — purge `cleared_at < now()-90d` (events cascade).
7. reconciliation: Valkey job hashes with no PG row → insert (`degraded`);
   running PG rows with no Valkey hash and fresh heartbeat → republish hash.

### 1.5 CLI — `labjobs`

Typer, crew-CLI shape (`no_args_is_help=True`, deferred imports):
`list [--all|--cleared|--kind]`, `show <id>`, `wait <id> [--timeout]`
(exit 0 done / 1 failed / 2 terminated / 3 timeout; one line per transition —
Monitor-friendly), `clear <id>|--done [--older-than]`, `terminate <id>`,
`pause <id>`, `resume <id>`, `submit` (prints job_id; `--title --kind
--description --link k=v --est --callback-crew <name> --callback-ntfy <topic>
--pueue-task <n>` — the bash/dispatch entry), `doctor` (PG / Valkey / labjobsd
liveness / pueue socket), `tui` (execv `apps/labjobs/.venv/bin/labjobs-tui`).

### 1.6 TUI — `apps/labjobs/` (rebuilt in place)

Package `labjobs_tui` (`src/labjobs_tui/{app.py,data.py,__main__.py,__init__.py}`),
launcher `labjobs-tui = "labjobs_tui.app:main"`, deps `textual>=8,<9`,
`rich>=14.2,<15`, `psycopg[binary]>=3.2`, `redis>=5.0` + the `[tool.uv]`
constraint block (ISLAND-8, copy crew). **No `lab.*` imports** — `data.py`
re-implements `dsn()`/`redis_url()` (crew `data.py` pattern) and queries
`labjob`/`labjob_event` directly; bars read live from Valkey with PG
`progress` fallback. Refresh: 3 s PG poll + `labjobs:events` listener thread
(`call_from_thread`) + 5 s listener supervisor. Layout, colors, keybindings:
ADR-077 §7 verbatim (crew CSS conventions: `$accent` solid borders, section
titles bold accent, `$text-muted` status bar, zebra DataTables). ETA: EWMA of
bar rate (α=0.3) once ≥5% progress, else `est_seconds`. `--check` headless
probe. `main()` accepts `--help/--check`.

### 1.7 Chokepoints

- `lab.platform.dispatch.dispatch()` / `dispatch_bash()`: after `pueue add`,
  `labjobs submit`-equivalent (direct `_store` call) with kind heuristic
  (`exp*.py`→experiment, else adhoc; overridable via new kwargs
  `title/kind/description/est_seconds/callback`), `links.pueue_task`, issuer
  from `$CLAUDE_CODE_SESSION_ID`→crew name if resolvable; then injects
  `LABJOBS_JOB_ID=<id>` into the pueue task env wrapper. `~/scripts/lab-dispatch`
  mirrors via `labjobs submit` CLI (new flags `--title --kind --descr --est`).
- `ExpRun`: `__enter__` → `Job.adopt()` if `LABJOBS_JOB_ID` set, else
  `Job.submit(kind="experiment", title=f"{exp_slug}:{run_label}",
  description from params, links={"exp": exp_slug})`; sets
  `links.mlflow_run` once the MLflow run opens; optional ctor arg
  `total_cells: int | None` creates the `cells` bar (total updatable);
  `record_cell` advances it (+`fail()` on cell error field); `__exit__`
  completes/fails the job. New ctor args are keyword-only, defaulted — no
  existing caller breaks.
- `lab.platform.gpu_coordination.with_gpu_for`: on acquire, stamp
  `resources.gpu=true`, `meta.gpu_holder=<tag>` onto `current_job()` (PG +
  hash); WARNING log if no current job.
- `scripts/lint_lab_gates.py` `_check_labjobs`: pass if `ExpRun(` present
  (labjobs now implied), else v1 rule (Job + bar + update-in-loop).
- `scripts/lab_pueue_mirror.py`: **deleted** (daemon absorbs); its systemd
  service + the lab-dispatch autostart block removed.

### 1.8 Host integration (outside repo)

- `~/scripts/labjobs.sh`: v2 bash client — `lj_submit` (wraps `labjobs submit`,
  exports `_LJ_JOB_ID`), `lj_bar_create/update/fail/done`, `lj_log`,
  `lj_done/fail/terminate` (terminal verbs also hit PG via CLI),
  `lj_install_default_traps`; `js_*` aliases → `lj_*` for the window.
  `~/scripts/jobs-status.sh` → one-line deprecation shim sourcing labjobs.sh.
- `~/scripts/labjobs`: replaced — now execs repo CLI
  (`/data/lab/code/.venv/bin/labjobs "$@"`); TUI via `labjobs tui`; lab-tui
  composite window command updated accordingly.
- systemd user units: `labjobsd.service` (WorkingDirectory=/data/lab/code,
  `ExecStart=/data/lab/code/.venv/bin/labjobsd`,
  `EnvironmentFile=/data/lab/code/.env`, Restart=on-failure, Nice=10).
  Disable `jobs-status-board.service` + `lab-pueue-mirror.service`.
- steward: `scripts/steward_daily_run.sh` registers kind `agent-run` card
  (title "steward daily", schedule meta) via `labjobs submit` + exports
  `LABJOBS_JOB_ID` into the container env file path used today.
- gpuw (`~/code/experimental/gpuw`): worker auto-wrap switches from legacy
  `jobs_status` to a **vendored thin v2 client** (stdlib + redis, Valkey-only;
  m-box side registers PG row via `labjobs submit` where available) — minimal
  diff, keeps laptop worker functional; kind `pipeline`.
- skill: `~/.claude/skills/wire-jobs-status/` rewritten for v2 API (name kept
  for muscle memory; content teaches `lab.platform.labjobs` + `lj_*`).
- CLAUDE.md updates: global `## Observability — labjobs` section rewritten
  (v2 usage, card requirement, callback + wait, clearing contract); lab
  CLAUDE.md conventions bullet updated; fleet agent docs mentioning
  jobs-status (`lab-sweep-dispatcher` etc.) re-pointed.
- `docs/runbooks/labjobs.md`: operate/debug runbook (doctor, daemon, schema,
  degradation modes). `apps/README.md` + `docs/runbooks/lab-tui.md` rows updated.

## 2. Phases

| # | What | Who | Depends |
|---|---|---|---|
| P0 | ADR accepted + this plan | done | — |
| P1a | migration + engine package + CLI + daemon + tests | implementer agent | P0 |
| P1b | TUI rebuild | implementer agent (parallel) | P0 (schema frozen in ADR) |
| P2 | chokepoints (dispatch/ExpRun/gpu/lint/mirror-delete) + runbook | implementer agent | P1a |
| P3 | host integration (§1.8) | main session | P1a |
| P4 | gates (`just check` in worktree, `UV_PROJECT_ENVIRONMENT=/data/lab/code/.venv`), commit(s), merge → main | main session | P1–P3 |
| P5 | deploy: `psql -d lab -f …024…`, `uv sync` app venv, systemd swap, smoke | main session | P4 |
| P6 | full e2e verification (sonnet agent): lifecycle, dispatch, ExpRun, gpu, callbacks, TUI, Heddle seam, unregistered-task tripwire | verifier | P5 |

Known worktree pitfalls (memories, apply throughout): mypy hook needs
`UV_PROJECT_ENVIRONMENT=/data/lab/code/.venv`; mypy INTERNAL ERROR → retry
`--cache-dir $TMPDIR`; satisfy mypy AND pyright (LiteralString/SQL standoff:
suppress on the non-erroring channel); PEP 420 — no `src/lab/__init__.py`.
