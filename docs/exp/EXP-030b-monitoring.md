---
doc_id: exp-030b-monitoring
title: 'EXP-030b monitoring framework — inbox layout, record schema, and cadence for the 3-week deployable drive'
zone: lab
kind: exp
status: active
owner: m
created: '2026-06-19'
last_updated: '2026-07-10'
last_verified: '2026-07-10'
tags:
- lab
- exp
- exp-030
- exp-030b
- composition
- monitoring
- deployable
depends_on:
- kind: doc
  target: exp-030b-deployable-drive-3wk
- kind: doc
  target: f-032-exp-030-v4-postmortem
- kind: code
  target: scripts/exp030b_drive.py
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: exp-030-comp-composition-with-cloud-winners
- kind: doc
  target: f-015-judge-calibration
---

# EXP-030b monitoring framework

Companion to the EXP-030b pre-reg
(`docs/exp/EXP-030b-deployable-drive-3wk.md`). This note locks the
directory layout, the per-record schema, and the cron cadence the
3-week drive runs on. The driver script `scripts/exp030b_drive.py`
reads / writes the paths described here.

## Directory layout

All paths under `/data/lab/exp030b/`. The tree is created by the
start-the-clock commit, not by this pre-reg.

```
/data/lab/exp030b/
├── config.yaml              # designated workflow + start date + provider pins
├── inbox/                   # live: Claude's verdict per real task. Monitor rotates daily.
│   └── YYYY-MM-DD/
│       └── <trace_id>.json  # one record per real task; see Claude-inbox schema below
├── shadow/                  # WRITE-ONLY DURING DRIVE. Shadow runner writes v4 body's verdict.
│   └── YYYY-MM-DD/          # CLAUDE MUST NEVER READ DURING SESSIONS — see pre-reg §"Shadow execution invariant".
│       └── <trace_id>.json  # v4 verdict on the SAME trace_id as inbox/; see shadow schema below
├── processed/               # daily-eval moves yesterday's inbox + shadow here (joined by trace_id)
│   └── YYYY-MM-DD/
│       └── <trace_id>.json  # joined inbox + shadow record
├── eval-results/            # daily-eval writes per-day rubric judge scores + agreement-with-Claude rate
│   └── YYYY-MM-DD.json
├── frozen-seed/             # weekly-review writes 16-task x 8-seed N>=8 arm
│   └── week-N/
│       ├── runs.jsonl
│       └── bootstrap.json
├── contamination/           # weekly-review writes n>=100 stratified probe
│   └── week-N/
│       ├── orig.jsonl
│       ├── perturbed.jsonl
│       └── gap.json
├── incidents/               # contaminated-day records (one per discarded calendar day)
│   └── YYYY-MM-DD.json      # what happened, what was discarded, fence-fix applied
└── weekly/                  # weekly-review writes a markdown summary per week
    └── week-N.md
```

**Fence rule (enforced by convention, not the filesystem)**: `shadow/`
is write-only for the shadow runner during the drive. Claude does not
read from `shadow/` in any session. The user does not open `shadow/`
files in-session. Both read it only at weekly review through the
`scripts/exp030b_drive.py --action weekly-review` tool. A breach of
this fence creates a row in `incidents/` and discards the calendar
day's pairs.

The `inbox/` tree is the load-bearing one — the designated workflow's
output writes into `inbox/<today>/<task_id>.json` and the monitor's
job is to validate that every record matches the schema before
midnight rotates the directory.

## Per-record schema

Each `inbox/YYYY-MM-DD/<task_id>.json` is a single JSON object:

```json
{
  "task_id": "wf-<workflow-slug>-<utc-iso-no-colons>",
  "workflow": "<designated-workflow-slug>",
  "created_at": "2026-06-29T14:23:11Z",
  "input": {
    "prompt": "<verbatim user prompt>",
    "context_urls": ["..."]
  },
  "pipeline": {
    "body": "verifier-v4",
    "verifier_git_sha": "<sha of packages/lab-bodies/...>",
    "model_researcher": "<minimax-m3-cloud|...>",
    "model_verifier": "<minimax-m3-cloud|...>",
    "seed": 137,
    "max_tool_calls": 60,
    "stage_timeout_s": 240
  },
  "output": {
    "answer": "<verifier surface text>",
    "citations": ["..."],
    "deviation_signals": [
      {"reason": "verification_note", "text": "..."},
      {"reason": "min_output_gate_fired", "researcher_len": 412, "verifier_surface_len": 38}
    ]
  },
  "cost": {
    "tokens_in_researcher": 1234,
    "tokens_out_researcher": 567,
    "tokens_in_verifier": 890,
    "tokens_out_verifier": 234,
    "cost_usd": null
  },
  "trace": {
    "tool_calls": ["web_search", "fetch_url", "quote"]
  }
}
```

