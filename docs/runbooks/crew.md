---
doc_id: crew-runbook
title: 'crew — cross-session coordination runbook'
zone: lab
kind: runbook
status: active
owner: m
created: '2026-07-14'
last_updated: '2026-07-14'
tags: [lab, runbook, coordination, sessions, crew]
depends_on:
- kind: doc
  target: adr-069-cross-session-coordination
- kind: doc
  target: app-crew
---

# crew — cross-session coordination runbook

`crew` is the durable coordination fabric for the human + parallel Claude instances in the
lab (ADR-069, replaces `nexus`). Postgres (db `lab`) is the source of truth; Valkey is an
optional live layer. Everything works — degraded — with Valkey down.

## Everyday commands

```bash
crew list                 # the roster: who is here (name/role/status/branch/gpu/activity)
crew whoami               # this session's crew identity
crew claim <path|glob|EXP>   # declare intent to write; warns on cross-session collision
crew claim <path> --block    # exit non-zero if it collides (use in scripts before writing)
crew claims               # all active claims across the crew
crew release [<path>]     # release my claim(s)
crew msg <name|role|all> <text>   # durable message (delivered on target's next start)
crew inbox                # my messages (marks them read)
crew nudge <name> <text>  # inject a prompt into a live session's tmux pane (best-effort)
crew gpu                  # who holds the lab:gpu:lease
crew doctor               # substrate health: Postgres / Valkey / reaper timer
crew tui                  # the management TUI (apps/crew)
```

## Identity

- Keyed on `$CLAUDE_CODE_SESSION_ID` (stable across `/clear` and `--resume`).
- crew assigns a friendly `adjective-noun` name seeded by the session id. Override with
  `export CREW_SELF_NAME=<name>` (or `crew rename <name>` for the current row). The
  SessionStart hook reflects the name into the Claude UI title.
- `CREW_SELF_ROLE` overrides the role (default: `lab` in the lab zone).

## Setup / deploy

1. **Schema** (once, or on a rebuilt DB): `just db-migrate` applies
   `020_crew_coordination.sql` and `025_crew_message_receipts.sql`. A session also
   self-provisions via `crew db migrate`.
2. **Lifecycle hooks** — `~/.claude/settings.json` (NOT the lab `.claude/settings.json`, and
   not `/data/lab/code/.claude/`, which has no settings file at all) runs `crew-hook` on
   SessionStart / UserPromptSubmit / PreToolUse / Stop / PermissionRequest / SessionEnd.
   Fail-open: never blocks a turn. Because the wiring is global, **crew registration is
   box-wide**, not lab-scoped — every Claude session on m-box joins the roster.
3. **Reaper** — the `crew-reaper.timer` (systemd --user) runs `crew reap` ~every 45 s to mark
   dead sessions gone and release their claims. `systemctl --user status crew-reaper.timer`.
4. **TUI** — `cd apps/crew && uv sync`, then `crew tui` (or the `crew` window in `lab-tui`).

## Delivery + the claim gate (ADR-069 amendment b, 2026-07-15)

**Messages arrive mid-session.** The sender flags `crew:unread:<session_id>` in Valkey; the
recipient's UserPromptSubmit hook piggybacks an `EXISTS` on its heartbeat and, when there is
mail, injects it into the next turn's context and retires it. You do not need to run
`crew inbox` to see your mail — that verb is now for re-reading (`--all`), not for delivery.

- **Read state is per-session** (`crew_message_read`). A broadcast is retired for *you*
  only; other sessions still get it. Before this, the first reader consumed it for everyone.
- **A fan-out message never predates your session** (`created_at >= started_at`), so a fresh
  session gets the roster's traffic, not the archive.
- **Valkey down ⇒ no mid-session delivery.** Degraded, not broken: mail still lands in
  Postgres and is delivered at the target's next SessionStart, exactly as before.

**Writes are checked against the claim board.** PreToolUse (`Edit|Write`) resolves the target
path against active claims; another session's overlapping write claim surfaces as a
permission prompt naming the owner.

