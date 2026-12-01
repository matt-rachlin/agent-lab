"""CF-08 — real Valkey + filesystem restart certification for AgentMemory.

Unlike ``tests/unit/platform/test_agent_memory.py`` (hand-rolled fake Redis),
this suite exercises the **real** session tier against a genuine ``valkey-server``
process started on an ephemeral port with no auth — a real server, real TTL, and
the real redis-py wire protocol. It proves the four contract claims CF-08
requires on the real path:

1. **TTL-backed session recovery** — todos mirrored to Valkey carry the session
   TTL and survive a process "restart" (a fresh ``AgentMemory`` against the same
   server recovers them).
2. **Persistence recovery** — the filesystem tier round-trips events + todos.
3. **Budget refusal** — ``render_context`` raises rather than silently
   truncating the goal list when the floor exceeds the budget.
4. **Provenance-preserving ContextPack conversion** — ``to_context_pack`` yields
   a validated pack whose items carry ``agent_memory`` provenance + session id.

The test is real-path by construction; it self-skips only if the ``valkey-server``
binary is genuinely absent (never falls back to a mock).
"""

from __future__ import annotations

import contextlib
import shutil
import socket
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from lab.platform.agent_memory import SESSION_TTL_SECONDS, AgentMemory, new_memory

redis = pytest.importorskip("redis")

_VALKEY_BIN = shutil.which("valkey-server") or shutil.which("redis-server")

pytestmark = pytest.mark.skipif(
    _VALKEY_BIN is None,
    reason="no valkey-server/redis-server binary available for the real-store cert",
)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def live_valkey(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    """Start a throwaway valkey-server (no auth) on an ephemeral port."""
    assert _VALKEY_BIN is not None
    port = _free_port()
    workdir = tmp_path_factory.mktemp("valkey")
    proc = subprocess.Popen(
        [
            _VALKEY_BIN,
            "--port",
            str(port),
            "--save",
            "",
            "--appendonly",
            "no",
            "--dir",
            str(workdir),
            "--daemonize",
            "no",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    client = redis.Redis(host="127.0.0.1", port=port, db=0, socket_timeout=1.0)
    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            if client.ping():
                break
        except Exception:
            time.sleep(0.1)
    else:  # pragma: no cover - startup failure
        proc.terminate()
        pytest.fail("valkey-server did not become ready within 10s")
    try:
        yield {"port": port, "client": client}
    finally:
        with contextlib.suppress(Exception):
            client.shutdown(nosave=True)
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:  # pragma: no cover
            proc.kill()


def _mem(body: str, session: str, live: dict[str, Any], root: Path) -> AgentMemory:
    import os

    os.environ["AGENT_MEMORY_ROOT"] = str(root)
    m = new_memory(body=body, session_id=session)
    m._redis = live["client"]  # inject the REAL client
    m._redis_attempted = True
    return m


def test_ttl_backed_session_recovery(live_valkey: dict[str, Any], tmp_path: Path) -> None:
    body, session = "research_assistant", "live-sess-1"
    m1 = _mem(body, session, live_valkey, tmp_path)
    m1.update_todo("prove the lemma", status="in_progress")
    m1.update_todo("write the finding", status="open")

    # The real key exists with a real TTL close to the session TTL.
    key = f"agent_mem:{body}:{session}"
    client = live_valkey["client"]
    assert client.exists(key) == 1
    ttl = client.ttl(key)
    assert 0 < ttl <= SESSION_TTL_SECONDS

    # "Restart": a brand-new AgentMemory against the same live server recovers
    # the todos from the session tier (no filesystem involved yet).
    m2 = _mem(body, session, live_valkey, tmp_path)
    recovered = m2._load_session_todos()
    assert recovered is not None
    assert {t.item for t in recovered} == {"prove the lemma", "write the finding"}
    assert {t.status for t in recovered} == {"in_progress", "open"}


def test_persistence_recovery_roundtrip(live_valkey: dict[str, Any], tmp_path: Path) -> None:
    body, session = "b", "live-sess-2"
    m1 = _mem(body, session, live_valkey, tmp_path)
    m1.record_event("tool_call", {"tool": "kb_query", "k": 8})
    m1.record_event("tool_result", {"hits": 4})
    m1.update_todo("summarize", status="open")
    m1.save_persistent(summary="halfway there")

    # Restart with a cleared in-memory state; rehydrate from disk + session tier.
    m2 = _mem(body, session, live_valkey, tmp_path)
    m2.load_persistent()
    assert [e.event_type for e in m2.events] == ["tool_call", "tool_result"]
    assert any(t.item == "summarize" for t in m2.todos)


def test_budget_refusal_on_real_path(live_valkey: dict[str, Any], tmp_path: Path) -> None:
    m = _mem("b", "live-sess-3", live_valkey, tmp_path)
    m.update_todo("a goal that will not fit in one token", status="open")
    m.record_event("note", {"text": "some recent event content"})
    with pytest.raises(ValueError, match="exceeds budget"):
        m.render_context(budget_tokens=1)


def test_provenance_preserving_pack_on_real_path(
    live_valkey: dict[str, Any], tmp_path: Path
) -> None:
    from lab.platform.context_pack import ContextPack

    body, session = "b", "live-sess-4"
    m = _mem(body, session, live_valkey, tmp_path)
    m.update_todo("carry me", status="in_progress")
    m.record_event("tool_result", {"hits": 2})

    pack = m.to_context_pack(budget_tokens=10_000)
    assert isinstance(pack, ContextPack)
    # Round-trips through the schema validators (digest + budget + version).
    ContextPack.model_validate_json(pack.model_dump_json())
    assert pack.items
    for item in pack.items:
        assert item.kind == "working_memory"
        assert item.provenance.producer == "agent_memory"
        assert item.provenance.run_id == session