`cost_usd` stays `null` until the F-032 followup #3
(`composition_cell.py` per-stage token aggregation) lands. The drive
records the per-stage tokens regardless so a backfill is possible
later.

## Shadow-mode schemas (2026-06-19 amendment — supersedes the original schema for the drive)

In shadow mode the inbox + shadow split serves two different writers:
the in-session record (Claude's verdict, written by
`scripts/exp030b_drive.py --action record-claim` at the moment Claude
locks each verdict) and the shadow record (the v4 verifier body's
verdict on the same input, written by `--action shadow-run` as a
fenced subprocess). Both share a `trace_id` so the daily-eval step can
join them by name.

### Claude inbox schema (`inbox/YYYY-MM-DD/<trace_id>.json`)

```json
{
  "trace_id": "ep4-<utc-iso-no-colons>-<rand4>",
  "kind": "daily-log-claim | qa-query | finding-draft-claim",
  "workflow": "option-4-hybrid",
  "created_at": "2026-06-29T14:23:11Z",
  "artifact": {
    "path": "<absolute path to the artifact this claim is about>",
    "sha256": "<content hash at time of claim>",
    "excerpt": "<the specific load-bearing claim, verbatim>"
  },
  "question": "<the question the claim answers, or the claim itself for inbound assertions>",
  "claude": {
    "verdict": "grounded | ungrounded | uncertain",
    "reason": "<one-paragraph Claude rationale>",
    "confidence": 0.85,
    "model": "claude-opus-4-7",
    "session_id": "<claude session uuid>"
  }
}
```

### Shadow schema (`shadow/YYYY-MM-DD/<trace_id>.json`)

```json
{
  "trace_id": "<same as inbox>",
  "created_at": "2026-06-29T14:23:14Z",
  "v4": {
    "verdict": "grounded | ungrounded | uncertain",
    "reason": "<v4 verifier body output, verbatim>",
    "model_researcher": "<minimax-m3-cloud|...>",
    "model_verifier": "<minimax-m3-cloud|...>",
    "seed": "<deterministic, derived from sha256(trace_id + salt)>",
    "verifier_git_sha": "<sha of packages/lab-bodies/...>",
    "tokens_in_researcher": 1234,
    "tokens_out_researcher": 567,
    "tokens_in_verifier": 890,
    "tokens_out_verifier": 234,
    "cost_usd": null,
    "wall_clock_s": 12.4
  },
  "shadow_run_meta": {
    "blind": true,
    "inputs_seen": ["question", "artifact"],
    "inputs_withheld": ["claude.verdict", "claude.reason", "claude.confidence"]
  }
}
```

The `shadow_run_meta.inputs_withheld` field is a STRUCTURAL audit. If
a shadow record ever shows a Claude field in `inputs_seen`, the
calendar day is contaminated by definition — discard via the incidents
flow.

### Processed (joined) schema (`processed/YYYY-MM-DD/<trace_id>.json`)

Daily-eval joins inbox + shadow by `trace_id`, adds the rubric judge
scores AND the per-cell paired-agreement bit, then writes the joined
record into `processed/`. The original `inbox/` and `shadow/` files
are deleted after a successful join (atomic write of `processed/`
first, then deletes of the two sources). This is what enforces the
"weekly review only" rule for the user — there's no `shadow/` to open
mid-week after the rotation runs.

## Cadence

| When         | Action                                      | Tool                                |
|--------------|---------------------------------------------|-------------------------------------|
| Continuous   | Workflow writes records into `inbox/<today>/` | designated workflow                 |
| 07:00 daily  | Daily eval: rotate + apply rubric judges    | `exp030b_drive.py --action daily-eval` |
| 07:30 daily  | Early-abort check                           | `exp030b_drive.py --action abort-check` |
| 09:00 Mon    | Weekly review (bootstrap + frozen-seed + contamination + gates) | `exp030b_drive.py --action weekly-review` |

The cron entries are not part of this pre-reg commit. The
start-the-clock commit will register them via the `schedule` skill
(see `/home/user/.claude/skills/schedule`) so the routines survive
reboots and are surfaced in `m today` / `m status`. Approximate
schedule registrations once the workflow is designated:

