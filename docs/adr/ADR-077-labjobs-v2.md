---
doc_id: adr-077-labjobs-v2
title: 'ADR-077: labjobs v2 — durable semantic job registry + board (rebuild)'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
tags: [lab, adr, observability, jobs, labjobs, dispatch, postgres, valkey, tui, nygard]
depends_on:
- kind: doc
  target: adr-069-cross-session-coordination
- kind: doc
  target: adr-071-heddle-absorbs-loom
- kind: doc
  target: adr-039-agent-containerization-invariant
---

# ADR-077: labjobs v2 — durable semantic job registry + board (rebuild)

Status: accepted (2026-07-15). Supersedes the labjobs v1 stack (the
`lab.platform.labjobs` pub/sub client, the `jobs-status:*` legacy namespace and
clients, `apps/labjobs` v1 TUI, `board.py` presence daemon, and
`scripts/lab_pueue_mirror.py` as a card-minting mirror) and the original spec
`~/docs/specs/2026-05-28-jobs-status-spec.md`. Ratified when: a sweep, a
generative pipeline run, and a scheduled agent run all appear as single semantic
cards in the new TUI; survive a Valkey restart; deliver a completion callback;
and remain on the board until explicitly cleared.

## Context

labjobs v1 is a progress *display*, not a job *registry*, and the difference is
now the pain:

1. **Purely ephemeral.** State is Valkey hashes with a 60 s TTL kept alive by a
   5 s heartbeat, plus in-memory TUI view state. There is no persistence of any
   kind: a Valkey blip erases the board, a crashed client's job silently
   vanishes after 60 s, and nothing can be audited after the fact. "Keep the
   job until its issuer clears it" is unimplementable on this substrate.
2. **No job identity.** A "job" is *a process with a progress bar*. The pueue
   mirror mints a second card (`pueue-<task_id>`) beside the script's own card,
   so one experiment renders as two unrelated rows — the direct cause of the
   messy board. Experiments, pipeline runs, and agent runs have no kind, no
   description, no links, no estimate: the card cannot say *what the work is*.
3. **Half-finished migration sprawl.** Two live namespaces (`labjobs:*` +
   `jobs-status:*`), two bash clients, two Python packages (gpuw still imports
   legacy `jobs_status`; the `wire-jobs-status` skill still teaches it), and
   four drifting copies of `_protocol.py`/`_state.py`.
4. **Aspirational docs.** `Job.tag()`, source-grouping, and artifact-linked
   rows are documented but never built; the TUI compensates for the fragile
   pub/sub-only design with bolted-on watchdogs, re-hydrate loops, and a
   ghost-TUI health checker.
5. **Tracking is disjoint.** pueue state, `ExpRun` persistence (trace/MLflow),
   and `run_agent` audit (`agent_action_log`) never meet in one store — they
   meet only visually, in Heddle's fleet indexer. `ExpRun` has *zero* labjobs
   wiring today; the two "must-use" lint gates are satisfied by hand-wiring
   both, per script.
6. **No completion contract.** There is no way for an issuer (a Claude session,
   an orchestrating agent, a timer) to be told "your job finished" — issuers
   poll pueue or grep logs.

Meanwhile crew (ADR-069) proved the substrate pattern this zone now standardizes
on: **Postgres db `lab` as source of truth, Valkey as an optional fail-soft live
layer, a Textual TUI in its own venv reading PG directly**. Heddle (ADR-071)
already consumes the `labjobs:*` Valkey keys via `LabjobsAdapter`, so the wire
contract has an external consumer to keep satisfied.

## Decision

Rebuild labjobs as a **durable semantic job registry** (package
`lab.platform.labjobs`, CLI `labjobs`, daemon `labjobsd`, TUI `labjobs-tui`),
scoped to the lab zone. Seven load-bearing decisions:

### 1. Durable-first substrate (crew pattern)

All job *identity and lifecycle state* lives in Postgres db `lab` (tables
`labjob` + `labjob_event`, migration `024_labjobs_durable.sql`). Valkey keeps
the `labjobs:*` namespace as the **live layer only**: high-frequency bar
updates, log lines, heartbeats, and pub/sub push to the TUI/Heddle. Every
Valkey call is fail-soft (disable-on-first-failure, the shared `_safe`
pattern); a down Valkey degrades to PG-poll-only, visibly (`labjobs doctor`),
never fatally. A down Postgres degrades the *client* to Valkey-only with a
loud stderr warning and a `degraded` flag; `labjobsd` reconciles Valkey → PG
when Postgres returns. Jobs therefore survive Valkey restarts, client crashes,
and box reboots.

Division of labor per field class:

