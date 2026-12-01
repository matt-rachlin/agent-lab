"""Reaper resource-existence liveness (no Postgres/Valkey/tmux).

Every anchor source (tmux panes, pid+start-time, transcript mtime, Valkey
heartbeat) is mocked the way the other crew tests mock their substrate. These
lock in the false-reap fix: a session with ANY live anchor is never reaped
regardless of ``last_seen`` age, and a gone row with a live anchor is
resurrected.
"""

from __future__ import annotations

import os
import socket
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import lab.crew.protocol as P
import lab.crew.reaper as reaper
import pytest
from lab.crew import store
from lab.crew.bus import Bus
from lab.crew.identity import boot_id
from lab.crew.store import Session


class _FakeBus:
    """Valkey down: heartbeat anchor always absent, emits are no-ops."""

    def is_alive(self, session_id: str) -> bool:
        return False

    def emit(self, *a: object, **k: object) -> None:
        return None


def _session(**kw: object) -> Session:
    now = datetime.now(UTC)
    base: dict[str, object] = {
        "session_id": "sid-1",
        "name": "opal-walrus",
        "role": "lab",
        "host": socket.gethostname(),
        "cwd": "/data/lab/code",
        "worktree": "/data/lab/code",
        "branch": "main",
        "pid": None,
        "tmux_session": None,
        "transcript_path": None,
        "status": P.STATUS_IDLE,
        "activity": None,
        "gpu_holder": False,
        "started_at": now - timedelta(hours=8),
        "last_seen": now - timedelta(hours=1),  # deliberately STALE
        "meta": {},
    }
    base.update(kw)
    return Session(**base)  # type: ignore[arg-type]


@pytest.fixture
def spy(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[str]]:
    """Capture store side-effects; default panes/pid/proc to 'nothing alive'."""
    calls: dict[str, list[str]] = {"gone": [], "alive": []}

    def _mark_gone(sid: str) -> None:
        calls["gone"].append(sid)

    def _set_status(sid: str, status: str, *a: object, **k: object) -> None:
        calls["alive"].append(sid)

    def _no_panes() -> set[str]:
        return set()

    monkeypatch.setattr(store, "mark_gone", _mark_gone)
    monkeypatch.setattr(store, "set_status", _set_status)
    # Default: tmux reachable with no panes, every pid dead, no matching starttime.
    monkeypatch.setattr(reaper, "_tmux_panes", _no_panes)

    def _dead_kill(pid: int, sig: int) -> None:
        raise ProcessLookupError

    monkeypatch.setattr(os, "kill", _dead_kill)
    monkeypatch.setattr(reaper, "proc_starttime", lambda pid: None)
    return calls


def _run(monkeypatch: pytest.MonkeyPatch, session: Session) -> list[str]:
    monkeypatch.setattr(store, "list_sessions", lambda include_gone=False: [session])
    return reaper.reap(bus=cast(Bus, _FakeBus()))


def test_live_tmux_pane_not_reaped_despite_stale_last_seen(
    monkeypatch: pytest.MonkeyPatch, spy: dict[str, list[str]]
) -> None:
    monkeypatch.setattr(reaper, "_tmux_panes", lambda: {"%3", "%1"})
    s = _session(tmux_session="%3", last_seen=datetime.now(UTC) - timedelta(hours=1))
    reaped = _run(monkeypatch, s)
    assert reaped == []
    assert spy["gone"] == []


def test_dead_pane_but_live_pid_and_starttime_not_reaped(
    monkeypatch: pytest.MonkeyPatch, spy: dict[str, list[str]]
) -> None:
    monkeypatch.setattr(reaper, "_tmux_panes", lambda: {"%1"})  # %9 not present
    monkeypatch.setattr(os, "kill", lambda pid, sig: None)  # pid alive
    monkeypatch.setattr(reaper, "proc_starttime", lambda pid: 777)
    s = _session(
        tmux_session="%9", pid=4321, meta={"pane_pid": "4321", "pane_pid_starttime": "777"}
    )
    reaped = _run(monkeypatch, s)
    assert reaped == []
    assert spy["gone"] == []