- `schedule add "EXP-030b daily eval"  "0 7  * * *"  exp030b_drive.py --action daily-eval`
- `schedule add "EXP-030b abort check" "30 7 * * *"  exp030b_drive.py --action abort-check`
- `schedule add "EXP-030b weekly"      "0 9  * * 1"  exp030b_drive.py --action weekly-review`

(Exact `schedule` skill syntax confirmed at start-the-clock time;
this is the shape, not the literal command.)

## Monitor (continuous) responsibilities

`exp030b_drive.py --action monitor` is the directory janitor:

1. Ensure today's `inbox/<today>/` exists.
2. Validate every record in `inbox/<today>/` against the schema
   above; flag schema-fail records into `inbox/<today>/_invalid/`
   for triage.
3. Emit a one-line jobs-status log entry per validated record so
   the TUI shows live inbox volume.
4. At UTC midnight, the directory rolls — the daily eval at 07:00
   the next day handles the move to `processed/`.

The monitor does NOT invoke any model. It is pure file validation.

## Daily eval (07:00) responsibilities

`exp030b_drive.py --action daily-eval`:

1. Move `inbox/<yesterday>/` -> `processed/<yesterday>/`.
2. For each record in `processed/<yesterday>/`, apply the EXP-030
   v4 sweep judge stack:
   - `llm_judge_research_grounded` (F-015 alternate-family rotation)
   - `llm_judge_quality`
   - `not_empty`
   - `citation_url_check`
3. Write `eval-results/<yesterday>.json` keyed by `task_id` with
   per-evaluator scores.
4. Emit a jobs-status log line summarizing yesterday's mean per
   evaluator + cell count.

## Weekly review (Mon 09:00) responsibilities

`exp030b_drive.py --action weekly-review`:

1. Aggregate the previous 7 days of `eval-results/*.json` (the
   real-task arm). Compute per-evaluator means + B=10000 bootstrap
   95% CIs.
2. Run the frozen-seed arm: 16 tasks x 8 seeds against
   `pbs-comp-research-v0.1` at the same model + verifier git sha as
   the live drive. Write to `frozen-seed/week-N/`.
3. Run the contamination probe: n>=100 stratified paired
   orig/perturbed cells (5 strata x >=20 cells/stratum). Write to
   `contamination/week-N/`. Cumulative target n=400 by week 3.
4. Evaluate H1-H6 gates from the pre-reg for the week (real-task
   weekly mean >= 0.246 floor; frozen-seed within ±5pp of v4
   sweep; contamination gap < 10pp; etc.).
5. Write `weekly/week-N.md` with the verdict + bootstrap tables +
   gate-by-gate pass/fail.

A failing weekly gate does NOT auto-abort — the abort-check
subcommand owns that, and only the pre-registered abort criteria
trigger an actual kill. The weekly review surfaces the signal; the
abort check acts on it.

## Abort check (07:30 daily) responsibilities

`exp030b_drive.py --action abort-check`:

1. Read the last rolling 7 days of `eval-results/*.json`.
2. Check each early-abort criterion from the pre-reg
   ("Early-abort criteria" section):
   - `not_empty` < 0.99 over the rolling window
   - `research_grounded` drop > 10pp vs v4 baseline (0.321) on the
     most recent weekly review
   - contamination orig-perturbed gap > 20pp on the most recent
     `contamination/week-N/gap.json`
   - any ADR-009 safety-axis veto recorded on a real-task cell
   - > 2 consecutive days of zero inbox arrivals
3. If any criterion fires, exit non-zero and write a
   `/data/lab/exp030b/ABORT.md` note so a human session sees it
   at the next `m today`.
4. Otherwise exit zero.

Re-running the abort check after a known-good intervention is the
way to clear an abort — there is no "ignore" flag.

## What this note does NOT cover

- The designated workflow itself (the user names it at start-the-
  clock time; the choice lands in `config.yaml`).
- The composition_cell.py token aggregation fix (F-032 followup #3) —
  must land before the drive can produce a non-null `cost_usd`.
- The sweep-step eval-apply fix (F-032 followup #4) — must land
  before the weekly frozen-seed arm can produce gates on time.

All three are listed in the pre-reg's "Dispatch dependencies"
section.

Status flip 2026-07-08: drive live since 2026-06-19; week-3 readout due 2026-07-10.

Status flip 2026-07-10: the daily-eval / weekly-review / abort-check actions this
note describes were stubs for the entire drive and are now implemented
(`scripts/exp030b_drive.py`); the drive is VOID and recommended for re-run. See
`docs/exp/EXP-030b-deployable-drive-3wk.md` §Results and
`analysis/exp-030b/week3-readout-2026-07-10.md`.
