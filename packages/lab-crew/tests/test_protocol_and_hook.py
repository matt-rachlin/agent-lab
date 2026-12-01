"""Connection resolution, RESP encoding, and hook fail-open (no Postgres/Valkey)."""

from __future__ import annotations

import json

import lab.crew.hook as hook
import lab.crew.protocol as protocol
import pytest


def test_redis_url_chain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CREW_REDIS_URL", raising=False)
    monkeypatch.delenv("LABJOBS_REDIS_URL", raising=False)
    assert protocol.redis_url() == protocol._DEFAULT_REDIS_URL
    monkeypatch.setenv("LABJOBS_REDIS_URL", "redis://x:1/0")
    assert protocol.redis_url() == "redis://x:1/0"
    monkeypatch.setenv("CREW_REDIS_URL", "redis://y:2/0")
    assert protocol.redis_url() == "redis://y:2/0"  # CREW_ wins


def test_pg_dsn_chain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CREW_PG_DSN", raising=False)
    monkeypatch.delenv("LAB_PG_DSN", raising=False)
    assert protocol.pg_dsn() == protocol._DEFAULT_PG_DSN
    monkeypatch.setenv("CREW_PG_DSN", "postgresql://z@/lab")
    assert protocol.pg_dsn() == "postgresql://z@/lab"


def test_resp_encoding() -> None:
    assert hook._resp("PING") == b"*1\r\n$4\r\nPING\r\n"
    assert hook._resp("SET", "k", "v") == b"*3\r\n$3\r\nSET\r\n$1\r\nk\r\n$1\r\nv\r\n"


def test_parse_redis_url() -> None:
    assert hook._parse_redis_url("redis://127.0.0.1:6379/0") == ("127.0.0.1", 6379, None)
    assert hook._parse_redis_url("redis://:secret@host:6380/1") == ("host", 6380, "secret")
    assert hook._parse_redis_url("garbage")[0:2] == ("127.0.0.1", 6379)


def test_hook_always_returns_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    # Point at a dead Valkey so _fast_emit fails; the hook must still exit 0.
    monkeypatch.setenv("CREW_REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "test-sid")
    # This verb spawns the durable-heartbeat child, which writes the REAL
    # roster. LAB_OFFLINE_TESTS (set by `just test`) makes it a no-op; assert
    # here too so the guard cannot be refactored away silently.
    monkeypatch.setenv("LAB_OFFLINE_TESTS", "1")
    # Belt-and-braces: even if the guard regressed, this test cannot write.
    monkeypatch.setattr(hook, "_spawn_durable_heartbeat", lambda *a, **k: None)
    monkeypatch.setattr("sys.stdin", _FakeStdin(""))
    assert hook.main(["prompt"]) == 0
    assert hook.main(["bogus-verb"]) == 0
    assert hook.main([]) == 0


class _FakeStdin:
    def __init__(self, data: str) -> None:
        self._data = data

    def read(self) -> str:
        return self._data


def test_redis_url_lab_fallback_and_password_splice(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "CREW_REDIS_URL",
        "LAB_REDIS_URL",
        "LABJOBS_REDIS_URL",
        "LAB_VALKEY_PASSWORD",
        "LAB_VALKEY_PASSWORD_FILE",
    ):
        monkeypatch.delenv(var, raising=False)
    # LAB_REDIS_URL (settings field) is honored, ahead of LABJOBS_.
    monkeypatch.setenv("LABJOBS_REDIS_URL", "redis://jobs:1/0")
    monkeypatch.setenv("LAB_REDIS_URL", "redis://:pw@lab:2/0")
    assert protocol.redis_url() == "redis://:pw@lab:2/0"
    # Password splice: bare URL + LAB_VALKEY_PASSWORD → credentials embedded.
    monkeypatch.setenv("LAB_REDIS_URL", "redis://127.0.0.1:6379/0")
    monkeypatch.setenv("LAB_VALKEY_PASSWORD", "s3cret")
    assert protocol.redis_url() == "redis://:s3cret@127.0.0.1:6379/0"
    # A URL that already carries credentials is never rewritten.
    monkeypatch.setenv("LAB_REDIS_URL", "redis://:already@h:3/0")
    assert protocol.redis_url() == "redis://:already@h:3/0"


def test_durable_child_uses_the_parent_resolved_anchor(monkeypatch: pytest.MonkeyPatch) -> None:
    """The detached heartbeat child must NOT blank the pid anchor.

    _spawn_durable_heartbeat forks with start_new_session=True, so the child is
    reparented to init before it runs and its /proc walk can never reach
    `claude`: resolve_self() returns pid=None there. Writing that NULL over the
    good SessionStart anchor sent every multi-turn session back to 30-minute
    transcript-TTL liveness — the exact failure ADR-069's amendment abolishes.
    The parent (intact ancestry) resolves and hands the anchor down.
    """
    from dataclasses import replace as _replace

    from lab.crew import hook, store
    from lab.crew.identity import SelfIdentity, resolve_self

    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sid-anchor-handoff")
    base = resolve_self({})
    assert base is not None
    # The child's view: no agent ancestor ⇒ pid None (what actually happens).
    child_ident = _replace(base, pid=None, meta={})
    monkeypatch.setattr(hook, "resolve_self", lambda *a, **k: child_ident, raising=False)
    monkeypatch.setattr(
        "lab.crew.identity.resolve_self", lambda *a, **k: child_ident, raising=False
    )

    captured: dict[str, object] = {}

    def _fake_upsert(ident: SelfIdentity, **kw: object) -> None:
        captured["pid"] = ident.pid
        captured["meta"] = ident.meta

    monkeypatch.setattr(store, "upsert_session", _fake_upsert)

    payload = json.dumps(
        {
            "session_id": "sid-anchor-handoff",
            hook._ANCHOR_KEY: {
                "pid": 4321,
                "meta": {"anchor_kind": "agent", "pane_pid_starttime": "999"},
            },
        }
    )
    hook._durable_heartbeat("busy", payload)
    assert captured["pid"] == 4321, "child dropped the parent-resolved anchor"
    assert captured["meta"]["anchor_kind"] == "agent"  # type: ignore[index]


def test_durable_heartbeat_never_writes_the_live_roster_under_tests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """LAB_OFFLINE_TESTS must make the durable-heartbeat spawn a no-op.

    The unit suite drives hook.main(["prompt"]) with a synthetic session id. It
    can mock Valkey but not the detached PG-writing child, so every `just check`
    stamped a phantom row into the production roster — and once the parent began
    resolving a real anchor, that phantom carried the gate-runner's own live pid
    and superseded the running session. A test must never mutate live state.
    """
    monkeypatch.setenv("LAB_OFFLINE_TESTS", "1")
    calls: list[object] = []
    monkeypatch.setattr("subprocess.Popen", lambda *a, **k: calls.append(a))
    hook._spawn_durable_heartbeat({"session_id": "test-sid"}, "busy")
    assert calls == [], "spawned a real child despite LAB_OFFLINE_TESTS"
