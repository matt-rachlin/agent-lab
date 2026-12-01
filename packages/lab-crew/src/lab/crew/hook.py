"""``crew-hook`` — Claude Code lifecycle → crew registry (fail-open hot path).

Wired into ``~/.claude/settings.json`` (registration is box-wide, not lab-scoped):

    SessionStart      -> crew-hook session-start   (register + reflect title + inbox brief)
    UserPromptSubmit  -> crew-hook prompt          (status=busy + heartbeat + deliver mail)
    PreToolUse        -> crew-hook pretooluse      (claim gate; matcher ``Edit|Write``)
    Stop              -> crew-hook stop            (status=idle   + heartbeat)
    PermissionRequest -> crew-hook waiting         (status=waiting-input)
    SessionEnd        -> crew-hook session-end     (unregister + release claims)

**Hot path (prompt/stop/waiting/pretooluse).** Fires every turn, so like the
council hook it is stdlib-only: raw-socket RESP against Valkey with a 50 ms
timeout. Importing ``redis``/``psycopg`` here would blow the budget, so the
durable ``store`` is imported **only** on the once-per-session start/end branches
and on the rare turn that actually has mail or a claim collision to resolve.
Every branch returns 0 — the hook must never block or fail a turn (Valkey down,
PG down, bad stdin → silent success).

**Why hooks and not an MCP tool** (ADR-069 amendment). MCP is pull: a `crew_inbox`
tool would still only fire if the model chose to call it, which is the same
failure that left 21 broadcasts unread. A hook is push — it runs whether or not
the model thinks to look. Delivery correctness must not depend on the model's
judgment, so it lives here.
"""

from __future__ import annotations

import contextlib
import json
import socket
import sys
from dataclasses import replace
from urllib.parse import unquote, urlsplit

from lab.crew import protocol as P

#: Payload key carrying the parent-resolved liveness anchor down to the detached
#: durable-heartbeat child (which cannot resolve one itself — it is reparented to
#: init before it runs). Private to this module's parent→child contract.
_ANCHOR_KEY = "_crew_anchor"

_SOCKET_TIMEOUT = 0.05
_STATUS_FOR_VERB = {
    "prompt": P.STATUS_BUSY,
    "stop": P.STATUS_IDLE,
    "waiting": P.STATUS_WAITING,
}


# ── stdlib fast path ─────────────────────────────────────────────────────────
def _read_stdin_json() -> dict[str, object]:
    with contextlib.suppress(Exception):
        raw = sys.stdin.read()
        if raw and raw.strip():
            data = json.loads(raw)
            if isinstance(data, dict):
                return data
    return {}


def _session_id(data: dict[str, object]) -> str | None:
    import os

    sid = data.get("session_id") or os.environ.get("CLAUDE_CODE_SESSION_ID")
    return str(sid) if sid else None


def _parse_redis_url(url: str) -> tuple[str, int, str | None]:
    try:
        parts = urlsplit(url)
        return (
            parts.hostname or "127.0.0.1",
            parts.port or 6379,
            unquote(parts.password) if parts.password else None,
        )
    except Exception:
        return "127.0.0.1", 6379, None


def _resp(*args: str) -> bytes:
    out = [f"*{len(args)}\r\n".encode()]
    for a in args:
        b = a.encode("utf-8")
        out.append(f"${len(b)}\r\n".encode())
        out.append(b + b"\r\n")
    return b"".join(out)


def _fast_roundtrip(buf: bytes, *, read: bool) -> bytes:
    """Send a RESP pipeline; optionally drain the reply. May raise.

    ``read=False`` keeps the original fire-and-forget behavior (the heartbeat
    path never cared about replies). ``read=True`` drains until the socket goes
    quiet, which on a loopback Valkey is a fraction of the 50 ms budget.
    """
    host, port, _password = _parse_redis_url(P.redis_url())
    sock = socket.create_connection((host, port), timeout=_SOCKET_TIMEOUT)
    try:
        sock.settimeout(_SOCKET_TIMEOUT)
        sock.sendall(buf)
        if not read:
            return b""
        chunks: list[bytes] = []
        with contextlib.suppress(TimeoutError, OSError):
            while len(chunks) < 64:
                chunk = sock.recv(8192)
                if not chunk:
                    break
                chunks.append(chunk)
                if len(chunk) < 8192:
                    break
        return b"".join(chunks)
    finally:
        with contextlib.suppress(Exception):
            sock.close()


