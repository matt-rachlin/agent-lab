"""Identity resolution + deterministic naming (no Postgres)."""

from __future__ import annotations

import pytest
from lab.crew.identity import friendly_name, resolve_self


def test_friendly_name_deterministic() -> None:
    sid = "0d3471df-825e-4c18-abed-08d7b6e684f3"
    assert friendly_name(sid) == friendly_name(sid)
    assert "-" in friendly_name(sid)


def test_friendly_name_varies() -> None:
    names = {friendly_name(f"session-{i}") for i in range(50)}
    assert len(names) > 1  # not all collapsing to one handle


def test_resolve_from_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CREW_SELF_NAME", raising=False)
    monkeypatch.delenv("CREW_SELF_ROLE", raising=False)
    monkeypatch.delenv("TMUX", raising=False)
    ident = resolve_self({"session_id": "abc123", "cwd": "/home/other/scratch"})
    assert ident is not None
    assert ident.session_id == "abc123"
    assert ident.cwd == "/home/other/scratch"
    assert ident.role == "agent"  # /tmp is not a lab zone
    assert ident.name == friendly_name("abc123")


def test_resolve_lab_zone_and_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_SELF_NAME", "conductor")
    ident = resolve_self({"session_id": "xyz", "cwd": "/data/lab/code"})
    assert ident is not None
    assert ident.role == "lab"
    assert ident.name == "conductor"  # explicit override wins


def test_resolve_no_session(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    assert resolve_self({}) is None


# ── durable pid anchor (ADR-069 amendment, 2026-07-15) ───────────────────────
def test_agent_anchor_is_a_live_ancestor_not_this_process() -> None:
    """The pid anchor must be the durable agent process, never our own pid.

    identity.py used to fall back to os.getpid() — the hook's own pid, dead
    milliseconds later — so EVERY session's pid anchor was dead on arrival and
    liveness silently collapsed onto the 30-minute transcript timestamp. The
    anchor is found by walking /proc ancestry to the owning `claude` process.
    """
    import os

    from lab.crew.identity import _agent_pid_and_start, _proc_field

    pid, start = _agent_pid_and_start()
    if pid is None:  # not running under a claude ancestor (e.g. bare CI)
        pytest.skip("no agent ancestor in this process tree")
    assert pid != os.getpid(), "anchor must not be this ephemeral process"
    assert _proc_field(pid, 2) in {"claude", "node"}
    os.kill(pid, 0)  # raises if not alive — the anchor must be a LIVE process
    assert start is not None
    assert start > 0


def test_agent_walk_terminates_without_agent_ancestor(monkeypatch: pytest.MonkeyPatch) -> None:
    """No agent ancestor ⇒ (None, None): record no pid rather than a lie."""
    from lab.crew import identity

    monkeypatch.setattr(identity, "_proc_field", lambda pid, field: "1" if field == 4 else "bash")
    assert identity._agent_pid_and_start() == (None, None)


def test_boot_id_stable_and_present() -> None:
    from lab.crew.identity import boot_id

    first = boot_id()
    assert first
    assert first == boot_id()


def test_resolve_self_records_durable_anchor(monkeypatch: pytest.MonkeyPatch) -> None:
    """resolve_self must never record the calling process's own pid."""
    import os

    from lab.crew import identity

    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sid-anchor-test")
    monkeypatch.delenv("TMUX_PANE", raising=False)
    monkeypatch.setattr(identity, "_agent_pid_and_start", lambda: (4321, 999))
    ident = identity.resolve_self()
    assert ident is not None
    assert ident.pid == 4321 != os.getpid()
    assert ident.meta["anchor_kind"] == "agent"
    assert ident.meta["pane_pid_starttime"] == "999"
    assert ident.meta["boot_id"]


def test_resolve_self_records_no_pid_when_no_anchor(monkeypatch: pytest.MonkeyPatch) -> None:
    """No resolvable anchor ⇒ pid stays None (the reaper then uses weak signals)."""
    from lab.crew import identity

    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sid-anchor-none")
    monkeypatch.delenv("TMUX_PANE", raising=False)
    monkeypatch.setattr(identity, "_agent_pid_and_start", lambda: (None, None))
    monkeypatch.setattr(identity, "_pane_pid_and_start", lambda pane, cwd: (None, None))
    ident = identity.resolve_self()
    assert ident is not None
    assert ident.pid is None
