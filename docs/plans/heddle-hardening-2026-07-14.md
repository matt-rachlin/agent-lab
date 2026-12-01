---
title: 'Heddle hardening — adversarial-test findings + fix plan'
doc_id: plan-heddle-hardening-2026-07-14
zone: lab
kind: plan
status: active
last_updated: '2026-07-15'
created: 2026-07-14
owner: Matt Rachlin
tags: [heddle, hardening, security, gui]
related: [adr-071-heddle-absorbs-loom, spec-unified-lab-gui-2026-07-14, design-heddle-2026-07-14]
---

# Heddle hardening — fix plan

> **STATUS 2026-07-15: COMPLETE.** All findings below (9 backend + 4 frontend +
> the 3 earlier edits + the GPU crash FE5) are fixed, tested, and committed on
> `main` in one commit. Regression tests added for the steer guard, the inject
> key, the drain filter, and the LIKE escaping; full `lab-heddle` suite green
> (794 passed); ruff/format/mypy/pyright/biome/tsc all clean. The narrative below
> is kept as the record of what was found and how each was fixed.

Six Sonnet adversarial-test agents drove the live Heddle server at `:8180` +
direct Postgres and read every source/view. Reports live at
`/tmp/claude-1000/hardening/{endpoints,adapters,safety,websocket,control-paths,frontend}.md`
(scratch — copy anything you need before it's swept). This doc is the durable
consolidation + fix plan.

**Why this is a plan, not already done:** a concurrent session is working on
`main` in the shared `/data/lab/code` tree. To avoid a commit collision /
branch-switch clobber (see `feedback_shared_repo_branch_switch_hazard`), do the
fix pass in an **isolated worktree** and single-committer it. Do NOT dispatch
parallel committers into the shared tree.

## Status of edits ALREADY applied (uncommitted, at risk in shared tree)

Three edits were made live before pausing. They are currently **uncommitted on
`main`** and could be lost if the other session switches branches. If
`git diff` no longer shows them, re-apply from the snippets below.

1. **`packages/lab-heddle/src/lab/heddle/server/rest.py`** — added
   `_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})` and a shared
   `_require_control(request, action)` helper that 403s non-loopback callers;
   applied it to `steer` (the CRITICAL missing guard — added a `request: Request`
   param) and refactored `spawn`/`resolve_approval`/`stop`/`fork` to call it.
   Verify: `grep -c "_require_control(request" rest.py` → should be 6.
2. **`packages/lab-heddle/src/lab/heddle/cli.py`** — `serve()`'s `uvicorn.run(...)`
   now passes `proxy_headers=False` (stops `X-Forwarded-For` spoofing from
   defeating the loopback guard).
3. **`packages/lab-heddle/src/lab/heddle/server/labops.py`** — added
   `_VALID_NAME` regex + `_safe_name()`; `container_detail`/`container_logs`/
   `stop_container` now validate the name and pass `--` before it (podman
   **flag** injection close — e.g. a name of `--all` can't reach `stop`).
   Verify: `grep -c '"--"' labops.py` → 3.

These three cover: safety.md#1 (steer guard), safety.md#2 (XFF), safety.md#3
(podman flags). The remaining findings below are NOT yet done.

## Remaining fixes — backend

### F1 · HIGH · inject `message` key mismatch → empty MessageEmitted
`rest.py` `steer()` maps the convenience field to `payload["text"]`; but
`commands.py`'s `CommandKind.INJECT` handler reads `cmd.payload.get("message","")`.
Every inject via the top-level `message` field silently emits an empty string
while returning a normal `published` receipt.
**Fix:** in `commands.py` INJECT case, read `payload.get("text") or
payload.get("message") or ""` (accept both keys; `text` is what rest.py sends).
**Test:** POST steer `{"kind":"inject","message":"hi"}` → event `text=="hi"`.

### F2 · MEDIUM · `container_stop` confirmed_stopped=true for never-existed name
`labops.stop_container`: `container_detail(name)` returns `{"found": False}` (no
`state`) for an unknown name, so `not "".startswith("running")` → `True`.
**Fix:** gate on `found`: if the detail says `found is False`, return
`confirmed_stopped: False` (or a `"not_found"` detail), never `True`.
**Test:** stop a bogus name → `confirmed_stopped` is not `True`.

### F3 · HIGH · queued-not-started runs 404 identically to bogus ids
`RunSupervisor` (max_concurrent 4 + max_queue 16) tracks per-handle
`queued`/`running`/`finished`/`errored` state in-process (`supervisor.active()`),
but `/api/runs/{id}` only reads the event store, so an accepted-but-not-yet-started
run returns `404 unknown run` — indistinguishable from a fabricated id right
after a `201` receipt. Any repeated stub spawn burst wedges the pool with no
observability.
**Fix (min):** in `rest.py` run-detail, before returning 404, consult the
in-process supervisor; if the id is a known queued/running handle with no events
yet, return a `202`-ish body `{"run_id", "state":"queued", ...}` instead of 404.
**Fix (nice):** expose `supervisor.active()` on a `/api/supervisor` (or
`/api/runs?state=queued`) read so a caller can see the 4-running-vs-16-queued
split; optional TTL/evict for confirmation-gated stub handles. Min fix is the
ship gate; the rest is follow-up.
**Test:** spawn a stub, immediately GET detail → not a bare 404.

### F4 · MEDIUM · `labinstr.corpus_search` / `behavior` — unbounded LIKE + unescaped metachars
`corpus_search(query)` builds `like = f"%{q}%"` with no length cap and no escape
of `%` `_` `\` — a caller can send a megabyte query or force full-table wildcard
scans. `behavior()` actor filter has the same unbounded-length issue.
**Fix:** cap `q` to ~256 chars; escape LIKE metacharacters (reuse the pattern in
`runs/query._like_pattern` — `\` → `\\`, `%` → `\%`, `_` → `\_`) and add
`ESCAPE '\'` to the SQL. Cap `behavior` actors length too.
**Test:** query of `%`*10000 → bounded, no full scan; literal `_` matches literally.

### F5 · MEDIUM · `adapters/pg_cursors.poll()` advances cursor before success
`poll()` mutates `self._cursors[table]` per row as it iterates; if a *later*
table's query raises, an already-advanced healthy table loses the events between
its old cursor and the crash (never re-emitted).
**Fix:** build a local `new_cursors` dict, emit into a local buffer, and only
commit `self._cursors.update(new_cursors)` after the whole poll succeeds — or
wrap each table in its own try/except so one table's failure can't advance
another's cursor. Return the buffer only for committed tables.
**Test:** force one table to raise; assert a healthy table's cursor is unchanged
and its events re-emit next poll.

### F6 · MEDIUM · `adapters/files._watch()` has no exception guard (silent-dead tail)
`_watch()` has no try/except; a crash kills tailing while `poll()`'s heartbeat
keeps reporting `files: live`. `_progress_event`'s `p.stat()` is unguarded;
`stop()` only suppresses `CancelledError`.
**Fix:** wrap the `_watch()` body in try/except → `self.mark_error(...)`; have
`poll()` report `error` when the watch task is dead (`task.done()` and not
cancelled); guard `p.stat()`; catch real exceptions (not just Cancelled) in
`stop()`.
**Test:** kill/raise inside watch → `poll()` surfaces error, not `live`.

### F7 · MEDIUM · `server/ws.py` crashes on hostile frames; no topic caps
`raw = await ws.receive_text()` raises `KeyError` on a binary frame;
`op, topic = frame.get(...)` raises `AttributeError` on non-dict JSON (e.g. a
bare `[]` or `"x"`). No cap on topic length or subscription count per client.
**Fix:** catch `KeyError` around `receive_text` (binary → `continue`);
`if not isinstance(frame, dict): continue`; cap topic string length (~256) and
subscriptions per client (~200); ignore malformed ops.
**Test:** send a binary frame + `[]` + oversize topic → connection survives,
others unaffected.

### F8 · MEDIUM · `server/hub.py` `_Client.drain()` delivers post-unsub events
`drain()` returns `self.pending` without filtering by `self.topics`, so events
queued for a topic the client just unsubscribed from are still delivered.
**Fix:** `{t: evs for t, evs in self.pending.items() if evs and t in self.topics}`.
**Test:** subscribe, queue events, unsubscribe, drain → those events not returned.

### F9 · LOW · `server/indexer.py` non-numeric `cells` cast raises
`pg.experiment_runs.insert` fold does `int(row["detail"].get("cells", 0))`;
a non-numeric collision value raises `TypeError` and can break the indexer fold.
**Fix:** `try: cells = int(...) except (TypeError, ValueError): cells = 0`.
**Test:** feed a row with `detail.cells = "n/a"` → fold survives, cells 0.

## Remaining fixes — frontend (`apps/heddle/src`)

### FE1 · HIGH · TrustAudit run links all 404
`TrustAudit.tsx` `isRunId()` (`/^[0-9a-f]{16,}$/i`) marks ExpRun trace hashes as
navigable `run/<id>` links, but 300/300 current trust transitions carry
exprun-trace hashes, not substrate runs → every click `GET /api/runs/{hash}`
404s. The correct destination is `/api/trajectory/{id}` (verified 200).
**Fix:** route TrustAudit run ids through `trajectory/<id>` (like TrajectoryViewer's
fallback), or have `/api/trust` tag each transition substrate-vs-trace so the UI
picks the right route.

### FE2 · MEDIUM · ApprovalInbox lab-lane link built from a non-run-id
`ApprovalInbox.tsx` renders `navigate(run/${a.run_ref})`, but the sole producer
`BrokerApprover(run_ref=actor)` (`agent_runtime.py:361`) sets `run_ref` to the
bare actor name (`"coder"`) → `GET /api/runs/coder` 404, on the highest-stakes
view (a live blocked agent).
**Fix:** either pass the real substrate run id at the `BrokerApprover(run_ref=...)`
call site, or render `run_ref` as plain actor text (no fleet link) until the
server sends a provably navigable id.

### FE3 · MEDIUM · RunCockpit no retry for spawn→visible race
`RunCockpit` only refetches on mount + WS `runTick`; a freshly-spawned run that's
briefly 404 (queued, see F3) strands the user on a permanent-looking
`Error: /api/runs/<id>: 404` with no retry.
**Fix:** short-interval retry (a few attempts over ~10–15s) before committing to
the terminal error, and/or a manual "retry" affordance. Pairs with F3.

### FE5 · HIGH · GpuModels crashes the whole app when a model is resident (FIXED, uncommitted)
Found while screenshotting for the user guide. `GpuModels.tsx` built the resident
set by adding `summary.ollama_loaded` items straight into a `Set<string>`, but the
backend emits those as **objects** `{name, size_vram_mb, expires_at}` (only the
model-catalog source emits bare strings). Rendering an object as a React child
("Objects are not valid as a React child") threw and blanked the entire GUI —
but only when a model was actually loaded, so it hid whenever the GPU was idle.
The `GpuSummary.ollama_loaded` type was also wrong (`string[]`).
**Fix applied (uncommitted, in the shared tree + `apps/heddle/dist` rebuilt so the
running :8180 server reflects it):** `api.ts` now types it `(string | OllamaResident)[]`
and adds an `OllamaResident` interface; `GpuModels.tsx` normalizes each entry to
its name before adding to the set. `tsc -b` + `vite build` pass clean. Fold this
into the worktree fix pass alongside the other frontend fixes.

### FE4 · LOW · ChatSwitchboard spawn button not disabled when no spec
Button is only `disabled={!input.trim()}`; if `api.agents()` failed, `spec===""`
and the click silently no-ops.
**Fix:** add `!spec` to `disabled`, or show "no agent available" when
`agents.length===0`.

## Execution order (later session)

1. `EnterWorktree` (isolated copy) — do NOT work directly in the shared `main` tree.
2. Confirm the 3 already-applied edits are present (grep checks above); re-apply
   from this doc if the shared tree lost them.
3. Backend: F1, F2, F3(min), F4, F5, F6, F7, F8, F9.
4. Frontend: FE1–FE4 (one frontend-builder agent can take all four; localized).
5. Regression tests in `packages/lab-heddle/tests/test_server.py` for each of
   F1–F9 (the reports contain exact repro curls).
6. Gate: `uv run mypy packages` (whole-repo, not cached), then `just check`.
   Watch for `UV_PROJECT_ENVIRONMENT=/data/lab/code/.venv` on worktree commits
   (see `feedback_worktree_commit_env_gotchas`).
7. Single-committer commit; footer `Co-Authored-By: Claude Opus 4.8` +
   `Claude-Session:` line. Push.
8. Note: `test_mcp::test_excluded_tools` is red from campaign commit `31f7532e`
   (opal-walrus / not ours) — do not fix; flag if still red.

## Clean areas (no fix needed — don't re-litigate)
Spawn validation, 429 saturation mapping, fork edge cases, the full approval
broker loop (approve/deny/timeout/double-resolve, schema-level no-self-approve),
secrets hygiene (env names only), build integrity (tsc/biome/vite all clean, zero
`any`/`@ts-ignore`/non-null), all 24 routes render, API contract shapes match.
