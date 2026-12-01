"""Dead-man's-switch — lease arming, lapse detection, auto-fire, monitor loop, CLI.

Driven entirely by an injected clock and an in-memory lease store, so the full
arm → renew → lapse → fire cycle runs with no wall-clock wait and no Valkey. The
``ValkeyLeaseStore`` is additionally exercised against ``fakeredis`` to prove the
TTL/SET/GET path (the resource-existence signal) without a live server.

Load-bearing proofs:

- **lapse fires the kill switch exactly once**: with no check-in, once the clock
  passes the deadline the switch fires ``on_lapse`` with a descriptive reason.
- **a check-in prevents firing**: renewing before the deadline keeps the switch OK.
- **disarmed switch never fires**: a fresh (never-armed) switch is inert until the
  monitor arms it.
- **the monitor loop is a real timer**: it polls, sleeps, and returns on lapse —
  wired to the actual :class:`~lab.heddle.runs.killswitch.KillSwitch` in one test so
  a lapse really terminates a live run.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from lab.heddle.runs.bus import Bus
from lab.heddle.runs.deadman import (
    DeadMansSwitch,
    DeadmanState,
    InMemoryLeaseStore,
    ValkeyLeaseStore,
    register,
)
from lab.heddle.runs.events import Event, EventType
from lab.heddle.runs.killswitch import KillSwitch, LabjobRun
from lab.heddle.runs.store import RunStatus, project
from lab.heddle.runs.worker import ListSink
from typer.testing import CliRunner


class FakeClock:
    def __init__(self, start: datetime | None = None) -> None:
        self.t = start or datetime(2026, 7, 21, 12, 0, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += timedelta(seconds=seconds)


class FakeLabjobs:
    def running(self) -> list[LabjobRun]:
        return []

    def terminate(self, job_id: str, *, reason: str, actor: str) -> tuple[bool, str]:
        return True, "terminated"


# --------------------------------------------------------------------------- #
# Lease semantics
# --------------------------------------------------------------------------- #


def test_fresh_switch_is_disarmed() -> None:
    dms = DeadMansSwitch(store=InMemoryLeaseStore(), clock=FakeClock())
    st = dms.status()
    assert st.state is DeadmanState.DISARMED
    assert not st.armed
    assert not st.lapsed


def test_check_in_arms_and_extends_deadline() -> None:
    clk = FakeClock()
    dms = DeadMansSwitch(interval_s=60, store=InMemoryLeaseStore(), clock=clk)
    deadline = dms.check_in()
    assert deadline == clk.t + timedelta(seconds=60)
    st = dms.status()
    assert st.state is DeadmanState.OK
    assert st.seconds_remaining == pytest.approx(60)


def test_lapses_after_interval_without_checkin() -> None:
    clk = FakeClock()
    dms = DeadMansSwitch(interval_s=60, store=InMemoryLeaseStore(), clock=clk)
    dms.check_in()
    clk.advance(59)
    assert dms.status().state is DeadmanState.OK
    clk.advance(2)  # now 61s > 60s window
    assert dms.status().state is DeadmanState.LAPSED


def test_check_in_prevents_lapse() -> None:
    clk = FakeClock()
    dms = DeadMansSwitch(interval_s=60, store=InMemoryLeaseStore(), clock=clk)
    dms.check_in()
    clk.advance(50)
    dms.check_in()  # renew before the deadline
    clk.advance(50)  # 50s since the renew — still inside the window
    assert dms.status().state is DeadmanState.OK


def test_disarm_clears_lease() -> None:
    dms = DeadMansSwitch(store=InMemoryLeaseStore(), clock=FakeClock())
    dms.check_in()
    dms.disarm()
    assert dms.status().state is DeadmanState.DISARMED


# --------------------------------------------------------------------------- #
# Firing
# --------------------------------------------------------------------------- #


def test_fire_calls_on_lapse_with_reason() -> None:
    fired: list[str] = []
    clk = FakeClock()
    dms = DeadMansSwitch(
        name="fleet",
        interval_s=30,
        store=InMemoryLeaseStore(),
        clock=clk,
        on_lapse=fired.append,
    )
    dms.check_in()
    clk.advance(45)
    st = dms.tick()
    assert st.state is DeadmanState.LAPSED
    assert len(fired) == 1
    assert "lapsed" in fired[0]
    assert "fleet" in fired[0]


def test_vanished_lease_after_arm_fails_safe() -> None:
    """A TTL-expired / Valkey-lost lease, observed after arming, fires (fail-safe)."""
    fired: list[str] = []
    store = InMemoryLeaseStore()
    dms = DeadMansSwitch(interval_s=60, store=store, clock=FakeClock(), on_lapse=fired.append)
    dms.check_in()
    store.clear()  # simulate the Valkey key vanishing out from under us
    st = dms.tick()
    assert st.state is DeadmanState.LAPSED
    assert len(fired) == 1


def test_vanished_lease_fail_open_rearms_when_configured() -> None:
    fired: list[str] = []
    store = InMemoryLeaseStore()
    dms = DeadMansSwitch(
        interval_s=60,
        store=store,
        clock=FakeClock(),
        on_lapse=fired.append,
        fail_safe=False,
    )
    dms.check_in()
    store.clear()
    st = dms.tick()
    assert st.state is DeadmanState.OK  # re-armed instead of firing
    assert fired == []


def test_explicit_disarm_does_not_fail_safe() -> None:
    fired: list[str] = []
    dms = DeadMansSwitch(
        interval_s=60, store=InMemoryLeaseStore(), clock=FakeClock(), on_lapse=fired.append
    )
    dms.check_in()
    dms.disarm()  # deliberate stand-down — must NOT fire
    st = dms.tick(arm_if_disarmed=False)
    assert st.state is DeadmanState.DISARMED
    assert fired == []


def test_tick_arms_a_disarmed_switch_without_firing() -> None:
    fired: list[str] = []
    dms = DeadMansSwitch(store=InMemoryLeaseStore(), clock=FakeClock(), on_lapse=fired.append)
    st = dms.tick()  # first observation of a disarmed switch => arm
    assert st.state is DeadmanState.OK
    assert fired == []


def test_monitor_loop_fires_on_lapse() -> None:
    clk = FakeClock()
    fired: list[str] = []
    dms = DeadMansSwitch(
        interval_s=10,
        store=InMemoryLeaseStore(),
        clock=clk,
        on_lapse=fired.append,
    )

    # A fake sleep that advances the clock, so the real poll loop lapses on its own.
    def _sleep(seconds: float) -> None:
        clk.advance(4)  # 3 polls * 4s = 12s > 10s window

    final = dms.monitor(poll_interval_s=4, sleep=_sleep, max_ticks=10)
    assert final.state is DeadmanState.LAPSED
    assert len(fired) == 1


def test_monitor_stops_at_max_ticks_if_kept_alive() -> None:
    clk = FakeClock()
    dms = DeadMansSwitch(interval_s=100, store=InMemoryLeaseStore(), clock=clk)
    ticks: list[int] = []
    final = dms.monitor(
        poll_interval_s=1,
        sleep=lambda s: clk.advance(1),
        max_ticks=3,
        on_tick=lambda n, st: ticks.append(n),
    )
    assert ticks == [1, 2, 3]
    assert final.state is DeadmanState.OK  # never lapsed (deadline far off)


# --------------------------------------------------------------------------- #
# End-to-end: a lapse really kills a live run through the kill switch
# --------------------------------------------------------------------------- #


def test_lapse_actually_terminates_live_run(fake_bus_client) -> None:  # type: ignore[no-untyped-def]
    sink = ListSink()
    sink.append_event(
        Event.new(
            "live-run",
            EventType.RUN_STARTED,
            "orchestrator",
            {"agent": "a", "goal": "g", "container": "c1"},
        )
    )

    class _Killer:
        def __init__(self) -> None:
            self.killed: list[str] = []

        def kill(self, container: str, *, signal_name: str = "KILL") -> tuple[bool, str]:
            self.killed.append(container)
            return True, "ok"

    killer = _Killer()
    ks = KillSwitch(
        sink, bus=Bus(client=fake_bus_client), labjobs=FakeLabjobs(), container_killer=killer
    )

    clk = FakeClock()
    dms = DeadMansSwitch(
        interval_s=5,
        store=InMemoryLeaseStore(),
        clock=clk,
        on_lapse=lambda reason: ks.trigger(reason=reason, actor="deadman"),
    )
    dms.check_in()
    clk.advance(10)  # lapse
    dms.tick()

    assert killer.killed == ["c1"]
    assert project(sink.replay("live-run")).status is RunStatus.ERRORED


# --------------------------------------------------------------------------- #
# ValkeyLeaseStore against fakeredis — the TTL/SET/GET resource-existence path
# --------------------------------------------------------------------------- #


def test_valkey_lease_store_roundtrip() -> None:
    fakeredis = pytest.importorskip("fakeredis")
    client = fakeredis.FakeStrictRedis(decode_responses=True)
    store = ValkeyLeaseStore("test", client=client)
    deadline = datetime.now(UTC) + timedelta(seconds=120)
    store.renew(deadline)
    read = store.read()
    assert read is not None
    assert abs((read - deadline).total_seconds()) < 1
    # Key exists (the live signal) with a TTL set.
    assert client.ttl("heddle:deadman:test") > 0
    store.clear()
    assert store.read() is None  # key gone == lapsed/disarmed (resource-existence)


def test_valkey_lease_store_degrades_when_client_none() -> None:
    store = ValkeyLeaseStore("x", client=None)
    store.renew(datetime.now(UTC) + timedelta(seconds=60))  # no raise
    assert store.read() is None


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def test_cli_check_in_status_disarm(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import typer

    fakeredis = pytest.importorskip("fakeredis")
    client = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(
        "lab.heddle.runs.deadman.ValkeyLeaseStore",
        lambda name=..., **k: ValkeyLeaseStore("cli", client=client),
    )

    app = typer.Typer()
    register(app)
    runner = CliRunner()

    r1 = runner.invoke(app, ["deadman", "status"])
    assert "DISARMED" in r1.output

    r2 = runner.invoke(app, ["deadman", "check-in", "--interval", "300"])
    assert r2.exit_code == 0
    assert "armed" in r2.output

    r3 = runner.invoke(app, ["deadman", "status"])
    assert "OK" in r3.output

    r4 = runner.invoke(app, ["deadman", "disarm"])
    assert r4.exit_code == 0
