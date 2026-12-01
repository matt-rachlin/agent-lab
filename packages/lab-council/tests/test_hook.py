"""Claude Code hook emitter tests (R27-R29).

Feeds hook JSON on stdin with a monkeypatched ``socket.create_connection``,
decodes the raw RESP ``PUBLISH`` the hook writes, asserts the §4 envelope,
and asserts a silent ``exit 0`` on both a down Valkey and garbage stdin. No
real Valkey and no ``redis`` client — the hook publishes over a stdlib
socket (OPEN-4: the redis import blew the <10 ms hot-path budget).
"""

from __future__ import annotations

import io
import json
import socket
import sys
from typing import Any

import pytest

from lab.council import hook


class _FakeSocket:
    """Records the bytes the hook sends; never reads back (fire-and-forget)."""

    def __init__(self, fail_send: bool = False) -> None:
        self.sent = b""
        self.closed = False
        self.timeout: float | None = None
        self._fail_send = fail_send

    def settimeout(self, t: float) -> None:
        self.timeout = t

    def sendall(self, data: bytes) -> None:
        if self._fail_send:
            raise BrokenPipeError("reset")
        self.sent += data

    def close(self) -> None:
        self.closed = True


class _Recorder:
    """Stand-in for ``socket.create_connection``; captures address + socket."""

    def __init__(self, fail: bool = False, fail_send: bool = False) -> None:
        self.fail = fail
        self.addr: tuple[str, int] | None = None
        self.sock = _FakeSocket(fail_send=fail_send)

    def __call__(self, address: tuple[str, int], timeout: float | None = None) -> _FakeSocket:
        self.addr = address
        if self.fail:
            raise OSError("connection refused")
        return self.sock


def _install_fake_socket(
    monkeypatch: pytest.MonkeyPatch, fail: bool = False, fail_send: bool = False
) -> _Recorder:
    rec = _Recorder(fail=fail, fail_send=fail_send)
    monkeypatch.setattr(socket, "create_connection", rec)
    return rec


def _parse_resp_array(data: bytes) -> list[str]:
    """Decode a single RESP array of bulk strings (the hook's PUBLISH)."""
    # If an AUTH command precedes it, take only the last command in the buffer.
    # Split on the array header; each command starts with b"*".
    # Simple sequential decoder:
    lines = data.split(b"\r\n")
    args: list[str] = []
    i = 0
    # Find the LAST array (PUBLISH) — walk to the final "*N" header.
    star_idxs = [k for k, ln in enumerate(lines) if ln[:1] == b"*"]
    if not star_idxs:
        return args
    i = star_idxs[-1]
    n = int(lines[i][1:])
    i += 1
    for _ in range(n):
        # lines[i] is b"$len"; lines[i+1] is the payload
        i += 1
        args.append(lines[i].decode("utf-8"))
        i += 1
    return args


def _published_envelope(rec: _Recorder) -> dict[str, Any]:
    args = _parse_resp_array(rec.sock.sent)
    assert args[0] == "PUBLISH"
    assert args[1] == "council:events"
    envelope: dict[str, Any] = json.loads(args[2])
    return envelope


