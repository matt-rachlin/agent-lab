"""The Valkey bus must degrade to a silent no-op, never raise (no Valkey)."""

from __future__ import annotations

import pytest
from lab.crew.bus import Bus


@pytest.fixture(autouse=True)
def _dead_valkey(monkeypatch: pytest.MonkeyPatch) -> None:
    # Port 1 refuses connections → Bus construction disables itself.
    monkeypatch.setenv("CREW_REDIS_URL", "redis://127.0.0.1:1/0")


def test_bus_disabled_when_down() -> None:
    bus = Bus()
    assert bus.enabled is False


def test_emit_and_heartbeat_never_raise() -> None:
    bus = Bus()
    # None of these may raise even though Valkey is unreachable.
    bus.emit("session.status", session_id="s1", status="busy")
    bus.heartbeat("s1")
    assert bus.is_alive("s1") is False