def _auth_prefix() -> bytes:
    _host, _port, password = _parse_redis_url(P.redis_url())
    return _resp("AUTH", password) if password else b""


def _fast_emit(session_id: str, status: str, *, probe_unread: bool = False) -> bool:
    """Raw-socket SETEX heartbeat + PUBLISH status, and optionally probe for mail.

    Returns True only when the unread flag is definitely set. Everything else —
    Valkey down, a truncated reply, no flag — is False, i.e. "no mid-session
    delivery this turn", which degrades to the pre-amendment start-only inbox
    rather than to an error. May raise; the caller suppresses.

    The probe rides the *same* connection and pipeline as the heartbeat: this
    fires on every turn, so a second round trip just to ask "any mail?" would
    double the hot path's cost for a question that is almost always answered no.
    """
    hb_key = P.KEY_HEARTBEAT.format(session_id=session_id)
    event = json.dumps(
        {"kind": P.EV_STATUS, "session_id": session_id, "payload": {"status": status}}
    )
    buf = _auth_prefix()
    buf += _resp("SETEX", hb_key, str(P.HEARTBEAT_TTL_SECONDS), "1")
    buf += _resp("PUBLISH", P.CHANNEL_EVENTS, event)
    if probe_unread:
        buf += _resp("EXISTS", P.KEY_UNREAD.format(session_id=session_id))
    reply = _fast_roundtrip(buf, read=probe_unread)
    if not probe_unread:
        return False
    # EXISTS is last in the pipeline, so its integer reply is the last line.
    tail = reply.strip().rsplit(b"\r\n", 1)[-1]
    return tail == b":1"


def _fast_claim_index() -> set[str] | None:
    """Active claimed resources straight off Valkey, or None if unknown.

    stdlib RESP because this runs before *every* file write — importing redis
    (let alone psycopg) here would tax each edit. None means "ask Postgres";
    see ``Bus.claim_index`` for why the sentinel is what makes an empty board
    distinguishable from a missing index.
    """
    buf = _auth_prefix() + _resp("SMEMBERS", P.KEY_CLAIM_INDEX)
    members = _parse_resp_array(_fast_roundtrip(buf, read=True))
    if members is None or P.CLAIM_INDEX_SENTINEL not in members:
        return None
    return members - {P.CLAIM_INDEX_SENTINEL}


def _parse_resp_array(reply: bytes) -> set[str] | None:
    """Extract the bulk strings of the RESP array in ``reply``.

    Walks forward from the start, skipping the pipeline's leading simple replies
    (an AUTH ``+OK``, errors, integers) to find the array header. It must NOT
    search backwards for the ``*``: claimed resources are globs, so ``*`` occurs
    inside the payload itself and ``packages/lab-crew/**`` would be mistaken for
    an array header — the index then read as unknown and every write paid a
    needless Postgres round trip (caught by test, 2026-07-15).

    Returns None on a malformed/short/error reply — never a partial set, which
    the caller would mistake for an authoritative "these are all the claims".
    """
    lines = reply.split(b"\r\n")
    i = 0
    while i < len(lines) and lines[i][:1] in (b"+", b"-", b":"):
        i += 1
    if i >= len(lines) or not lines[i].startswith(b"*"):
        return None
    try:
        count = int(lines[i][1:])
    except ValueError:
        return None
    if count < 0:
        return None
    out: set[str] = set()
    i += 1
    for _ in range(count):
        # Each element is a bulk string: ``$<len>\r\n<payload>\r\n``.
        if i + 1 >= len(lines) or not lines[i].startswith(b"$"):
            return None
        out.add(lines[i + 1].decode("utf-8", "replace"))
        i += 2
    return out