| Data | Store | Cadence |
|---|---|---|
| identity, card, status transitions, callback, links | PG (`labjob`) + event row | on change |
| bar counters, log lines, heartbeat | Valkey hashes/lists (TTL as v1) | per update |
| progress snapshot (`progress` jsonb) | PG, written by `labjobsd` | throttled, ≤1/5 s per job, and on every status transition |
| lifecycle audit | PG (`labjob_event`) | on transition |

### 2. Semantic job identity — the job is the work, not the pueue task

A job is registered as **what it is**: `kind ∈ {experiment, pipeline,
agent-run, service, adhoc}` (extensible via plain text; these five are the
recognized renderers). The pueue task id, container name, MLflow run, EXP
slug, trace path, gpuw job id, and Heddle run id are **links on the job**, not
sibling cards. Registration requires the card payload up front:

- `title` (required, ≤80 chars — what the board shows)
- `kind` (required)
- `description` (required for kind ≠ adhoc — one paragraph: what this run is
  doing and why)
- `issuer` (auto-resolved: crew session name via `$CLAUDE_CODE_SESSION_ID`,
  else `timer:<unit>`, else `user:<login>`; overridable)
- `links` (jsonb: `exp`, `pueue_task`, `mlflow_run`, `container`,
  `trace_path`, `gpuw_job`, `heddle_run`, `adr`, free-form)
