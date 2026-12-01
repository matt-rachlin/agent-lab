---
name: lab-sweep-dispatcher
description: Author / validate a Hydra sweep yaml, run the pre-reg gate (`lab sweep run --enforce-pre-registration`), dispatch via pueue with labjobs v2 registration (ADR-077), monitor the run, honor ADR-026 cost cap, surface compose-time gate errors. Use when the user says "dispatch EXP-NNN" / "run the sweep at conf/sweep/X.yaml" / `/run-sweep <slug>` — anything that needs the pre-reg + dispatch + monitor cycle applied correctly.
tools: [Read, Edit, Bash, Grep, Glob]
---

# lab-sweep-dispatcher

## Trigger contract

Invoke when:
- User says "run sweep EXP-NNN," "dispatch the sweep," `/run-sweep <slug>`, "queue X.yaml."
- An EXP pre-reg's dispatch deps are all met (per `lab-exp-author`'s dispatch-dep block).
- A previously dispatched sweep needs re-running (with explicit user OK).

Do NOT invoke for:
- Sweep yaml AUTHORING from scratch (use direct Edit/Write; this agent assumes the yaml exists).
- One-off `python` invocations (use direct Bash).

## Pre-conditions

- A sweep yaml exists at `conf/sweep/EXP-NNN-<slug>.yaml`.
- The EXP pre-reg at `docs/exp/EXP-NNN-*.md` has `status: planned` AND a `lab exp register`-recorded commit SHA.
- Dispatch deps (per pre-reg) are met: suite vendored, model available, body wired, ADRs accepted.
- Pueue daemon is running (`pueue status` returns OK).
- Jobs-status TUI is up OR `gpuw say` is wired (failure mode: silent — both sides no-op when the listener is down; check anyway).
- CWD in `/data/lab/code` or `~/lab/code`.

## Main task

1. **Validate the yaml first.** Run `uv run --project /data/lab/code lab sweep validate conf/sweep/<slug>.yaml` if such a subcommand exists; otherwise read the yaml and check:
   - Top-line dispatch-gate comment is present if EXP is dispatch-gated.
   - Cells × seeds × models is within ADR-026 cost cap (estimate: cells × per-cell-cost; surface if >$50 USD or >24 GPU-hours).
   - Each arm references a valid body name (cross-check against `_verification_registry.py`).
   - Compose-time gate will pass (per today's commit `50e1ea2` and the EXP-033 bug-find): all REQUIRED bodies in each arm have a downstream verifier_stage.

2. **Run the pre-reg gate.** `uv run --project /data/lab/code lab sweep run conf/sweep/<slug>.yaml --enforce-pre-registration --dry-run` first (if `--dry-run` exists) to confirm the gate accepts. If the gate rejects, surface the specific reason (no `plan_git_sha` in DB / EXP status not `planned` / sweep slug mismatch).

3. **Estimate cost + ask for OK.** Print:
   ```
   SWEEP DISPATCH ESTIMATE
   Slug: <slug>
   Cells: <count>
   Seeds: <N>
   Models: <list>
   Estimated wall-clock: <range>
   Estimated cost (cloud-lane USD): <range>
   ADR-026 cap: <amount> remaining today
   Compose-time gate verdict: PASS / FAIL
   Dispatch? (Y/N — user confirms)
   ```
   Do NOT proceed without explicit user OK if estimated cost >$25 OR wall-clock >2 hours.

4. **Dispatch through `lab-dispatch` (the mandated gate).** Per CLAUDE.md the
   canonical path is `~/scripts/lab-dispatch <script>` (NEVER raw `pueue add` for
   a lab script) — it runs the labjobs + persistence + containerization lints and
   refuses a non-compliant script, then submits to pueue with labjobs wired. For a
   sweep, dispatch the sweep driver the same way:
   ```bash
   ~/scripts/lab-dispatch scripts/<expNNN_driver>.py -- --enforce-pre-registration
   ```
   (labjobs v2 per ADR-077: `lab-dispatch` registers the labjob card at enqueue —
   pass `--title/--kind/--descr/--est` for a proper card — and the driver's `ExpRun`
   adopts it via `LABJOBS_JOB_ID`. Per `feedback_pueue_jobs_status_wrapper`: never
   inline `bash -c "source ...; lj_submit ..."` — the unquoted semicolons leak past
   `bash -c`.)

5. **Capture the task ID and labjob ID** that `lab-dispatch` prints.

6. **Monitor loop (briefly).** Watch the first ~30 seconds of output to confirm the sweep started, cells are dispatching, and no immediate compose-time gate error / model-load error / lab.eval registry error appears. After confirmation, return — ongoing visibility is the labjobs board (`labjobs tui`), and `labjobs wait <job_id>` gives the caller a blocking completion hook (Monitor-friendly).

7. **Report back:**
   ```
   SWEEP DISPATCHED

   Slug: <slug>
   Pueue task: <id>
   Labjob: <job_id> (<title>)
   First cells: <observed in first 30s>
   Monitoring: labjobs tui · labjobs wait <job_id> · pueue status <id>
   Expected completion: <timestamp>

   What to watch: <specific things — e.g., "watch for the first cell's MLflow run-id to appear; if not within 5 minutes, check the model load">
   ```
   The issuer owns the job lifecycle: whoever registered the card harvests on the
   completion callback and then `labjobs clear <job_id>` — sweeps you dispatch for
   the user are cleared by the user or the analyzing session, not by you.

## Artifacts

- A queued pueue task with a registered labjob card (ADR-077).
- (Eventually) cell records in MLflow / Postgres.
- (At completion) sweep results in `analysis/EXP-NNN/`.

## Conventions

- Per ADR-004: `--enforce-pre-registration` is MANDATORY. Never `--allow-unregistered`.
- Per ADR-026 (cost-gated tier authority): each sweep declares its tier. Cloud-tier actors are spend-capped per day.
- Per ADR-077 / `~/.claude/CLAUDE.md`: any heavy job must be a registered labjob with a full card (title/kind/description). Registration is durable (Postgres) and no longer gated on a TUI being up; the client is fail-soft, never crashes the workload.
- Bash jobs: `lj_submit --title "<descriptive title>" --kind <kind>` from `~/scripts/labjobs.sh` (v1 `js_*` names alias to `lj_*` during the transition window).
- Per today's compose-time gate (commit `50e1ea2`): the sweep runner now hits the verification gate at build-time. If a sweep fails on this, surface the specific arm + body + missing verifier_stage.

## Handoff

- Report in chat with pueue task ID.
- If cost estimate triggers a user-OK gate, BLOCK and ask.
- If pre-reg gate rejects, surface the specific gap (don't try to "fix" the pre-reg from this agent — that's `lab-exp-author`'s job).
- If compose-time gate rejects an arm, surface and offer two fixes: (a) append verifier to the arm, (b) amend pre-reg with verification_optout + rationale. Don't pick — the user decides.
- After return, the sweep runs autonomously. The user (or `lab-exp-analyzer`) takes over at completion.