# ── durable heartbeat (off the hot path) ─────────────────────────────────────
def _spawn_durable_heartbeat(data: dict[str, object], status: str) -> None:
    """Detach a child that writes ``last_seen``/status/pid/pane to Postgres.

    The hot path must stay under its turn budget, so importing psycopg here is
    out — but the Valkey heartbeat TTL (90 s) is far shorter than a long turn, so
    the durable Postgres row also needs refreshing *and re-capturing pid/pane*
    (they change on a context-compaction process restart). We fork a detached,
    fully-decoupled child that does the heavy write and exits; the parent returns
    immediately, so the PG write is never swallowed by the turn's timeout.

    **The anchor is resolved HERE, not in the child.** The child is spawned with
    ``start_new_session=True`` and is reparented to init before it runs, so its
    /proc ancestry walk finds no ``claude`` and yields no pid — it then wrote NULL
    over the good anchor captured at SessionStart, and every multi-turn session
    silently fell back to the 30-minute transcript TTL: the exact pre-amendment
    liveness this was meant to abolish (found by adversarial verification
    2026-07-15, after the fix had been "verified" on a single-turn session). This
    process still has intact ancestry, so it resolves the anchor and hands it down.
    """
    import os
    import subprocess

    from lab.crew.identity import resolve_self

    # Never write the LIVE roster from a test run. The unit suite calls
    # hook.main(["prompt"]) with a synthetic session id; it mocks Valkey but
    # cannot mock this detached child, so every `just check` stamped a phantom
    # row into production Postgres. Harmless while the child resolved pid=None —
    # but once the parent started resolving a real anchor (the fix above), the
    # phantom row carried the *gate-runner's own live pid* and superseded that
    # very session, demoting it to weak-signal liveness: the exact failure this
    # module was fixed to prevent, re-entered through the test path.
    if os.environ.get("LAB_OFFLINE_TESTS"):
        return

    payload = dict(data)
    ident = resolve_self(data)
    if ident is not None and ident.pid is not None:
        payload[_ANCHOR_KEY] = {"pid": ident.pid, "meta": ident.meta}
    subprocess.Popen(
        [
            sys.executable,
            "-m",
            "lab.crew.hook",
            "durable",
            status,
            json.dumps(payload, default=str),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )


def _durable_heartbeat(status: str, payload: str) -> None:
    """Child entry: upsert this session's row (last_seen + status + pid + pane)."""
    from lab.crew import store
    from lab.crew.identity import resolve_self

    data: dict[str, object] = {}
    with contextlib.suppress(Exception):
        parsed = json.loads(payload) if payload else {}
        if isinstance(parsed, dict):
            data = parsed
    ident = resolve_self(data)
    if ident is None:
        return
    # Take the anchor the PARENT resolved: we are detached (ppid=1) and cannot
    # walk to `claude` ourselves, so resolve_self() above returns pid=None here
    # and would blank a perfectly good anchor. See _spawn_durable_heartbeat.
    anchor = data.get(_ANCHOR_KEY)
    if isinstance(anchor, dict) and anchor.get("pid"):
        meta = dict(ident.meta)
        passed_meta = anchor.get("meta")
        if isinstance(passed_meta, dict):
            meta.update({str(k): str(v) for k, v in passed_meta.items()})
        ident = replace(ident, pid=int(anchor["pid"]), meta=meta)
    with contextlib.suppress(Exception):
        # upsert_session refreshes last_seen and re-captures pid/pane/meta (they
        # change on a compaction restart). No event — this is a heartbeat, not a
        # join — so it never spams the crew:events firehose.
        store.upsert_session(ident, status=status)


# ── inbox delivery ───────────────────────────────────────────────────────────
#: Enough to read a handoff note without scrolling; short enough that a bulk
#: broadcast cannot bury the turn. The SessionStart brief used to cut at 160,
#: which reliably truncated real messages mid-sentence.
_BODY_CAP = 500
_MAX_SHOWN = 5


def _format_messages(msgs: list[object]) -> list[str]:
    lines = [f"crew: {len(msgs)} new message(s):"]
    for m in msgs[-_MAX_SHOWN:]:
        who = getattr(m, "from_name", None) or "?"
        body = str(getattr(m, "body", ""))
        if len(body) > _BODY_CAP:
            body = body[:_BODY_CAP] + f"… [+{len(body) - _BODY_CAP} chars — `crew inbox --all`]"
        lines.append(f"  • from {who}: {body}")
    if len(msgs) > _MAX_SHOWN:
        lines.append(f"  (+{len(msgs) - _MAX_SHOWN} older — `crew inbox --all`)")
    return lines


def _drain_inbox(data: dict[str, object]) -> list[str]:
    """Fetch + retire this session's unread mail, formatted for context.

    Only called once the Valkey flag says there *is* mail, so the psycopg import
    it pays for is amortized against an actual delivery rather than charged to
    every turn.
    """
    from lab.crew import inbox
    from lab.crew.bus import Bus
    from lab.crew.identity import resolve_self

    ident = resolve_self(data)
    if ident is None:
        return []
    # Clear the flag BEFORE the fetch. The other order loses a wakeup: a message
    # landing between fetch and clear would have its flag wiped while unread,
    # and would then sit until the next start. Clearing first can only cost a
    # redundant fetch next turn.
    with contextlib.suppress(Exception):
        Bus().clear_unread(ident.session_id)
    msgs = inbox.fetch(ident, unread_only=True)
    if not msgs:
        return []
    # Retire before returning: this fires every turn, so an unretired message
    # would be re-injected on each prompt forever.
    with contextlib.suppress(Exception):
        inbox.mark_read(ident, msgs)
    return _format_messages(list(msgs))


# ── claim gate (PreToolUse: Edit|Write) ──────────────────────────────────────
def _target_path(data: dict[str, object]) -> str | None:
    """Canonical path this tool call is about to write, or None."""
    tool_input = data.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    raw_path = tool_input.get("file_path")
    if not isinstance(raw_path, str) or not raw_path:
        return None
    cwd = data.get("cwd")
    return P.canonicalize_resource(raw_path, cwd if isinstance(cwd, str) else None)


def _gate_decision(data: dict[str, object]) -> dict[str, object] | None:
    """Decide whether this write collides with another session's claim.

    Two-stage on purpose. The Valkey index answers "is the board even relevant
    to this path?" with no heavy import — the overwhelmingly common answer is
    no, and that costs one round trip. Only a possible hit pays Postgres, which
    is the authority on who owns the claim and whether it is still active, so a
    stale index can never manufacture a collision that isn't real.
    """
    mode = P.claim_gate_mode()
    if mode == P.GATE_OFF:
        return None
    path = _target_path(data)
    if path is None:
        return None

    index: set[str] | None = None
    with contextlib.suppress(Exception):
        index = _fast_claim_index()
    if index is not None and not any(P.resources_overlap(path, r) for r in index):
        return None  # board is authoritative and this path is unclaimed.

    from lab.crew import claims
    from lab.crew.identity import resolve_self

    ident = resolve_self(data)
    hits = claims.find_collisions(
        path, mode="write", exclude_session=ident.session_id if ident else None
    )
    if not hits:
        return None

    owners = sorted({c.owner_name or c.session_id for c in hits})
    resources = sorted({c.resource for c in hits})
    who = ", ".join(owners)
    reason = (
        f"crew: {who} holds a write claim covering this path "
        f"({', '.join(resources)}). Writing it risks clobbering their work — "
        f"coordinate via `crew msg {owners[0]}`, or proceed if you know it is safe."
    )
    decision = P.GATE_DENY if mode == P.GATE_DENY else P.GATE_ASK
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": decision,
            "permissionDecisionReason": reason,
            "additionalContext": reason,
        }
    }