- `est_seconds` (optional initial wall-clock estimate; refined live, §6)
- `callback` (optional, §4)
- `resources` (optional declared footprint: `{gpu: bool, vram_mb, ram_gb}` —
  drives the board's resource column and the GPU-lease cross-check)

**The pueue mirror stops minting cards.** `labjobsd` (§5) instead *joins*
pueue state onto registered jobs via the `pueue_task` link (a queued task
flips its job `queued → starting → running`; a pueue kill flips it
`terminated`). A pueue task with **no** registered job is surfaced in a
dedicated "unregistered" board section as a violation, not as a normal card —
making gate evasion visible instead of blending it in.

### 3. Full lifecycle, explicit ownership, explicit clearing

Status machine (PG `status` column; every transition appends a
`labjob_event` and publishes `job.update`):

```
queued → starting → running ⇄ paused → done
                       │               failed
                       └────────────── terminated
```

- `queued` — registered at dispatch time, not yet executing (pueue-queued,
  timer-armed, or awaiting GPU lease).
- `starting` — process alive, pre-first-heartbeat (container pull, model load).
- `running` / `paused` — `paused` is cooperative: a `pause` control message
  sets a flag; clients honor it at their next checkpoint via
  `job.wait_if_paused()` (sweeps: between cells). Queued jobs pause via
  `pueue pause`. Pause is best-effort, never preemptive.
- Terminal: `done`, `failed` (carries `error`, ≤2000 chars + last log tail),
  `terminated` (user/issuer kill via control channel, or pueue kill observed).
- **Derived, not stored as status:** `stale` (running + heartbeat older than
  30 s — rendered as a badge; `labjobsd` flips truly-dead stale jobs to
  `failed(error="heartbeat lost")` after 10 min, mirroring the crew reaper's
  transcript-mtime philosophy: absence of heartbeat is *unknown*, not death,
  until the process is provably gone — it cross-checks pid/host and the pueue
  task before declaring).

**Retention: nothing auto-vanishes.** Terminal jobs stay on the board until
**cleared** — `cleared_at`/`cleared_by` set by (a) the user (TUI `x` / `labjobs
clear <id>`), or (b) the issuing agent, which owns the full lifecycle: it
registers the job, receives the completion callback, harvests results, then
clears. Cleared jobs disappear from the board but stay queryable
(`labjobs list --cleared`) for 90 days, then `labjobsd` purges rows +
events. A safety valve `labjobs clear --done --older-than 7d` exists for
abandoned boards, and the TUI shows a count-of-uncleared badge so an
accumulating board is a visible signal that an issuer broke its contract —
by design, not a nuisance to be auto-swept.

### 4. Completion callbacks + a wait verb

`callback` is an optional jsonb field on registration; **`labjobsd` delivers it
exactly once** on entry to any terminal state (`done|failed|terminated`),
recording delivery as a `callback.delivered` / `callback.error` event. Kinds:

- `{"kind": "publish", "channel": "<valkey channel>"}` — publishes the full
  terminal `job.update` JSON. For live in-process waiters.
- `{"kind": "crew-msg", "to": "<name|role|all>"}` — durable crew inbox message
  (`labjobs: <title> → done in 42m — clear with: labjobs clear <id>`).
  The default for Claude-session issuers: survives the session being offline,
  delivered on next start (ADR-069 inbox semantics).
- `{"kind": "ntfy", "topic": "lab-alerts"}` — phone/desktop push via the
  existing ntfy relay. For the human on long runs.
- `{"kind": "command", "argv": [...]}` — `labjobsd` executes the argv with
  `LABJOBS_JOB_ID`/`LABJOBS_STATUS` in env. **Constrained:** argv[0] must
  resolve under `/data/lab/code/scripts/` or `~/scripts/`, runs with a 60 s
  timeout, no shell. This is the hook for chained pipelines (e.g. the mirror's
  old `_auto_analyze` behavior becomes an explicit callback on the sweep job).

Callbacks may be a **list** (e.g. crew-msg + ntfy). Complementing callbacks,
a blocking verb exists for pollers and the Claude `Monitor` tool:

```
labjobs wait <job_id> [--timeout <s>]   # subscribes labjobs:events, PG-poll
                                        # fallback; prints one line per status
                                        # transition; exits 0 done / 1 failed /
                                        # 2 terminated / 3 timeout
```

so a Claude session can arm `Monitor(command="labjobs wait <id>")` and get
exactly the per-transition event stream, covering every terminal state.

### 5. One daemon: `labjobsd`

A single systemd user service replaces the sidecar sprawl (`board.py` presence
daemon, `lab_pueue_mirror.py`, the ghost-TUI health checker's raison d'être).
Responsibilities, all fail-soft per subsystem:

1. **Presence** — holds `labjobs:tui:alive` (kept for client back-compat
   during migration; new clients don't gate on it — registration is durable
   regardless of whether anyone is watching).
2. **pueue join** — polls `pueue status --json` (3 s, handling both pueue ≥3
   status shapes), joins onto `links.pueue_task`, drives
   queued/starting/terminated transitions, flags unregistered tasks,
   detects orphan `lab-pueue-<id>` containers (keeps v1 mirror's orphan check).
3. **Progress snapshotting** — folds Valkey bar/box state into `labjob.progress`
   (throttled) so PG alone can render a meaningful board when Valkey is gone.
4. **Staleness reaping** — the derived-stale → failed promotion (§3), with
   pid/host/pueue cross-check.
5. **Callback delivery** — §4, with the once-only guard in PG
   (`callback_delivered_at`).
6. **Retention** — 90-day purge of cleared rows; `labjob_event` capped
   the same way.
7. **Reconciliation** — on PG recovery, backfills jobs that ran Valkey-only
   while PG was down; on Valkey recovery, republishes live-layer state for
   running jobs.

`labjobs doctor` reports each subsystem (PG / Valkey / labjobsd timer-liveness /
pueue socket), crew-doctor style.

### 6. Registration is the law for heavy work — wired at chokepoints, gated at lint

**Rule:** any workload that (a) takes the GPU lease or loads a model,
(b) is dispatched via lab-dispatch / `lab.platform.dispatch` / pueue,
(c) is a scheduled agent run (timer → pueue → container → `run_agent`), or
(d) runs sustained heavy CPU/RAM work (> ~2 min), **MUST be a registered
labjob** with a full card. Enforcement is layered so script authors mostly
don't hand-wire it:

- **`dispatch()` / lab-dispatch register the job** at enqueue time
  (status `queued`, `links.pueue_task` set, issuer resolved from the
  dispatching session) and export `LABJOBS_JOB_ID` into the task env. The
  child process **adopts** the job (`Job.adopt()` — the v1 `attach` pattern,
  promoted): one card from queue to completion. Card fields come from new
  dispatch flags/args (`--title/--kind/--description/--est/--callback`) with
  sane defaults derived from the script + EXP slug.
- **`ExpRun` owns a Job.** `ExpRun.__enter__` adopts `LABJOBS_JOB_ID` (or
  opens one: kind `experiment`, title from `exp_slug`/`run_label`), creates
  the `cells` bar, and `record_cell` advances it; `links.mlflow_run` is set
  automatically. This closes the two-lints-hand-wired-twice gap: for sweeps,
  satisfying the ExpRun invariant satisfies the labjobs invariant.
- **`with_gpu_for` / `gpu_lease`** stamp `resources.gpu=true` + the holder tag
  onto the current job (via `current_job()`), so the board shows who holds the
  12 GB card; a lease held with *no* current job is logged as a violation.
- **Scheduled runs** (steward et al.): the timer's dispatch script registers
  kind `agent-run` with `links` carrying the container spec + schedule unit;
  `meta.schedule` records the timer cadence so the card reads "daily 07:15".
- **gpuw** switches its auto-wrap import from legacy `jobs_status` to
  `lab.platform.labjobs`, registering kind `pipeline` jobs with the recipe
  name as title and `links.gpuw_job`; the laptop worker publishes to m-box's
  authed Valkey it already subscribes to.
- **Lint gates stay as the backstop.** `lint_lab_gates.py --gate labjobs`
  updates to accept *either* explicit `Job(...)`+bar-in-loop *or* `ExpRun(...)`
  (which now implies it). The unregistered-pueue-task board section (§2) is
  the runtime tripwire for anything that slips past.

Sub-2-second tools and pure analyzers stay exempt (`# LAB_GATES:
exempt=labjobs reason=...`).

**Time estimation** is two-source: the client's `est_seconds` seeds the ETA;
once a bar has ≥5% progress, an EWMA of bar rate (computed in the TUI/daemon
from Valkey bar history, not by clients) takes over. Cards show
`elapsed / eta (source)` and degrade gracefully to elapsed-only.

### 7. TUI rebuilt in the crew style

`apps/labjobs` is rebuilt on the house TUI pattern (crew/council): **Textual
8.x island** (`textual>=8,<9`, `rich>=14.2,<15`), own venv via uv, package
`labjobs_tui`, launcher `labjobs-tui`; joins the `lab-tui` composite. Like
crew's TUI it **does not import the engine package** — `data.py` talks to PG
with short-lived `psycopg.connect(dsn(), connect_timeout=3)` and duplicates the
tiny protocol constants (the deliberate venv-island trade; the duplication
count drops from four copies to two).

**Refresh model** (crew-identical): 3 s PG poll = source of truth; a daemon
listener thread on `labjobs:events` triggers prompt refresh via
`call_from_thread`; a 5 s supervisor restarts a dead listener; Valkey-down
degrades to poll-only silently.

**Layout — panes + detail, not a card soup:**

- Top `Horizontal`: `#jobs_pane` (60%, `border-right: solid $accent`) — a
  `DataTable(cursor_type="row", zebra_stripes=True)`: title, kind, issuer,
  status, progress (`▰▰▰▱ 62%`), eta, gpu, age. Sorted running → paused →
  queued → terminal-uncleared, then recency. Unregistered pueue tasks render
  in a collapsed bottom group in `dim red`.
- Top-right `#detail_pane` (40%) — the **job card** for the cursor row:
  description, issuer + schedule, links (EXP/MLflow/pueue/container, the v1
  cross-link coloring kept), per-bar Textual `ProgressBar`s (no hand-drawn
  `█░` strings), resource line, error tail when failed.
- Bottom `Horizontal`: `#stream_pane` (55%) — `RichLog` of `labjob_event`
  history + live events (so the stream survives TUI restarts, unlike v1);
  `#log_pane` (45%) — the selected job's text boxes.
- `Header(show_clock=True)`, one-line `$text-muted` status bar echoing the
  keymap + doctor state, `Footer()`. Section titles `$accent` bold; borders
  `solid $accent`. `title="labjobs"`, `sub_title="durable job board"`.

**Status colors** (crew map extended): running=yellow, queued=cyan,
paused=magenta, done=green, failed=**bold red**, terminated=dim red,
stale-badge=dim yellow, cleared=dim.

**Keybindings:** `r` refresh, `x` clear job, `X` clear all done, `K` terminate
(publishes control `terminate`), `p` pause / `P` resume, `enter` expand full
card (ModalScreen), `f` filter by kind, `g` jump to GPU holder, `q` quit
(priority). `--check` headless probe kept for the composite launcher.

## Wire protocol (v2 deltas, Heddle-compatible)

Keys and channel names are **unchanged** (`labjobs:events`,
`labjobs:job:{id}`, `labjobs:bar:{job_id}:{bar}`, `labjobs:box:*`,
`labjobs:control:{job_id}`, `labjobs:jobs`) so Heddle's `LabjobsAdapter` keeps
working unmodified through the migration. Deltas:

- `job.start` payload gains `title, kind, description, issuer, links,
  est_seconds` (v1 `label` kept as alias of `title` for one transition
  window).
- New event `job.update` (status transitions, replaces overloaded
  re-publishes of `job.start`).
- Control actions: `terminate` (kept), `pause`, `resume`.
- The `jobs-status:*` namespace, `~/scripts/jobs-status.sh`, and the legacy
  `jobs_status` package are **retired** at cutover (TUI/daemon stop
  subscribing; files deleted; `wire-jobs-status` skill rewritten against the
  v2 API). One `_protocol.py` lives in the platform package; the TUI carries
  the only sanctioned duplicate.
- Longer-term, Heddle should grow a PG `PollingAdapter` over `labjob` for
  durable fidelity; the Valkey adapter suffices meanwhile. Non-blocking.

## Schema (migration `024_labjobs_durable.sql`)

Additive + idempotent, crew-style, with the `lab_agent_runtime` grants guard:

```sql
CREATE TABLE IF NOT EXISTS labjob (
  job_id        text PRIMARY KEY,          -- ULID
  kind          text NOT NULL DEFAULT 'adhoc',
  title         text NOT NULL,
  description   text,
  issuer        text,                      -- crew name | timer:<unit> | user:<login>
  issuer_session text,                     -- crew session_id when applicable
  host          text NOT NULL DEFAULT '',
  pid           integer,
  status        text NOT NULL DEFAULT 'queued',
  links         jsonb NOT NULL DEFAULT '{}'::jsonb,
  resources     jsonb NOT NULL DEFAULT '{}'::jsonb,
  progress      jsonb NOT NULL DEFAULT '{}'::jsonb,
  est_seconds   integer,
  callback      jsonb,
  callback_delivered_at timestamptz,
  error         text,
  degraded      boolean NOT NULL DEFAULT false,
  created_at    timestamptz NOT NULL DEFAULT now(),
  started_at    timestamptz,
  finished_at   timestamptz,
  last_hb       timestamptz,
  cleared_at    timestamptz,
  cleared_by    text,
  meta          jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS labjob_board_idx
  ON labjob (status, created_at) WHERE cleared_at IS NULL;
CREATE INDEX IF NOT EXISTS labjob_issuer_idx
  ON labjob (issuer) WHERE cleared_at IS NULL;

CREATE TABLE IF NOT EXISTS labjob_event (
  id      bigserial PRIMARY KEY,
  ts      timestamptz NOT NULL DEFAULT now(),
  job_id  text NOT NULL REFERENCES labjob(job_id) ON DELETE CASCADE,
  type    text NOT NULL,                   -- job.start|job.update|callback.*|...
  payload jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS labjob_event_job_idx ON labjob_event (job_id, ts);
CREATE INDEX IF NOT EXISTS labjob_event_ts_idx ON labjob_event (ts);
```

## Client API sketch

```python
from lab.platform.labjobs import Job, CrewMsg

with Job.submit(
    title="EXP-078 fault-injection sweep",
    kind="experiment",
    description="128-cell fault sweep over python_eval timeouts; grounds H2/H3.",
    links={"exp": "EXP-078", "pueue_task": 341},
    est_seconds=5400,
    callback=[CrewMsg("opal-walrus"), {"kind": "ntfy", "topic": "lab-alerts"}],
) as job:
    bar = job.bar("cells", total=128)
    for cell in cells:
        job.wait_if_paused()
        ...
        bar.advance(message=cell.slug)
        job.log(f"cell {cell.slug} ok")
```

`Job.adopt()` (env `LABJOBS_JOB_ID`) replaces v1 `attach` as the dispatch
handoff; `Job(label=...)` remains as a thin adhoc-kind shim for one transition
window so existing scripts don't break on day one. Bash: one `~/scripts/
labjobs.sh` with `lj_*` functions (`lj_submit --title ... --kind ...`,
`lj_bar_*`, `lj_log`, `lj_done/fail`, `lj_install_default_traps`); `js_*`
names alias to them during the window. CLI verbs: `labjobs list|show|wait|
clear|terminate|pause|resume|submit|doctor` (Typer, crew-CLI shape; `submit`
lets bash/one-liners register without sourcing the lib).

## Migration plan

1. **Substrate** — migration 024; new client in `lab.platform.labjobs`
   (v2 API + v1 shims); unit tests for fail-soft both directions.
2. **Daemon** — `labjobsd` + systemd unit; retire `jobs-status-board.service`
   and the mirror service; `labjobs doctor`.
3. **TUI** — rebuild `apps/labjobs` per §7; keep the old binary as
   `labjobs-v1` until parity, then delete.
4. **Chokepoints** — dispatch registration + `LABJOBS_JOB_ID` handoff; ExpRun
   adoption; gpu-lease stamping; steward/timer cards; gpuw client swap; lint
   gate update.
5. **Retirement** — delete `jobs-status:*` clients/namespace, the four-copy
   protocol duplication, `board.py`, the mirror; rewrite the
   `wire-jobs-status` skill → `wire-labjobs`; update the global CLAUDE.md
   labjobs section and `docs/runbooks/` (new runbook `labjobs.md`).

Each phase lands independently green (`just check`); Heddle needs no change
before phase 5 and only optional enrichment after.

## Consequences

**Positive.** Jobs become durable, auditable, and semantically legible: one
card per unit of work from dispatch to explicit clear; issuers get a real
completion contract (callbacks + `wait`) enabling agent-driven
harvest-then-clear lifecycles; the board is meaningful after reboots; the
five-clients/two-namespaces sprawl collapses to one client + one sanctioned
TUI duplicate; ExpRun users get labjobs for free; the GPU holder is always
attributable; unregistered heavy work is visible as a violation instead of
invisible.

**Negative / risks.** PG becomes load-bearing for job registration (mitigated:
client degrades to Valkey-only + daemon reconciliation, mirroring crew's
degradation story in reverse). `labjobsd` is a new single daemon whose death
stalls transitions/callbacks (mitigated: systemd restart, `labjobs doctor`,
sentinel probe; the TUI still renders PG + Valkey truth without it).
Uncleared terminal jobs accumulate if issuers break contract (intended
signal; safety-valve bulk clear + 90-day purge bound it). The v1→v2 window
briefly runs shims (`label`, `js_*`, `attach`) — time-boxed by phase 5.

**Explicitly out of scope.** Cross-box job federation beyond the existing
gpuw laptop feed; replacing pueue as the queue (labjobs tracks, pueue
executes); replacing Heddle's fleet view (labjobs is the *registry*, Heddle
remains the whole-lab observation plane and consumes it); preemptive pause.

## Amendment 2026-07-15 — two rules the rebuild earned

Both were learned the hard way within hours of shipping; they are recorded here
because the next board/daemon in this house should start from them.

### 1. Liveness is resource-existence, never timestamp freshness

§5's reaper judges a job dead only when its process is *provably gone*. The
mirror-image mistake is just as bad: a leaked v1 `js_job_start` heartbeat
subshell kept a dead job's Valkey hash warm indefinitely, the daemon's
reconciler imported any warm hash as a `running` card, and the heartbeat mirror
then kept it fresh — 37 immortal zombies whose work had been dead for a day.
**A fresh heartbeat proves something is writing, not that the work is alive.**
Reconciliation therefore probes the pid before importing a hash, and prunes the
`labjobs:jobs` SET member otherwise. Crew hit the same wall from the other side
the same afternoon (ADR-069 §Amendment) — same rule, two systems.

### 2. Reconcile, don't rebuild

Every user-visible board defect traced to one design error: a poll loop that
**rebuilds** state instead of **reconciling** it.

| Symptom | Mechanism |
|---|---|
| scroll sprang back when released | the 3 s poll `clear()`+re-added every DataTable row, zeroing `scroll_y`; `move_cursor` then snapped the viewport to the cursor |
| progress bar visibly flashed | `_refresh_detail` `remove_children()`+`mount()`-ed the card each tick — the `ProgressBar` was destroyed and recreated ~20×/min |
| job log flickered, fought scrollback | `clear()` + full rewrite each tick |

The rule: **compare, then touch only what changed.** Structural signatures decide
whether to rebuild; live counters mutate the mounted widgets in place through
stable ids. This also removes a whole class of latent races — adding ids exposed
that `remove_children()` is deferred, so the outgoing card briefly co-existed
with the incoming one (`DuplicateIds`); the id-less code had been overlapping the
same way, silently, all along.

### 3. Corollary — the gate must accept the API the docs teach

The dispatch gates initially recognised only the v1 forms (`Job(...)`,
`bar.update`, `js_job_start`), so a script written verbatim from the runbook or
the `wire-labjobs` skill was refused at dispatch — and the *deprecated* alias was
the only dispatchable form, quietly inverting §6's migration story. When docs and
gate disagree, the gate is not "strict", it is wrong. Both now accept
`Job.submit`/`Job.adopt`, `bar.advance`/`bar.fail`, and `lj_submit`.

## Amendment 2026-07-15 (b) — phase 5 revised: the v1 shims stay

The migration plan said phase 5 deletes the v1 shims (`Job(label=...)`,
`Job.attach`, the `js_*` bash aliases). Executing it revealed the plan was
written without counting the callers: **56 script files / 59 call sites** use the
`Job(label)` ctor, 14 of them already archived. They are historical EXP drivers —
the record of past experiments, mostly never re-run. Rewriting them would be
large, risky churn against files whose value is that they still reproduce what
they did.

Revised decision:

- **The shims stay**, indefinitely, for historical drivers. They are not debt in
  any meaningful sense: `Job(label)` maps onto `submit(title=label, kind="adhoc")`
  and `Job.attach` onto a non-owning `adopt` — one line each, on the v2 path, with
  no second code path to maintain. `Job.attach` has no callers at all and stays
  only as API surface.
- **Every maintained call site is migrated** and must stay migrated: heddle (CLI
  ×7, bridge), council engine, lab eval, and the three shipped bash scripts
  (`backup.sh`, `build_mathlib_oleans.sh`, `diffusion_lora_env_bootstrap.sh`) now
  submit real cards — a `kind` chosen from what the work is, and a description.
  New code uses `Job.submit` / `lj_submit`; the gate accepts both forms, so this
  is convention, not enforcement.
- **What phase 5 does still delete**: the `jobs-status:*` Valkey namespace and its
  clients (done — retired at cutover), not the in-process aliases.

The lesson worth keeping: a migration plan that says "delete the shims" should
count the callers *before* it is written down, not discover them at execution.
An adhoc card from a shim is strictly better than no card, which is what a broken
historical driver produces.

## Amendment 2026-07-15 (c) — the double-card debt, and why the gate does not refuse it

Fixing the four diffusion drivers surfaced the same defect in **26 more EXP
drivers**: a hand-wired `Job(...)` wrapping an `ExpRun` that already owns one, so
one run mints two cards from one pid — §2's headline defect, at scale, latent
until a driver is re-run.

The obvious move — make the labjobs gate refuse `ExpRun(...)` + `Job(...)` — was
implemented, then **reverted**, because it would refuse those 26 at dispatch with
no fix available for a subset: some hang a *second, legitimate* bar on their Job
(a checkout/`repos` phase bar), and `ExpRun` exposes no way to attach a bar to the
card it owns. Shipping a gate that blocks a re-run with no path forward is worse
than the duplicate card it prevents.

So, honestly recorded rather than silently carried:

- **The debt**: 26 drivers double-card when run (`exp019/024/027/044/046/051/053*/
  057/059/060/064*/067*/069/072/074/075*`, `research_assistant_perturbed_twin`).
  The `experiment` card is correct and complete; the extra card is noise the
  issuer clears. No corruption, no lost data.
- **The blocker**: `ExpRun` needs a public handle on its Job (`ExpRun.job`) before
  those drivers can be fixed without losing their extra bars. That is the
  prerequisite, and it is not yet built.
- **Not bulk-transformable**: the shapes genuinely differ (`with Job(...) as job`,
  `job = Job(...)` + manual `__enter__`, multi-line ctors, a Job enclosing ExpRun
  vs. sequential Jobs). The four diffusion drivers shared one shape, which is why
  a scripted transform was safe *there* and is not safe here.
- **Not verifiable if done**: each driver needs a real run (GPU, models, hours) to
  prove the fix; rewriting 26 untested is precisely the shortcut the delivery
  standard forbids.

Fix them opportunistically — when a driver is next touched or re-run, delete the
hand-wired Job and pass `total_cells=`. New code cannot introduce this: ExpRun
owns the card and the runbook/skill teach only that shape.

## Amendment 2026-07-15 — the board is live work, not a log

**Context.** §3 made clearing wholly explicit: a job "remains on the board until
explicitly cleared", by the user or by the issuing agent that owns its lifecycle.
Held for one day, the board became a log. Measured before this change: **56 done,
8 failed, 5 running** — 81% of it finished work nobody needed to look at, burying
the 13 rows that actually wanted something.

Two things made that worse than untidy:

1. **Nothing ever clears a succeeded job in practice.** The issuer-clears
   contract assumes an agent that reliably comes back to tidy up after itself.
   Same mistake ADR-069 amendment (b) found in crew's inbox: a mechanism whose
   correctness depends on someone remembering to invoke it.
2. **Uncleared rows are immortal.** `purge_cleared` deletes on `cleared_at <
   now() - retention`, so a row that is never cleared is never purged. Hiding
   done jobs from the TUI alone would have made the pile invisible, not smaller.

**Decision.** Success clears itself; failure waits for a human.

- `labjobsd` gains an **autoclear** subsystem: `status='done'` → `cleared_at`,
  `cleared_by='auto:succeeded'`. A job that did its work needs nothing from
  anyone. It runs **strictly after `callbacks`** in the tick order and is gated
  on `callback_delivered_at`, because clearing is what makes a row eligible for
  purge — clearing with a callback still owed would put the row on a path to
  deletion with its notification unsent.
- **`failed` and `terminated` stay** until a human or agent reconciles them. A
  kill is a failure you wanted to see, not an intention you already know about.
- Therefore **an uncleared row now means "this wants attention"**, and the board
  needs no status filter — `cleared_at IS NULL` *is* the filter.
- **The board reads oldest-first**, in the order the queue will run it. Newest
  -first is log ordering, and this is not a log. The **archive**
  (`labjobs list --cleared`) keeps newest-first, because that *is* a log.
- Harvest moves onto the callback, where §3 already put the notification. The
  board was never a reliable harvest surface — it just looked like one.

**Consequences.** The board is a work surface: non-empty means something wants
you. `labjobs clear --done` is now aimed at failures rather than routine tidying,
and gained `--kind` to bound its blast radius.

**Incident that fell out of this work.** `clear_done(older_than_seconds=None)`
takes no scope and sweeps **every** uncleared terminal job. `test_labjobs_store`
called it against the real `lab` database — the `pg` fixture is production — so
every run of the suite silently cleared the live board. It destroyed 409 real
jobs, 30 of them unreconciled failures, before anyone noticed; the rows were only
recoverable because `cleared_by='tester'` happened to tag exactly what it touched.
The test is now scoped by `kind`, with a regression test asserting the scope
holds. The general rule, shared with crew's `LAB_OFFLINE_TESTS` guard on the
durable heartbeat: **a test that can reach production state will eventually
corrupt it — scope it at the API, not by convention.**

## Amendment 2026-07-15 (b) — a service is not a job

**Context.** With the board reduced to live work, what was left was mostly not
work: `heddle web`, `heddle serve :8180`, and the `lab-diffusion` UDS service
were sitting on it as running jobs. They are servers — they run until killed, not
until finished.

This is the amendment-(a) failure in a different shape. A service has no terminal
status, so it can never reach `done`, so it can never clear itself off. It is a
**permanent** resident of a surface whose entire meaning is now "these rows want
attention" — and permanent residents are exactly what teaches you to stop reading
a board.

**Decision.** `kind="service"` is excluded from the board — both `list_jobs`
(uncleared, no explicit kind) and the TUI's default view. Naming the kind still
returns them (`labjobs list --kind service`, or the TUI's `service` filter):
excluded, not hidden. `Job.submit`'s contract now states that anything running
until killed must declare `kind="service"`, and liveness for those belongs to
systemd / `m status`, which is what actually watches processes.

**Consequences.** The board holds work that can finish. All six heddle
submitters already declared `kind="service"` correctly, so the source needed no
change — but one stray `heddle web` row carried `kind='adhoc'` from an older
build and had to be re-kinded by hand. The discriminator is the declared kind, so
a mis-kinded server will still land on the board; that is a convention backed by
the `Job.submit` docstring, not a mechanism. Title-sniffing was considered and
rejected as too fragile to be worth the false positives.

**A bug this surfaced.** The TUI sorts client-side (`_sort_key`), and it sorted
`-created_at` — newest-first — which silently **overrode** the `ORDER BY
created_at ASC` amendment (a) added at the data layer. The queue-run-order sort
was therefore never delivered to the screen, and was reported as verified on the
strength of a data-layer check. The lesson is narrow and worth keeping: **verify
at the layer the user sees.** `_sort_key` now sorts ascending within its status
group (running → paused → queued, each oldest-first), and the smoke test asserts
the order through `_visible_jobs`, not through the ledger.

## Amendment 2026-07-15 (c) — every ending leaves the board; the log holds history

**Context.** Amendment (a) kept `failed`/`terminated` on the board "until a human
or agent reconciles them". Lived with for an afternoon, that is an outbox, not a
board: failures accumulate on the live surface and the operator does the clearing
by hand (33 in one sitting). The reconciliation it asked for was real work with no
payoff — the board is not where you diagnose a failure, and it was never going to
be.

The reason (a) made failures sticky was fear of losing them. That fear was
misplaced twice over: **clearing has never meant deleting** (the row stays 90
days, `labjobs list --cleared`), and failures already page you through the
callback (`LABJOBS_NTFY_ON_FAIL`, `CrewMsg`). Meanwhile the TUI's fourth pane —
"Job log" — tailed the *selected* job's box log, which was empty for 99.7% of
jobs (4 of 1240 ever carried log lines; none carried boxes). The place history
belonged was blank, and the board was carrying it.

**Decision.** Every ending leaves the board; the job log holds what left.

- `autoclear_succeeded` → **`autoclear_finished`**: all of `done` / `failed` /
  `terminated` clear themselves. `cleared_by` records `auto:<status>`, so the
  audit still says how each one ended. Still gated on callback delivery — which
  matters *more* here, since a failure's callback is the one someone is waiting
  on.
- The **job log pane reads finished jobs from Postgres** (`finished_at DESC`,
  independent of `cleared_at`), rendering time, outcome mark, kind, title,
  duration, and a failure's first error line. It is the board's counterpart: the
  board holds what is live, the log holds what left. Services appear here when
  they die — a service is not work, but a dead one is news.
- The TUI is no longer "the durable job board". The name asserted the opposite of
  what it now is; a board that is durable is a log.

**Consequences.** The board answers one question — what is running or about to
run — and empty is its healthy resting state. Diagnosis moves to the job log and
`labjobs show`, which is where the error and the traceback already were. The cost
is that a failure is no longer *in your way*: if you are not watching, the
callback is what tells you, so a job that matters must set one. Box logs lose
their pane; they were unused, and `job.box()` still snapshots into `progress` for
`labjobs show`.
