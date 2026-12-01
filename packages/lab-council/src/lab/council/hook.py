"""Claude Code hook emitter — ``council-hook`` (R27-R29).

Wired into ``~/.claude/settings.json`` as ``PreToolUse`` / ``PostToolUse``
(matcher ``Agent|Workflow``) and ``SubagentStop`` hooks. It reads the hook
JSON on stdin, maps it to an ``agent.spawn`` / ``agent.stop`` council event,
and publishes ONE message to ``council:events`` in the §4 envelope.

**Hot path (R28, OPEN-4, <10 ms budget).** This module is deliberately
self-contained and imports **only the standard library** — no ``redis``, no
pydantic, no ``lab.platform``, no ``lab.council`` submodule that pulls them
(the package ``__init__`` is lazy for exactly this reason). Importing the
``redis`` client cost ~97 ms of wall time (it dominated the hook), so the
publish is a stdlib-only raw-socket **RESP** ``PUBLISH`` to Valkey: open a
TCP socket (50 ms timeout), send one ``PUBLISH council:events <payload>``
command, close, read nothing (fire-and-forget). ANY failure — Valkey down,
malformed stdin, missing fields — results in a silent ``exit 0`` so the
wrapped tool call is never blocked or failed (R28).

Bus only, never Postgres (R29): a collector (the TUI or ``council collector``)
persists ``agent.*`` events into ``council.events`` asynchronously.
"""

from __future__ import annotations

import contextlib
import json
import os
import socket
import sys
import time
import uuid
from urllib.parse import unquote, urlsplit

SCHEMA_VERSION = 1
CHANNEL_EVENTS = "council:events"
_DESC_TRUNCATE = 200
# Tight caps so a slow/absent Valkey never eats into the tool-call latency.
_SOCKET_TIMEOUT = 0.05
_DEFAULT_HOST = "127.0.0.1"
_DEFAULT_PORT = 6379


def _redis_url() -> str:
    """Resolve the Valkey/Redis URL with the same chain as ``bus.py``.

    Re-implemented with stdlib only (no ``lab.council.bus`` import) to keep
    the hot-path import surface minimal (R28): ``COUNCIL_REDIS_URL`` first,
    then the shared ``LABJOBS_REDIS_URL``, then the box default.
    """
    return (
        os.environ.get("COUNCIL_REDIS_URL")
        or os.environ.get("LABJOBS_REDIS_URL")
        or "redis://127.0.0.1:6379/0"
    )


def _parse_redis_url(url: str) -> tuple[str, int, str | None]:
    """Extract ``(host, port, password)`` from a redis URL (stdlib only).

    Tolerant: falls back to ``127.0.0.1:6379`` and no auth for anything it
    can't parse. The db index is irrelevant to ``PUBLISH`` (pub/sub is not
    db-scoped) so it is ignored.
    """
    try:
        parts = urlsplit(url)
        host = parts.hostname or _DEFAULT_HOST
        port = parts.port or _DEFAULT_PORT
        password = unquote(parts.password) if parts.password else None
        return host, port, password
    except Exception:
        return _DEFAULT_HOST, _DEFAULT_PORT, None


def _resp_command(*args: str) -> bytes:
    """Encode a Redis command as a RESP array of bulk strings."""
    out = [f"*{len(args)}\r\n".encode()]
    for a in args:
        b = a.encode("utf-8")
        out.append(f"${len(b)}\r\n".encode())
        out.append(b)
        out.append(b"\r\n")
    return b"".join(out)


def _read_stdin_json() -> dict[str, object] | None:
    """Read + parse the hook JSON on stdin. ``None`` on empty/invalid input."""
    raw = sys.stdin.read()
    if not raw or not raw.strip():
        return None
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    return data


def _truncate(text: object, limit: int = _DESC_TRUNCATE) -> str:
    s = "" if text is None else str(text)
    return s[:limit]