# ── auto-claim (ADR-069 amendment c) ─────────────────────────────────────────
def _fast_already_claimed(session_id: str, path: str) -> bool:
    """Has this session already auto-claimed ``path`` recently? May raise.

    A pure dedup cache read. False on any doubt (Valkey down, odd reply) — the
    cost of a wrong False is one redundant upsert, while a wrong True would
    leave an actively-edited file unclaimed.
    """
    buf = _auth_prefix() + _resp("SISMEMBER", P.KEY_MY_CLAIMS.format(session_id=session_id), path)
    reply = _fast_roundtrip(buf, read=True)
    return reply.strip().rsplit(b"\r\n", 1)[-1] == b":1"


def _maybe_auto_claim(data: dict[str, object]) -> None:
    """Record that this session is working on the path it is about to write.

    Only reached when the gate found no collision, so this never stacks a
    competing claim on top of someone else's — if there is a conflict the human
    is already being asked, and the outcome is theirs to decide.
    """
    import os

    if not P.auto_claim_enabled() or os.environ.get("LAB_OFFLINE_TESTS"):
        return
    sid = _session_id(data)
    path = _target_path(data)
    if not sid or path is None:
        return
    already = False
    with contextlib.suppress(Exception):
        already = _fast_already_claimed(sid, path)
    if already:
        return
    with contextlib.suppress(Exception):
        _spawn_auto_claim(data, path)


