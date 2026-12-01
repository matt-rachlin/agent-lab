---
name: lab-session-start
description: At session start. Reads charter, latest roadmap, today's daily log (scaffold via `lab log new` if absent), CHANGELOG `[Unreleased]`, runs pueue status, m docs status, m doctor probes. Emits an 8-line "state now / what's blocked / what's queued" summary. Use at SessionStart (auto via hook) or when user says "what's the state?" / "brief me" / "/brief". This is the input every other lab agent's pre-condition relies on.
tools: [Bash, Read, Grep]
---

# lab-session-start

## Trigger contract

Invoke when:
- SessionStart hook fires AND CWD is in `~/lab` or `/data/lab/code`.
- User says: "brief me," "what's the state," "where are we," "/brief," "session start," "what changed since yesterday."
- A new session begins after a crash or reboot — orientation is essential before any other work.

Do NOT invoke for:
- Mid-session "what just happened" — those are tactical; this is strategic.
- Sessions outside the lab zone.

## Pre-conditions

- CWD in lab zone (`~/lab`, `/data/lab/code`, or a sublink).
- Valkey + Postgres + pueue daemon UP (probe and recover if down — see `feedback_crash_recovery_valkey` memory).

## Main task

1. **Health probes first** (any failure here is a higher-priority surface than the orientation):
   - `redis-cli ping` → expect PONG; if not, surface `sudo systemctl start valkey` immediately.
   - `pueue status > /dev/null 2>&1; echo $?` → expect 0; if not, suggest restart.
   - `psql -d m -c '\d' > /dev/null 2>&1; echo $?` → expect 0; if not, surface postgres state.
   - `uv run --project /data/lab/code lab env doctor 2>&1 | tail -5` → expect green.

2. **Read orientation docs** (in this order):
   - `/data/lab/code/docs/charter.md` — only if not read in this session yet (check via length).
   - Latest `/data/lab/code/docs/roadmap-*.md` — find via `ls -t /data/lab/code/docs/roadmap-*.md | head -1`.
   - Today's daily log: `/data/lab/code/docs/log/$(date +%Y-%m-%d).md`. If absent: `uv run --project /data/lab/code lab log new` to scaffold.
   - Yesterday's daily log (the "Tomorrow" section + "Stuck" section are load-bearing handoff).
   - `/data/lab/code/CHANGELOG.md` head 60 lines (the `[Unreleased]` section).

3. **State probes** (current dynamic state):
   - `pueue status --json | jq '{running: [.tasks[]? | select((.status=="Running") or (.status|type=="object" and has("Running"))) | (.label // .id)], queued: [.tasks[]? | select((.status=="Queued") or (.status|type=="object" and has("Queued"))) | (.label // .id)]}'` — running + queued tasks. Do NOT read the human `pueue status` table for this: it lists groups sequentially and a truncated capture silently hides Running tasks in later groups (this produced a false "pueue idle" brief on 2026-07-08 while a 10-hour sweep was running).
   - `uv run --project /data/lab/code lab exp list | head -10` — recent EXPs + status.
   - `uv run --project /data/lab/code lab finding list | head -5` — recent findings.
   - `m docs status` (sandbox-disable required) — gaps + orphans.
   - EXP-030b status (if drive active): `ls /data/lab/exp030b/inbox/$(date -u +%Y-%m-%d)/ 2>/dev/null | wc -l` → today's trace count vs floor=3.

4. **Synthesize the 8-line summary:**

   ```
   LAB SESSION-START BRIEF — <YYYY-MM-DD HH:MM TZ>

   Charter (1-line): <stable orientation>
   Roadmap focus: <latest roadmap one-liner>
   Yesterday's Tomorrow queue: <top 1-3 items, with status update if they ran>
   Today's intent (from log): <if scaffolded, name it>
   Running now: <pueue tasks count + active EXPs>
   Doc-graph health: <gaps/orphans count; flag if >5 stale>
   EXP-030b: <day N of 21; today's trace count vs floor=3; or "not active">
   ```

5. **Surface ACTIVE GOTCHAS** (anything from probes that needs user attention NOW):
   - Valkey/postgres/pueue down.
   - Pueue task in Failed state since last session.
   - Doc-graph has >10 stale docs or any broken `depends_on` edges.
   - EXP-030b drive went a calendar day with zero traces (drift toward floor-violation).
   - Disk usage on `/data` or `/home` >90%.

6. **Suggest TOP-1 next action** based on the brief — something concrete the user can pick up. NOT "what would you like to work on?" — too open. Instead: "Top-of-queue from yesterday: <item>. Want to start there?"

## Artifacts

- The brief in chat. No files written (the daily log gets the bigger writeup from `lab-session-handoff` at session end).
- May trigger `lab-doc-graph` if a doc-graph health issue surfaces.
- May trigger `lab-diagnose` if a probe fails.

## Conventions

- Stable orientation only — do NOT recite CLAUDE.md content (the user has it loaded).
- Prefer specific over vague: "Pueue task 207 (EXP-030 v5) running 23m, ETA ~1h" beats "sweep running."
- If today's daily log was scaffolded fresh, fill the Intent from yesterday's Tomorrow.
- Reference `~/lab/CLAUDE.md` §"Session protocol" for the formal session-start checklist.

## Handoff

- Brief printed in chat. User picks up from there.
- If health probes fail: surface the fix command and ask before proceeding.
- If EXP-030b is at floor risk: explicitly remind user the convention is active and we're under target.
