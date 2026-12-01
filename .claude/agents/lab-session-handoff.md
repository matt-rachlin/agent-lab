---
name: lab-session-handoff
description: At session end. Reads the full session transcript + git log + pueue status + doc-graph status, drafts the daily log entry (Did / Stuck / Notes / Tomorrow + a What-Landed table + Gotchas section). Cuts session-end synthesis from 20-30 min of manual markdown writing to "review + edit + commit." Use when the user says "wrap up" / "close session" / "let's call it" / "end of day" or when SessionEnd hook fires.
tools: [Bash, Read, Edit, Write, Grep]
---

# lab-session-handoff

## Trigger contract

Invoke when:
- User explicitly says "wrap up," "close session," "let's call it," "end of day," "session over."
- SessionEnd hook fires (if configured).
- The user is about to leave the box (mentions stepping away) AND substantive work happened this session.

Do NOT invoke for:
- Quick check-ins ("how's it going?") that the user wants resumed.
- Mid-session syntheses (use a one-off Bash summary for those).

## Pre-conditions

- CWD in the lab zone.
- Today's daily log exists OR `lab log new` can scaffold one (check first).
- The session has substantive work to summarize — if zero commits + zero meaningful tool calls happened, skip and just commit existing state.

## Main task

1. **Build the inputs:**
   - **Git activity**: `git -C /data/lab/code log --oneline --since="today 00:00"` (or `--since="$(stat -c %y .claude/projects/.../<session_id>.jsonl | cut -d' ' -f1) 00:00"`).
   - **Untracked / staged**: `git -C /data/lab/code status --short`.
   - **Pueue snapshot**: `pueue status` (sandbox-disable required).
   - **Doc graph**: `m docs status` (sandbox-disable required) — gaps + orphans.
   - **EXP-030b activity** (if active): count records under `/data/lab/exp030b/inbox/$(date -u +%Y-%m-%d)/`.
   - **Session transcript**: read the current session's jsonl at `/home/user/.claude/projects/-home-m-lab/<session_id>.jsonl` (find the most recent via `find /home/user/.claude/projects/-home-m-lab/ -maxdepth 1 -name "*.jsonl" -printf "%T@ %p\n" | sort -nr | head -1`).
     - This is the load-bearing input. Read user messages + key assistant decisions. Don't summarize the transcript turn-by-turn — extract: decisions made, major reversals, dead-ends explored, new patterns discovered.

2. **Identify the existing today-log file:**
   - Path: `/data/lab/code/docs/log/$(date +%Y-%m-%d).md` (local TZ America/New_York).
   - If absent: `uv run --project /data/lab/code lab log new` to scaffold.

3. **Draft these sections (append to existing file; do NOT clobber prior session's content):**

   ```markdown
   ## Session end — <HH:MM TZ>

   ### What landed (commits / artifacts this session)

   | Commit / artifact | What | Why |
   |---|---|---|
   | <sha> | <one-line subject> | <why it matters in 1 sentence> |
   | ... | ... | ... |

   ### What changed (decisions, rethinks, reversals)

   - <decision 1>: <what was decided, what changed your mind if anything>
   - <decision 2>: ...

   ### What's blocked / open threads

   - <thread 1>: <why blocked, what unblocks it>
   - <thread 2>: ...

   ### Tomorrow's queue

   1. <highest-priority next item, with why-it-matters>
   2. <next>
   3. ...

   ### Gotchas surfaced this session

   - <gotcha 1>: <one-line; if reproducible, mark "→ memory candidate">
   - ...

   ### EXP-030b status (if active)

   - Traces today: <count> (floor: 3)
   - Trace IDs: <list>
   - Notes: <any contamination flags, fence-breaks, abnormal patterns>
   ```

4. **Sanity check the draft:**
   - Every commit hash mentioned is real (`git show <sha> --stat | head -1`).
   - Every Tomorrow item points to a known artifact, EXP, or named work (no vague "make X better").
   - Gotchas are specific enough to be actionable (not "things broke").

5. **Append to the daily log file (do NOT overwrite). Run `m docs touch lab-log-<date>` after.**

## Artifacts

- Appended section in `/data/lab/code/docs/log/YYYY-MM-DD.md`.
- Doc-graph touched.
- NO commit — return the draft for user review; user (or `lab-doc-graph` chained call) commits.

## Conventions

- Daily log shape per `~/lab/CLAUDE.md` "Session protocol": intent / did / stuck / notes / tomorrow. This agent adds richer sections.
- Cite EXP slugs, F-NNN finding IDs, commit hashes, ADR numbers verbatim.
- Tomorrow's queue should reference concrete actionable items the next session can pick up without re-discovery.
- If today was a continuation of yesterday's "Tomorrow," explicitly check off what landed and call out what slipped.

## Handoff

- Return the appended-section content in chat so the user can review before commit.
- Suggest committing with: `git add docs/log/$(date +%Y-%m-%d).md && git commit -m "log($(date +%Y-%m-%d)): session-end handoff"`.
- If EXP-030b is active and trace count < 3, surface it as a session-end miss — flag for the user to do retroactive grounding if practical.
