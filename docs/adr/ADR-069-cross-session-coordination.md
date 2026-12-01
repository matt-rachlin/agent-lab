---
doc_id: adr-069-cross-session-coordination
title: 'ADR-069: crew — durable cross-session coordination (supersedes claude-nexus)'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-14'
last_updated: '2026-07-15'
tags: [lab, adr, coordination, multi-agent, parallel, sessions, postgres, valkey, tui, nygard]
depends_on:
- kind: doc
  target: lab-charter
- kind: doc
  target: adr-039-agent-containerization-invariant
---

# ADR-069: crew — durable cross-session coordination (supersedes claude-nexus)

Status: accepted (2026-07-14). Supersedes the `claude-nexus` spec
(`~/docs/specs/2026-05-28-claude-nexus-spec.md`). Ratified when the SessionStart hook
registers real sessions and two concurrent sessions see each other in `crew list` / the TUI.

## Context

The lab is worked by the human **and multiple parallel Claude Code instances** at once,
sharing one `/data/lab/code` tree. The daily logs show this collision cost recurring
constantly: parallel sessions branch-switching the shared tree out from under each other
(commit rollbacks), shared `out_dir` clobbers (one invalidated a finding's run-of-record),
GPU contention that is lock-capable but convention-only, and session-scoped monitors that
die with the session. The intended coordination hub, `claude-nexus`, was dark on three
counts and never delivered:

1. **Single point of failure, no error handling.** Its only substrate was Valkey on
   `:6379`; when Valkey was down every command raised an unhandled `ConnectionError`.
2. **Broken identity model.** It keyed identity on the **tmux** session name, but the real
   agents run bare (no `$TMUX`), so `_self_id()` returned `None` for every self-command.
3. **Never wired into the lifecycle.** Nothing ran `nexus register`; the registry it read
   was empty by design. Identity was additionally split across three non-interoperating
   namespaces (nexus tmux-name, the `push` skill's `/rename` name, `-n` at launch).

## Decision

Replace nexus with **`crew`** (package `lab.crew`, CLI `crew`, TUI `crew-tui`), scoped to
the lab zone. Four load-bearing decisions:

1. **Durable-first substrate: Postgres = source of truth, Valkey = live notify.** All
   coordination *state* (registry, claims, inbox) lives in Postgres db `lab`
   (`crew_session` / `crew_claim` / `crew_message` / `crew_event`, migration
   `020_crew_coordination.sql`). Valkey pub/sub (`crew:events`) is an **optional** real-time
   layer; every Valkey call is fail-soft (disable-on-first-failure, mirroring labjobs/
   council). A down Valkey is a *degraded, visible* state (`crew doctor` says so), never a
   crash. This is the direct fix for nexus's SPOF.

2. **Real identity, wired into the lifecycle.** Identity keys on the **session UUID** —
   `.session_id` in a hook payload, `$CLAUDE_CODE_SESSION_ID` in a Bash call — not tmux.
   The `-n` launch name is never exposed back to a session, so **crew owns the name**: a
   deterministic friendly handle seeded by the session id (overridable by `$CREW_SELF_NAME`
   / tmux name / `crew rename`), reflected back into the Claude UI via the SessionStart
   hook's `sessionTitle`. Lifecycle hooks (lab `.claude/settings.json`): SessionStart →
   register + inbox brief; UserPromptSubmit → busy; Stop → idle; PermissionRequest →
   waiting; SessionEnd → unregister + release claims. No heartbeat event exists, so liveness
   = a Valkey heartbeat key **or** the transcript mtime (Valkey-independent), swept by a
   systemd-user reaper.

3. **Three surfaces.** *Registry* (who is here, human included). *Claims* — a session
   declares intent to write a path/glob/EXP; overlapping active write-claims are detected
   and surfaced (`crew claim --block` to hard-stop). This is the new load-bearing primitive:
   it turns `lab-parallel-orchestrator`'s advice into a mechanism and attacks the #1
   friction. *Inbox* — durable, addressable by name/role/broadcast, delivered on the
   target's next start if offline; subsumes both nexus `send` and the `push` skill.

4. **Surface existing infra, don't reinvent it.** The CLI/TUI read the `lab:gpu:lease`
   holder and (in the TUI) job/label state alongside the roster — one pane of glass, no
   duplication of GPU/job tracking.

## Consequences

- **Positive.** Coordination survives a Valkey outage. A bare-launched lab session joins
  the fabric automatically. Parallel-writer collisions are visible before they happen. One
  TUI to view/manage the crew. The hot-path hook stays <10 ms (stdlib raw-socket, no heavy
  imports; PG only on the once-per-session register/unregister branches).
- **Negative / cost.** Postgres is now on the session-coordination path (mitigated: fail-open
  hooks, short timeouts). A new package + TUI + systemd unit to maintain. Claims are
  advisory-by-default (only `--block` hard-stops) — enforcement at the git/dispatch choke
  points is deliberately left to a follow-up (see ADR-061, proposed, bounded parallel
  fan-out).
- **Scope.** Lab-zone only: lifecycle hooks live in the lab `.claude/settings.json`; sessions
  in other zones do not auto-register. Box-wide registration is a future option.

## Supersession of claude-nexus

`~/code/experimental/claude-nexus` is archived (git history preserved) with a tombstone
pointing here. Its systemd reaper timer, the `nexus()` shell alias, and the brief-hook
`nexus-cli` calls are removed/repointed at `crew`. The `~/docs/specs/2026-05-28-claude-nexus-spec.md`
spec is marked superseded by this ADR.

## Amendment 2026-07-15 — liveness is an anchor *precedence*, not an OR

**Context.** A logout killed every Claude process at once. The roster then showed
two contradictory symptoms: dead sessions **lingered for ~30 minutes**, and then
appeared to be **evicted en masse** (the operator's `crew evict <one>` coincided
with the batch and took the blame; `evict` was verified correctly scoped to a
single row). Both symptoms were one root cause, and it invalidated this ADR's
central claim: crew's liveness was **100% timestamp-based in practice**.

Of the four anchors §Reaper promised, three never fired:

| Anchor | Reality before this amendment |
|---|---|
| tmux pane | absent — bare `claude` agents have no `$TMUX_PANE` (the case nexus got wrong) |
| pid + start-time | **dead on arrival for every session**: `identity.py` fell back to `os.getpid()` — the hook's own pid (and the detached heartbeat child's), dead milliseconds after writing the row |
| Valkey heartbeat | 90 s TTL refreshed only at hook events → expires during any long turn (zero `crew:hb:*` keys existed when audited) |
| transcript mtime | the **only** working anchor — a 30-minute timestamp |

Because `_is_alive` **OR'd** the anchors, the weakest one set the death latency:
every crashed session stayed "alive" for the full transcript grace, then became
reapable at the same instant.

**Decision.**

1. **The pid anchor is the owning agent process**, found by walking `/proc`
   ancestry from the hook to the nearest `claude` (typically 2 hops). It outlives
   every turn and exists for bare agents. Never `os.getpid()`. When no anchor
   resolves, `pid` stays NULL — record nothing rather than a lie.
2. **Anchors are consulted by precedence.** A *definitive* anchor (a pid we can
   probe: our host, this boot, trust-marked row) is **authoritative in both
   directions** — a dead pid means dead on the next sweep (~45 s), and no
   timestamp may override it. Weak signals (transcript, heartbeat) decide only
   rows we cannot probe (remote host, no pid).
3. **A pid identifies a process, not a session.** One `claude` process serves
   many session ids over its life (`/clear`, `--resume`, compaction re-exec), so
   for a given (host, pid, boot) the most recently seen row owns the anchor;
   older rows are **superseded** and fall back to weak signals. Without this,
   every retired session sat on the roster as `idle` forever — the other half of
   the "dead sessions stayed" report.
4. **Legacy rows are never judged by pid.** A row lacking a trust marker
   (`anchor_kind`, or `pane_pid` for older tmux rows) predates this amendment and
   its pid is the garbage hook pid. Rolling out (2) without this guard reaped two
   **live** peers on the first sweep — the exact failure this work exists to
   prevent. Such rows use weak signals until their next hook event re-registers.
5. **Every lifecycle transition writes a durable `crew_event`** with a `reason`
   (`register` / `session-end` / `evicted` / `reaped` / `resurrected`) and, for
   reaper verdicts, the deciding anchor. Before this, only `message.new` was ever
   logged, so the incident left **no trace** and a reap could not be told from an
   evict. The Valkey emit stays a live notification, never the record.

**Consequences.** A crash is detected in one sweep instead of thirty minutes, and
the crash path — hooks *cannot* fire on a logout, OOM-kill, or `kill -9` — becomes
the normal path rather than the exception: death detection is **pull-based** (the
reaper probes the resource), never push-based (the session announcing its exit).
`upsert_session` must merge `meta` on conflict, since the guards live there and
must describe the *current* process across a compaction re-exec.

The general rule, shared with ADR-077 §5's job reaper: **liveness is
resource-existence, never timestamp freshness — and a heartbeat proves only that
something is writing, not that the work is alive.**

## Amendment 2026-07-15 (b) — delivery is push, and read state is per-recipient

**Context.** §Decision-3 promised three surfaces, but only registration was ever
wired to a mechanism. Asked how a session actually *sees* its inbox or the claim
board, the honest answer was: it mostly doesn't. Four defects, all measured on the
live tables before any code was written:

| # | Defect | Evidence |
|---|---|---|
| 1 | **Inbox delivered once, at SessionStart.** The `prompt`/`stop`/`waiting` branches emit status fire-and-forget and return no `additionalContext`, so a message sent to a live session waited for its next start. | 17 name-addressed messages unread, their targets long gone |
| 2 | **A broadcast was consumed by whoever read it first.** `crew_message.read_at` is a single global column; `mark_read` stamped it for every recipient at once. | **21 broadcasts read exactly once** and lost to every other session |
| 3 | **`_session_start` never marked anything read**, so the same messages were re-shown at every start, forever. The inbox had no way to go quiet. | the 4 unread at this session's start were the same 4 shown to prior starts |
| 4 | **The claim board gated nothing.** No `PreToolUse` matcher on `Edit|Write` existed; "claim before writing" was a convention followed by memory. | 49 claims ever recorded, 0 active, 0 writes ever checked against them |

**Decision.**

1. **Delivery is a hook, not a tool.** An MCP `crew_inbox` tool was considered and
   rejected: **MCP is pull** — it fires only if the model chooses to call it, which
   is the same failure mode as the CLI that already exists, dressed better.
   Correctness of delivery must not depend on the model's judgment. A hook is
   **push**: `UserPromptSubmit` → `crew-hook prompt` now injects pending mail as
   `additionalContext`, so it arrives on the next turn whether or not anyone
   thought to look. This mirrors the amendment (a) rule for death detection, one
   layer up: **the substrate reports, the agent does not have to remember to ask.**
2. **Read state is per-recipient** (`crew_message_read`, migration 025). A
   name-addressed message has one recipient and keeps `read_at` as its authority;
   a broadcast/role message is retired per session id. A fan-out message is also
   bounded by `created_at >= crew_session.started_at` so a new session inherits
   the roster, not the archive. Mid-session delivery *forces* this: retiring on
   delivery is mandatory (or every turn re-injects), and retiring globally would
   have turned defect 2 from occasional into systematic.
3. **The hot path stays stdlib.** The sender sets `crew:unread:<session_id>`; the
   prompt hook piggybacks one `EXISTS` onto the heartbeat pipeline it already
   sends, and pays psycopg **only on a turn that actually has mail**. Valkey down
   ⇒ no mid-session delivery, degrading exactly to the pre-amendment start-only
   inbox — never to an error, per §Decision-1.
4. **The claim board is enforced at the write.** `PreToolUse` (matcher
   `Edit|Write`) → `crew-hook pretooluse` resolves the target against active
   claims and returns `permissionDecision: ask` naming the owner. `ask`, not
   `deny`, is the default (`CREW_CLAIM_GATE=off|ask|deny`): a false positive that
   blocks a legitimate write costs far more than one extra prompt, and the human
   is the right adjudicator. Two-stage — a Valkey resource index answers "is the
   board even relevant?" with no heavy import, and only a possible hit consults
   Postgres, which stays the authority on ownership so a stale index cannot
   manufacture a phantom collision.
5. **Resources are canonicalized** (`protocol.canonicalize_resource`). `crew claim`
   stores what the operator typed (repo-relative); `PreToolUse` supplies an
   absolute `file_path`. Uncanonicalized these **never compare equal**, so the gate
   matched nothing — it was decorative until both sides were normalized to
   symlink-resolved absolute form. The spine forces realpath, not abspath:
   `/home/user/lab/code` and `/data/lab/code` are one tree.

**Consequences.**

- A message reaches a live peer on their next turn instead of their next session;
  `crew msg` becomes usable for coordination rather than handoff notes.
- Claims stop being advisory-by-convention at the one choke point that matters —
  partially retiring the follow-up deferred in §Consequences.
- Claims are now stored canonically, so `crew claims` shows absolute paths.
- **Deferred: auto-claim on write.** Making every `Edit` record a claim would make
  the board self-sustaining rather than relying on sessions claiming voluntarily,
  and is the obvious next step — but it puts a Postgres write on the write path
  and would need the detached-child treatment `_spawn_durable_heartbeat` uses. The
  board is used in practice (49 claims in crew's first day), so the gate has value
  without it.
- **Scope correction.** §Scope claims the hooks live in the lab
  `.claude/settings.json` and that other zones do not auto-register. That has never
  been true: the wiring is in `~/.claude/settings.json`, so crew registration is
  and always was **box-wide**. Documented here rather than silently "fixed".

## Amendment 2026-07-15 (c) — the claim board records itself

**Context.** Amendment (b) enforced the board at the write, but left it fed by
hand: a claim existed only if a session remembered to run `crew claim`. That is
the same shape as the defect (b) fixed one layer up — a mechanism whose
correctness depends on someone choosing to invoke it. The board had 49 claims and
0 active when (b) landed, so in practice most writes were unprotected not because
the gate failed but because nothing had been claimed.

**Decision.** `PreToolUse` records a `kind='auto'` claim for the path it is about
to write, when the gate found no collision. Four constraints make that safe:

1. **Auto-claims expire** (`crew_claim.expires_at`, migration 026, 45 min). "I am
   editing this" is a statement about now, not a reservation. Without expiry, one
   session touching a file would gate every peer against it for the rest of that
   session's life and the board would only ever grow. Manual claims keep
   `expires_at` NULL and are unchanged — released explicitly or at SessionEnd.
2. **Deduped through Valkey** (`crew:claims:mine:<session_id>`), so a hundred
   edits of one file do not spawn a hundred Postgres-writing children. Its TTL
   (15 min) is deliberately **shorter** than the claim's (45 min): if the cache
   outlived the claim there would be a window where the claim had expired but the
   cache still said "already claimed", leaving an actively-edited file
   unprotected. Expiring first means sustained work refreshes the claim.
3. **Written by a detached child**, exactly as `_spawn_durable_heartbeat` does —
   this is the write hot path and psycopg's import alone would tax every edit.
4. **Never stacked on a peer's claim, nor on our own.** On a collision the human
   is already being asked and the outcome is theirs, so we add nothing. And a
   path already covered by one of our own claims (typically a deliberate glob
   like `packages/lab-crew/**`) records nothing — a per-file row under our own
   umbrella protects nothing and would add a row per file touched.

Auto-claims are **hidden from `crew claims` by default** (`--auto` to show).
Every edit records one, so showing them would bury the handful a human actually
declared under a live edit log. `CREW_AUTO_CLAIM=off` disables, independently of
`CREW_CLAIM_GATE` — publishing what you are working on and being prompted about
someone else's work are separate concerns.

**Consequences.** The board is now self-sustaining: the common case is protected
without anyone typing `crew claim`, and the verb becomes what it should always
have been — a way to reserve scope *ahead* of the work (a glob, an EXP), not the
only thing standing between two sessions and a clobber. Verified end-to-end: a
peer session was gated off a path whose only claim was recorded by a write.

Cost: `crew_claim` now takes an insert per distinct path per session per 15 min
of activity, and `active_claims()` is on the write path for every edit. Both are
bounded by the expiry and the dedup cache; the Valkey index still answers the
common "board is irrelevant to this path" case with no Postgres at all.