def _spawn_auto_claim(data: dict[str, object], path: str) -> None:
    """Detach the claim write. Same reasoning as the durable heartbeat: this is
    the write hot path, and psycopg's import alone would tax every single edit."""
    import subprocess

    subprocess.Popen(
        [sys.executable, "-m", "lab.crew.hook", "autoclaim", path, json.dumps(data, default=str)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )


def _auto_claim(path: str, payload: str) -> None:
    """Child entry: upsert the auto-claim, then refresh both Valkey caches."""
    from lab.crew import claims, store
    from lab.crew.bus import Bus
    from lab.crew.identity import resolve_self

    data: dict[str, object] = {}
    with contextlib.suppress(Exception):
        parsed = json.loads(payload) if payload else {}
        if isinstance(parsed, dict):
            data = parsed
    ident = resolve_self(data)
    if ident is None:
        return
    with contextlib.suppress(Exception):
        bus = Bus()
        # Already covered by a claim of our own — typically a deliberate glob
        # like `packages/lab-crew/**`. Recording a per-file auto-claim under our
        # own umbrella protects nothing and would add a row per file touched.
        # Cache it anyway so we don't re-check on every edit beneath the glob.
        covered = any(
            P.resources_overlap(path, c.resource) for c in store.claims_for(ident.session_id)
        )
        if not covered:
            store.upsert_auto_claim(ident.session_id, path, ttl_seconds=P.AUTO_CLAIM_TTL_SECONDS)
            claims.refresh_claim_index(bus=bus)
        bus.remember_my_claim(ident.session_id, path)


def _pretooluse(data: dict[str, object]) -> None:
    decision = _gate_decision(data)
    if decision is not None:
        sys.stdout.write(json.dumps(decision))
        return
    _maybe_auto_claim(data)


def _emit_prompt_context(data: dict[str, object]) -> None:
    """Inject pending mail alongside the user's prompt (UserPromptSubmit)."""
    import os

    if os.environ.get("LAB_OFFLINE_TESTS"):
        return
    lines: list[str] = []
    with contextlib.suppress(Exception):
        lines = _drain_inbox(data)
    if not lines:
        return
    context = "\n".join(lines)
    # Both spellings on purpose: the documented UserPromptSubmit schema is a
    # top-level `additionalContext`, while every other crew branch speaks
    # `hookSpecificOutput`. Emitting one shape and being wrong means messages
    # silently vanish — the exact failure being fixed — so emit both and let the
    # harness read whichever it honors.
    sys.stdout.write(
        json.dumps(
            {
                "additionalContext": context,
                "hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": context,
                },
            }
        )
    )