def test_pre_emits_agent_spawn(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = _install_fake_socket(monkeypatch)
    payload = {
        "session_id": "cc-abc",
        "cwd": "/data/lab/code",
        "hook_event_name": "PreToolUse",
        "tool_name": "Agent",
        "tool_input": {"subagent_type": "code-reviewer", "description": "review the diff"},
    }
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    assert hook.main(["pre"]) == 0
    # connected to the default Valkey host/port
    assert rec.addr == ("127.0.0.1", 6379)
    ev = _published_envelope(rec)
    assert ev["schema_version"] == 1
    assert ev["type"] == "agent.spawn"
    assert ev["session_id"] == "cc-abc"
    assert ev["parent_id"] is None
    assert isinstance(ev["event_id"], str)
    assert len(ev["event_id"]) == 36
    assert isinstance(ev["ts"], float)
    assert ev["payload"]["agent_type"] == "code-reviewer"
    assert ev["payload"]["description"] == "review the diff"
    assert ev["payload"]["tool"] == "Agent"
    assert rec.sock.closed is True


def test_resp_wire_format(monkeypatch: pytest.MonkeyPatch) -> None:
    # The raw bytes are a well-formed RESP array: *3 PUBLISH channel payload.
    rec = _install_fake_socket(monkeypatch)
    payload = {"session_id": "s", "tool_name": "Agent", "tool_input": {"subagent_type": "t"}}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    hook.main(["pre"])
    sent = rec.sock.sent
    assert sent.startswith(b"*3\r\n")
    assert b"$7\r\nPUBLISH\r\n" in sent
    assert b"$14\r\ncouncil:events\r\n" in sent


def test_url_with_password_prepends_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = _install_fake_socket(monkeypatch)
    monkeypatch.setenv("COUNCIL_REDIS_URL", "redis://:s3cr3t@10.0.0.5:6380/1")
    payload = {"session_id": "s", "tool_name": "Agent", "tool_input": {"subagent_type": "t"}}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    hook.main(["pre"])
    assert rec.addr == ("10.0.0.5", 6380)
    # AUTH is pipelined before PUBLISH
    assert rec.sock.sent.startswith(b"*2\r\n$4\r\nAUTH\r\n$6\r\ns3cr3t\r\n")
    assert b"PUBLISH" in rec.sock.sent


def test_workflow_tool_defaults_agent_type(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = _install_fake_socket(monkeypatch)
    payload = {"session_id": "cc-1", "tool_name": "Workflow", "tool_input": {"description": "x"}}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    assert hook.main(["pre"]) == 0
    ev = _published_envelope(rec)
    assert ev["payload"]["agent_type"] == "workflow"


def test_description_truncated_to_200(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = _install_fake_socket(monkeypatch)
    long_desc = "z" * 500
    payload = {
        "session_id": "s",
        "tool_name": "Agent",
        "tool_input": {"subagent_type": "t", "description": long_desc},
    }
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    hook.main(["pre"])
    ev = _published_envelope(rec)
    assert len(ev["payload"]["description"]) == 200


def test_post_emits_agent_stop_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = _install_fake_socket(monkeypatch)
    payload = {
        "session_id": "cc-2",
        "tool_name": "Agent",
        "tool_input": {"subagent_type": "planner"},
        "tool_response": {"status": "ok"},
    }
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    hook.main(["post"])
    ev = _published_envelope(rec)
    assert ev["type"] == "agent.stop"
    assert ev["payload"]["ok"] is True
    assert ev["payload"]["agent_type"] == "planner"


def test_post_detects_error_response(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = _install_fake_socket(monkeypatch)
    payload = {
        "session_id": "cc-3",
        "tool_name": "Agent",
        "tool_input": {"subagent_type": "planner"},
        "tool_response": {"is_error": True, "error": "boom"},
    }
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    hook.main(["post"])
    ev = _published_envelope(rec)
    assert ev["payload"]["ok"] is False


def test_subagent_stop_marks_source(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = _install_fake_socket(monkeypatch)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"session_id": "cc-4"})))
    hook.main(["subagent-stop"])
    ev = _published_envelope(rec)
    assert ev["type"] == "agent.stop"
    assert ev["payload"]["source"] == "subagent-stop"
    assert ev["session_id"] == "cc-4"


def test_silent_exit_when_valkey_down(monkeypatch: pytest.MonkeyPatch) -> None:
    # create_connection raises → main must still exit 0, nothing sent
    rec = _install_fake_socket(monkeypatch, fail=True)
    payload = {"session_id": "s", "tool_name": "Agent", "tool_input": {"subagent_type": "t"}}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    assert hook.main(["pre"]) == 0
    assert rec.sock.sent == b""


def test_silent_exit_when_sendall_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    # A mid-send socket error (e.g. RST) still collapses to exit 0.
    rec = _install_fake_socket(monkeypatch, fail_send=True)
    payload = {"session_id": "s", "tool_name": "Agent", "tool_input": {"subagent_type": "t"}}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    assert hook.main(["pre"]) == 0
    assert rec.sock.sent == b""


def test_garbage_stdin_exits_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = _install_fake_socket(monkeypatch)
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json at all {{{"))
    assert hook.main(["pre"]) == 0
    assert rec.sock.sent == b""


def test_empty_stdin_exits_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = _install_fake_socket(monkeypatch)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    assert hook.main(["pre"]) == 0
    assert rec.sock.sent == b""


def test_non_dict_json_exits_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = _install_fake_socket(monkeypatch)
    monkeypatch.setattr(sys, "stdin", io.StringIO("[1, 2, 3]"))
    assert hook.main(["pre"]) == 0
    assert rec.sock.sent == b""


def test_unknown_verb_exits_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = _install_fake_socket(monkeypatch)
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"session_id":"s"}'))
    assert hook.main(["bogus"]) == 0
    assert rec.sock.sent == b""


def test_missing_fields_tolerated(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = _install_fake_socket(monkeypatch)
    # No tool_input, no session_id.
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"tool_name": "Agent"}'))
    assert hook.main(["pre"]) == 0
    ev = _published_envelope(rec)
    assert ev["session_id"] is None
    assert ev["payload"]["agent_type"] is None
    assert ev["payload"]["description"] == ""
