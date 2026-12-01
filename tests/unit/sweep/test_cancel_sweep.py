"""`cancel_sweep` — signal the runner PID + release the GPU lease.

Isolated from DB/GPU/OS: the pidfile lookup, `os.kill`, GPU-lease status/release,
and pidfile clearing are all boundaries and are mocked. What's tested is the
*decision logic* — who gets signalled, when the lease is released, and that a
dead PID degrades gracefully instead of raising.
"""

from __future__ import annotations

import signal
from typing import Any

import pytest

from lab.sweep.runner import status as status_mod


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    # cancel_sweep sleeps 0.5s as a signal grace period; skip it in tests.
    monkeypatch.setattr("lab.sweep.runner.status.time.sleep", lambda _s: None)


def _wire(
    monkeypatch: pytest.MonkeyPatch,
    *,
    pid: int | None,
    holder: str | None = "sweep-x",
    kill_exc: type[BaseException] | None = None,
) -> dict[str, Any]:
    """Patch cancel_sweep's boundaries; return a dict recording side effects."""
    calls: dict[str, Any] = {"killed": [], "cleared": [], "released": 0}

    monkeypatch.setattr(status_mod, "read_pidfile", lambda slug: pid)

    def _kill(target_pid: int, sig: int) -> None:
        calls["killed"].append((target_pid, sig))
        if kill_exc is not None:
            raise kill_exc()

    monkeypatch.setattr("lab.sweep.runner.status.os.kill", _kill)
    monkeypatch.setattr(status_mod, "gpu_lease_status", lambda: (holder, 30))

    def _release() -> bool:
        calls["released"] += 1
        return True

    monkeypatch.setattr(status_mod, "force_release", _release)
    monkeypatch.setattr(status_mod, "_clear_pidfile", calls["cleared"].append)
    return calls


def test_signals_live_pid_and_releases_lease(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _wire(monkeypatch, pid=1234)
    out = status_mod.cancel_sweep("mysweep")
    assert calls["killed"] == [(1234, signal.SIGTERM)]
    assert out["signaled"] == 1234
    assert out["released_lease"] is True
    assert calls["released"] == 1
    assert calls["cleared"] == ["mysweep"]  # pidfile always cleared


def test_no_pidfile_signals_nothing_but_still_clears(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _wire(monkeypatch, pid=None)
    out = status_mod.cancel_sweep("mysweep")
    assert calls["killed"] == []
    assert out["signaled"] is None
    # lease still released as a backstop, pidfile still cleared
    assert calls["cleared"] == ["mysweep"]


def test_dead_pid_degrades_gracefully(monkeypatch: pytest.MonkeyPatch) -> None:
    # os.kill on an already-gone PID raises ProcessLookupError; cancel must
    # swallow it and report signaled=None rather than propagate.
    calls = _wire(monkeypatch, pid=999, kill_exc=ProcessLookupError)
    out = status_mod.cancel_sweep("mysweep")
    assert out["signaled"] is None
    assert calls["cleared"] == ["mysweep"]


def test_release_lease_false_skips_lease_touch(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _wire(monkeypatch, pid=1234)
    out = status_mod.cancel_sweep("mysweep", release_lease=False)
    assert out["signaled"] == 1234
    assert out["released_lease"] is False
    assert calls["released"] == 0  # force_release never called


def test_no_lease_holder_means_nothing_to_release(monkeypatch: pytest.MonkeyPatch) -> None:
    # release_lease=True but no holder -> force_release NOT called, released_lease False.
    calls = _wire(monkeypatch, pid=1234, holder=None)
    out = status_mod.cancel_sweep("mysweep")
    assert out["released_lease"] is False
    assert calls["released"] == 0