def test_fresh_transcript_within_grace_not_reaped(
    monkeypatch: pytest.MonkeyPatch, spy: dict[str, list[str]], tmp_path: Path
) -> None:
    tp = tmp_path / "sid.jsonl"
    tp.write_text("{}")  # mtime == now → within the 1800s grace
    s = _session(transcript_path=str(tp))
    reaped = _run(monkeypatch, s)
    assert reaped == []
    assert spy["gone"] == []


def test_genuinely_dead_session_is_reaped(
    monkeypatch: pytest.MonkeyPatch, spy: dict[str, list[str]], tmp_path: Path
) -> None:
    import os

    tp = tmp_path / "sid.jsonl"
    tp.write_text("{}")
    old = datetime.now(UTC) - timedelta(hours=3)
    os.utime(tp, (old.timestamp(), old.timestamp()))  # transcript stale
    s = _session(tmux_session="%9", pid=4321, transcript_path=str(tp))
    reaped = _run(monkeypatch, s)
    assert reaped == ["opal-walrus"]
    assert spy["gone"] == ["sid-1"]


def test_gone_session_with_live_anchor_is_resurrected(
    monkeypatch: pytest.MonkeyPatch, spy: dict[str, list[str]]
) -> None:
    monkeypatch.setattr(reaper, "_tmux_panes", lambda: {"%3"})
    s = _session(status=P.STATUS_GONE, tmux_session="%3")
    reaped = _run(monkeypatch, s)
    assert reaped == []  # resurrection is not a reap
    assert spy["alive"] == ["sid-1"]  # set_status(idle) called
    assert spy["gone"] == []


def test_pid_reuse_guard_treats_mismatched_starttime_as_dead(
    monkeypatch: pytest.MonkeyPatch, spy: dict[str, list[str]]
) -> None:
    monkeypatch.setattr(os, "kill", lambda pid, sig: None)  # recycled pid IS alive
    monkeypatch.setattr(reaper, "proc_starttime", lambda pid: 999)  # but different process
    s = _session(pid=4321, meta={"pane_pid_starttime": "100"})
    reaped = _run(monkeypatch, s)
    assert reaped == ["opal-walrus"]
    assert spy["gone"] == ["sid-1"]


def test_tmux_unreachable_is_conservative_never_reaps_paned_session(
    monkeypatch: pytest.MonkeyPatch, spy: dict[str, list[str]]
) -> None:
    monkeypatch.setattr(reaper, "_tmux_panes", lambda: None)  # tmux unreachable
    s = _session(tmux_session="%3")  # only anchor is the pane we cannot verify
    reaped = _run(monkeypatch, s)
    assert reaped == []
    assert spy["gone"] == []


# ── anchor precedence (ADR-069 amendment, 2026-07-15) ────────────────────────
def test_crashed_session_reaped_in_one_sweep_despite_fresh_transcript(
    monkeypatch: pytest.MonkeyPatch, spy: dict[str, list[str]], tmp_path: Path
) -> None:
    """A definitive DEAD pid beats a fresh transcript — reap now, not in 30 min.

    The 2026-07-15 incident: a logout killed every session; each was held "alive"
    by its 30-minute transcript grace, lingered on the roster, then reaped in one
    batch when the grace lapsed — read as `crew evict` nuking everything. With
    precedence the crash is caught on the very next sweep.
    """
    transcript = tmp_path / "session.jsonl"
    transcript.write_text("{}")  # mtime = now → the old OR kept this row alive
    s = _session(
        pid=999999999,  # dead (spy's os.kill raises ProcessLookupError)
        transcript_path=str(transcript),
        meta={"anchor_kind": "agent", "boot_id": boot_id(), "pane_pid_starttime": "123"},
    )
    assert _run(monkeypatch, s) == ["opal-walrus"]
    assert spy["gone"] == ["sid-1"]


def test_live_pid_never_reaped_however_stale(
    monkeypatch: pytest.MonkeyPatch, spy: dict[str, list[str]]
) -> None:
    """A live agent pid is proof of life — no timestamp may reap it.

    This is the 2026-07-14 false-reap guarantee, now resting on an anchor that
    actually works (the walked-to `claude` pid, not the dead hook pid).
    """
    monkeypatch.setattr(os, "kill", lambda pid, sig: None)  # pid alive
    monkeypatch.setattr(reaper, "proc_starttime", lambda pid: 4242)
    s = _session(  # last_seen is 1h stale, no transcript, Valkey down
        pid=4321,
        meta={"anchor_kind": "agent", "boot_id": boot_id(), "pane_pid_starttime": "4242"},
    )
    assert _run(monkeypatch, s) == []
    assert spy["gone"] == []