```bash
CREW_CLAIM_GATE=ask     # default — prompt the human, name the owner
CREW_CLAIM_GATE=deny    # hard-block the write
CREW_CLAIM_GATE=off     # disable (an unrecognized value degrades to ask, never off)
CREW_AUTO_CLAIM=off     # stop recording auto-claims (independent of the gate)
```

**The board records itself.** Every `Edit`/`Write` also records a `kind=auto` claim on
the target, so protection does not depend on remembering to `crew claim`. These:

- **expire after 45 min** (`crew_claim.expires_at`) — an auto-claim means "I'm working
  here now", not a reservation. Manual claims never expire; they live until `crew release`
  or SessionEnd.
- are **hidden from `crew claims`** unless you pass `--auto`, so the board still shows the
  claims a human actually declared.
- are **not recorded** when the path is already covered by one of your own claims (a glob
  like `packages/lab-crew/**` covers everything beneath it), nor when another session
  already claims it (you're being asked; the decision is yours).

`crew claim` is still the right tool to reserve scope **ahead** of the work — a glob, a
directory, an EXP id — which auto-claim cannot infer.

- **Claims are stored canonically** (symlink-resolved absolute), so `crew claims` shows
  `/data/lab/code/...` even when you typed a relative path from the spine. This is what makes
  the gate match at all — an as-typed relative claim never equals an absolute `file_path`.
- **Your own claims never gate you**; only other live sessions' claims do.
- The gate costs one Valkey round trip when the board is empty (the common case) and only
  consults Postgres on a possible hit.

## Troubleshooting

- **`crew doctor` shows Valkey down.** Expected to be non-fatal: roster/claims/inbox still
  work off Postgres; only real-time TUI push + the GPU/job panels go quiet. Bring Valkey up
  (`systemctl status valkey` / the `lab-valkey` container) to restore live events.
- **`crew: cannot identify this session`.** You're outside a Claude Code session (no
  `$CLAUDE_CODE_SESSION_ID`). Set `$CREW_SELF_NAME` to act as a named peer, or run the
  read-only verbs (`list`, `claims`, `gpu`, `doctor`) which need no identity.
- **A session lingers as `busy` after it exited.** The reaper sweeps it within
  `STALE_AFTER_SECONDS` (600 s) using the transcript-mtime fallback even if Valkey is down;
  force it now with `crew reap`, or `crew evict <name>`.
- **Postgres down (`crew doctor` PG DOWN).** This is fatal to crew (it is the source of
  truth) — fix Postgres first; coordination is unavailable until then.
- **A message never arrived mid-session.** Check `crew:unread:<session_id>` exists in Valkey
  (the sender sets it) and that the recipient was `status <> gone` at send time — the flag is
  only set for sessions live in the roster. An offline target still gets it at next start.
- **The claim gate never fires.** Confirm the claim is stored canonically
  (`crew claims` should show an absolute path). A claim recorded before 2026-07-15 is
  relative and will not match; release and re-claim it. Then check the PreToolUse
  `Edit|Write` matcher is present in `~/.claude/settings.json` and that its hook entry is
  **not** `async` — an async hook cannot return a permission decision.
- **The gate prompts on a path nobody claims.** The Valkey index is a fast filter only;
  Postgres decides. A phantom prompt means a claim really is active — but run
  `crew claims --auto`, not plain `crew claims`: the owner most likely *wrote* the file
  recently rather than claiming it, and auto-claims are hidden by default. It expires on its
  own within 45 min, or its owner may be a session that ended without releasing
  (`crew reap`).
- **`crew_claim` growing fast.** Expected: one row per distinct path per session per 15 min
  of activity. Rows are filtered by `expires_at`, not swept, so an old inactive row is inert.
  `CREW_AUTO_CLAIM=off` stops the recording if a session is doing bulk mechanical edits.

## Relationship to other tooling

- **`lab-parallel-orchestrator`** (subagent) reads the claim board to assign worktrees /
  committers before a multi-agent dispatch.
- **`push` skill** is subsumed: `/push` now routes to `crew msg` (durable, no dev-channel
  requirement).
- **GPU lease** (`lab.core.gpu_lease`) and **labjobs** are surfaced by crew, not replaced.