def _response_ok(tool_response: object) -> bool:
    """Best-effort read of PostToolUse ``tool_response`` for an error signal.

    Claude Code's tool_response shape varies by tool; treat an explicit
    error marker as failure and default to ``True`` otherwise.
    """
    if isinstance(tool_response, dict):
        if tool_response.get("is_error") is True:
            return False
        status = tool_response.get("status")
        if isinstance(status, str) and status.lower() in ("error", "failed", "failure"):
            return False
        if "error" in tool_response and tool_response.get("error"):
            return False
    return True


def _build_event(verb: str, data: dict[str, object]) -> dict[str, object] | None:
    """Map a hook payload to a council event envelope (design §4).

    Returns ``None`` for an unknown verb (the ``main`` guard already rejects
    those, but this keeps the mapper total).
    """
    tool_name = data.get("tool_name")
    tool_input = data.get("tool_input")
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    session_id = data.get("session_id")
    session_id = str(session_id) if session_id is not None else None

    if verb == "pre":
        # Workflow tool has no subagent_type; label it "workflow".
        agent_type = tool_input.get("subagent_type")
        if not agent_type:
            agent_type = "workflow" if tool_name == "Workflow" else None
        event_type = "agent.spawn"
        payload: dict[str, object] = {
            "agent_type": agent_type,
            "description": _truncate(tool_input.get("description")),
            "tool": tool_name,
        }
    elif verb == "post":
        agent_type = tool_input.get("subagent_type")
        if not agent_type:
            agent_type = "workflow" if tool_name == "Workflow" else None
        event_type = "agent.stop"
        payload = {
            "agent_type": agent_type,
            "tool": tool_name,
            "ok": _response_ok(data.get("tool_response")),
        }
    elif verb == "subagent-stop":
        event_type = "agent.stop"
        payload = {
            "agent_type": None,
            "tool": tool_name,
            "ok": True,
            "source": "subagent-stop",
        }
    else:
        return None

    return {
        "schema_version": SCHEMA_VERSION,
        "event_id": str(uuid.uuid4()),
        "ts": time.time(),
        "type": event_type,
        "session_id": session_id,
        "parent_id": None,
        "payload": payload,
    }


def _publish(event: dict[str, object]) -> None:
    """Fire-and-forget ``PUBLISH council:events <payload>`` over a raw socket.

    Stdlib only — no ``redis`` client (its ~97 ms import blew the <10 ms
    hot-path budget, R28). Opens a TCP socket with a 50 ms timeout, sends one
    RESP ``PUBLISH`` (pipelined after ``AUTH`` if the URL carries a password),
    then closes without reading the reply. Raises on any failure; the caller
    swallows it into a silent ``exit 0``.
    """
    host, port, password = _parse_redis_url(_redis_url())
    payload = json.dumps(event)
    buf = _resp_command("AUTH", password) if password else b""
    buf += _resp_command("PUBLISH", CHANNEL_EVENTS, payload)
    sock = socket.create_connection((host, port), timeout=_SOCKET_TIMEOUT)
    try:
        sock.settimeout(_SOCKET_TIMEOUT)
        sock.sendall(buf)
    finally:
        with contextlib.suppress(Exception):
            sock.close()


def main(argv: list[str] | None = None) -> int:
    """Entry point for ``council-hook {pre,post,subagent-stop}``.

    Always returns 0 (R28) — the hook must never block or fail the wrapped
    tool call. Any exception at any stage collapses to a silent success.
    """
    try:
        args = sys.argv[1:] if argv is None else argv
        verb = args[0] if args else ""
        if verb not in ("pre", "post", "subagent-stop"):
            return 0
        data = _read_stdin_json()
        if data is None:
            return 0
        event = _build_event(verb, data)
        if event is None:
            return 0
        _publish(event)
    except Exception:
        # Silent-no-op: never surface anything to the wrapped tool call.
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