# ── once-per-session heavy branches ──────────────────────────────────────────
def _session_start(data: dict[str, object]) -> None:
    """Register + emit ``sessionTitle`` and an inbox/collision brief on stdout."""
    from lab.crew import claims, inbox, registry
    from lab.crew.identity import resolve_self

    ident = resolve_self(data)
    if ident is None:
        return

    with contextlib.suppress(Exception):
        try:
            registry.register(ident)
        except Exception:
            # Tables may not exist yet on a fresh DB — self-provision once, retry.
            from lab.crew import store

            store.ensure_schema()
            registry.register(ident)

    lines: list[str] = []
    with contextlib.suppress(Exception):
        unread = inbox.fetch(ident, unread_only=True)
        if unread:
            lines.extend(_format_messages(list(unread)))
            # Retire on delivery. Without this the same messages were re-shown at
            # every single start, forever — the inbox had no way to go quiet.
            inbox.mark_read(ident, unread)
    with contextlib.suppress(Exception):
        from lab.crew.bus import Bus

        Bus().clear_unread(ident.session_id)
    with contextlib.suppress(Exception):
        if ident.worktree:
            hits = claims.find_collisions(
                ident.worktree, mode="write", exclude_session=ident.session_id
            )
            if hits:
                owners = sorted({c.owner_name or "?" for c in hits})
                lines.append(f"crew: ⚠ another session claims your worktree ({', '.join(owners)}).")

    out: dict[str, object] = {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "sessionTitle": ident.name,
        }
    }
    if lines:
        out["hookSpecificOutput"]["additionalContext"] = "\n".join(lines)  # type: ignore[index]
    sys.stdout.write(json.dumps(out))


def _session_end(data: dict[str, object]) -> None:
    from lab.crew import registry
    from lab.crew.identity import resolve_self

    ident = resolve_self(data)
    if ident is None:
        return
    with contextlib.suppress(Exception):
        registry.leave(ident.session_id, reason="session-end")


# ── entry point ──────────────────────────────────────────────────────────────
def main(argv: list[str] | None = None) -> int:
    """``crew-hook {session-start,prompt,stop,waiting,session-end}``. Always 0."""
    try:
        args = sys.argv[1:] if argv is None else argv
        verb = args[0] if args else ""
        data = _read_stdin_json()

        if verb == "durable":
            # Detached child branch: durable Postgres heartbeat, off the hot path.
            status = args[1] if len(args) > 1 else P.STATUS_IDLE
            payload = args[2] if len(args) > 2 else ""
            _durable_heartbeat(status, payload)
        elif verb == "autoclaim":
            # Detached child branch: record the claim, off the write hot path.
            _auto_claim(args[1] if len(args) > 1 else "", args[2] if len(args) > 2 else "")
        elif verb in _STATUS_FOR_VERB:
            sid = _session_id(data)
            if sid:
                status = _STATUS_FOR_VERB[verb]
                # Only the prompt turn can inject context, so it is the only one
                # that asks about mail; stop/waiting stay pure fire-and-forget.
                probe = verb == "prompt"
                has_mail = False
                with contextlib.suppress(Exception):
                    has_mail = _fast_emit(sid, status, probe_unread=probe)
                if has_mail:
                    _emit_prompt_context(data)
                # Fork the durable Postgres write so last_seen/pid/pane stay fresh
                # without paying psycopg's import cost on the turn's hot path.
                with contextlib.suppress(Exception):
                    _spawn_durable_heartbeat(data, status)
        elif verb == "pretooluse":
            _pretooluse(data)
        elif verb == "session-start":
            _session_start(data)
        elif verb == "session-end":
            _session_end(data)
    except Exception:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