def test_pid_reuse_across_boot_is_not_life(
    monkeypatch: pytest.MonkeyPatch, spy: dict[str, list[str]]
) -> None:
    """A pid recorded in a PREVIOUS boot proves nothing — never read as alive.

    After a reboot the pid may be reused by an unrelated process; the row has no
    definitive anchor this boot, so it falls back to the weak signals (none here)
    and is correctly reaped rather than resurrected by coincidence.
    """
    monkeypatch.setattr(os, "kill", lambda pid, sig: None)  # pid "alive" (reused)
    monkeypatch.setattr(reaper, "proc_starttime", lambda pid: 4242)
    s = _session(
        pid=4321,
        meta={"anchor_kind": "agent", "boot_id": "some-other-boot", "pane_pid_starttime": "4242"},
    )
    assert _run(monkeypatch, s) == ["opal-walrus"]


def test_no_pid_anchor_still_honors_transcript_grace(
    monkeypatch: pytest.MonkeyPatch, spy: dict[str, list[str]], tmp_path: Path
) -> None:
    """Rows we cannot probe keep the old weak-signal behavior (no regression)."""
    transcript = tmp_path / "session.jsonl"
    transcript.write_text("{}")
    s = _session(pid=None, transcript_path=str(transcript))
    assert _run(monkeypatch, s) == []
    assert spy["gone"] == []


def test_remote_host_never_judged_by_our_proc(
    monkeypatch: pytest.MonkeyPatch, spy: dict[str, list[str]]
) -> None:
    """Another host's pid is not ours to probe — reap only same-host rows."""
    s = _session(host="other-box", pid=999999999, meta={"anchor_kind": "agent"})
    assert _run(monkeypatch, s) == []
    assert spy["gone"] == []


def test_legacy_row_pid_is_never_authoritative(
    monkeypatch: pytest.MonkeyPatch, spy: dict[str, list[str]], tmp_path: Path
) -> None:
    """A row without ``anchor_kind`` predates the anchor fix — never judge on its pid.

    Pre-2026-07-15 rows recorded the ephemeral hook pid (already dead when
    written). Treating that as authoritative instantly reaps LIVE sessions —
    which is exactly what happened on rollout before this guard existed (two
    live peers reaped). Such rows fall back to weak signals until they
    re-register a real anchor.
    """
    transcript = tmp_path / "session.jsonl"
    transcript.write_text("{}")
    s = _session(pid=999999999, transcript_path=str(transcript), meta={})  # no anchor_kind
    assert _run(monkeypatch, s) == []
    assert spy["gone"] == []


def test_superseded_session_does_not_inherit_life_from_shared_pid(
    monkeypatch: pytest.MonkeyPatch, spy: dict[str, list[str]]
) -> None:
    """One claude process serves many session ids — only the newest owns the pid.

    /clear, --resume and compaction re-exec all mint a new session id under the
    SAME pid. Without supersession every retired session would sit on the roster
    as idle forever ("dead sessions stayed in crew").
    """
    monkeypatch.setattr(os, "kill", lambda pid, sig: None)  # the shared process IS alive
    monkeypatch.setattr(reaper, "proc_starttime", lambda pid: 4242)
    meta = {"anchor_kind": "agent", "boot_id": boot_id(), "pane_pid_starttime": "4242"}
    now = datetime.now(UTC)
    old = _session(
        session_id="sid-old",
        name="calm-kestrel",
        pid=3771053,
        meta=dict(meta),
        last_seen=now - timedelta(minutes=30),
    )
    new = _session(
        session_id="sid-new", name="brisk-willow", pid=3771053, meta=dict(meta), last_seen=now
    )
    monkeypatch.setattr(store, "list_sessions", lambda include_gone=False: [old, new])
    reaped = reaper.reap(bus=cast(Bus, _FakeBus()))
    assert reaped == ["calm-kestrel"], "the superseded row must not inherit the pid's life"
    assert "sid-new" not in spy["gone"]
