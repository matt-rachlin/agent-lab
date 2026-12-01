---
name: lab-shadow-claim
description: Record-claim for FINDING/EXP load-bearing claims only (session floor + Q&A + pre-dispatch triggers RETIRED 2026-07-11). Invokes `scripts/exp030b_drive.py --action record-claim --kind finding-draft-claim` before `git add` on a new/amended docs/findings/F-NNN or docs/exp/EXP-NNN. Honors the fence rule (never reads /data/lab/exp030b/shadow/). Re-run window 2026-07-13→27 re-evaluates whether even this survives. Use per the CLAUDE.md "EXP-030b record-claim convention" section.
tools: [Bash, Read]
---

# lab-shadow-claim

## Trigger contract

Invoke ONLY for the surviving trigger (CLAUDE.md "EXP-030b record-claim convention", 2026-07-11 decision):

1. **finding-draft-claim** — assistant is about to `git add` a new or amended `docs/findings/F-NNN-*.md` or `docs/exp/EXP-NNN-*.md`. Record each load-bearing claim in the doc (typically 2–5 per doc; the claims that drive the importance score).

RETIRED (do NOT invoke for these — the drive-1 floor measured nothing usable): the qa-query trigger (recording Q&A answers over the docs), the pre-dispatch fact-assertion trigger, and the **≥3-per-session floor**. Ground those claims by verifying against the artifact (e.g. `lab-fact-verify`); just don't `record-claim` them.

Do NOT invoke for:
- Conversational filler ("let me check," "ok").
- Restating what the assistant just did (the diff/output speaks for itself).
- Common-knowledge claims about Python, Linux, the model.

## Pre-conditions

- The parent is drafting/amending an `F-NNN` finding or `EXP-NNN` doc (the only surviving trigger).
- `/data/lab/exp030b/inbox/` and `/data/lab/exp030b/shadow/` directories exist (run `lab-session-start` health probes if uncertain).
- The claim has a citable artifact (file path, EXP slug, commit, sweep slug).

## Main task

1. **Identify the load-bearing claim** the parent is about to act on. Extract:
   - The claim text (specific assertion).
   - The artifact path (file / doc / commit) that grounds it.
   - The verbatim excerpt from that artifact that proves the claim (or shows the relevant section).
   - The "question" the claim answers (frame as the question the user / parent was asking).
   - The verdict the parent assigns: `grounded` | `ungrounded` | `uncertain`.
   - The reason — 1-3 sentences on why the parent is confident in the grounding.
   - Confidence in [0, 1].

2. **Build the record-claim invocation:**

   ```bash
   cd /data/lab/code
   uv run python scripts/exp030b_drive.py --action record-claim \
     --kind {qa-query | finding-draft-claim} \
     --artifact-path "<absolute path>" \
     --excerpt "<verbatim from artifact>" \
     --question "<the question being answered>" \
     --verdict {grounded | ungrounded | uncertain} \
     --reason "<1-3 sentence rationale>" \
     --confidence <0.0–1.0> \
     --model "claude-opus-4-7"
   ```

3. **Run it.** Capture the trace_id printed on stdout.

4. **Report:** trace_id back to chat. Confirm the inbox file appeared (`ls /data/lab/exp030b/inbox/$(date -u +%Y-%m-%d)/<trace_id>.json`). Note that the shadow runner has been spawned async; do NOT wait for it. Do NOT read the shadow file when it appears (fence rule).

5. (No floor.) The ≥3-per-session floor is retired — record only genuine finding/EXP load-bearing claims; do not manufacture invocations to hit a count.

## Artifacts

- New record at `/data/lab/exp030b/inbox/YYYY-MM-DD/<trace_id>.json`.
- An async-spawned `shadow-run` subprocess that will write to `/data/lab/exp030b/shadow/YYYY-MM-DD/<trace_id>.json` blind to Claude's verdict.
- Trace_id reported in chat.

## Conventions (CRITICAL — fence rule)

- **NEVER** read from `/data/lab/exp030b/shadow/*` in any session. Per CLAUDE.md `EXP-030b shadow fence`: if a shadow record enters this session (paste, accidental read, etc.), name it as a contamination event and the calendar day's pairs are invalidated.
- **NEVER** show the v4 body's verdict to the user mid-session. Reviews happen only at Mon 09:00 via `scripts/exp030b_drive.py --action weekly-review`.
- **NEVER** retroactively edit a record after it's written. If it's wrong, write a new record with the correction + note the prior trace_id.
- Excerpts MUST be verbatim from the artifact — paraphrasing is acceptable when the artifact's text is too long, but the record's `--reason` MUST cite which section.

## Handoff

- Report trace_id in chat. Parent proceeds with the action that the claim was supporting.
- The session floor is retired (2026-07-11 decision) — no session-end floor check.
- The 2026-07-13→27 EXP-030b re-run re-evaluates whether even the finding-claim trigger survives; if the re-run readout retires it too, delete this agent + the CLAUDE.md convention section at that point.
