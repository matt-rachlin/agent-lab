"""Run supervisor — the shared spawn core (offline).

Every test runs offline in the test-convention of :mod:`test_steering`: a
per-run ``ListSink`` injected via ``store_factory`` (so the worker + its steering
handler share a gap-free seq stream) and a fakeredis-backed :class:`~heddle.bus.Bus`
injected via ``bus_factory`` (so a command published from the test reaches the
spawned run over the same in-process stream).

The supervisor always binds a ``Steering`` to a spawned run (that is the point —
runs stay steerable), so a confirmation-gated spec (``echo``'s ``shell_exec``)
blocks at its gate awaiting an explicit approve — gate-not-bypass. The finish /
ordering / concurrency tests therefore use a registered *no-tool* stub spec that
runs to ``RunFinished`` with no gate; the interrupt test uses ``echo`` precisely
because it blocks, then drives it to a terminal state from the outside.
"""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest
from lab.heddle.runs import registry
from lab.heddle.runs.bus import Bus
from lab.heddle.runs.commands import Command, publish_command
from lab.heddle.runs.events import EventType
from lab.heddle.runs.store import RunStatus
from lab.heddle.runs.supervisor import QueueFull, RunSupervisor, SpawnError
from lab.heddle.runs.worker import STUB_MODEL, AgentSpec, ListSink

# A no-tool stub spec: a single scripted final message → RunFinished, no gate.
PLAIN = AgentSpec(name="sup-plain", system_prompt="test", tools=(), model_id=STUB_MODEL)
registry.register(PLAIN)


def _mk_bus_factory(client: object):  # type: ignore[no-untyped-def]
    return lambda: Bus(client=client)  # type: ignore[arg-type]


def _mk_store_factory(sinks: list[ListSink]):  # type: ignore[no-untyped-def]
    def factory(_bus: Bus) -> ListSink:
        sink = ListSink()
        sinks.append(sink)
        return sink

    return factory


def _wait_until(pred, timeout: float = 3.0) -> bool:  # type: ignore[no-untyped-def]
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(0.01)
    return False


def _supervisor(
    fake_bus_client: object,
    sinks: list[ListSink],
    *,
    max_concurrent: int = 4,
    max_queue: int = 16,
) -> RunSupervisor:
    return RunSupervisor(
        store_factory=_mk_store_factory(sinks),
        bus_factory=_mk_bus_factory(fake_bus_client),
        max_concurrent=max_concurrent,
        max_queue=max_queue,
    )


# --- (1) spawn a stub run → receipt + full event sequence + active() -------- #


def test_spawn_stub_finishes_and_is_active(fake_bus_client: object) -> None:
    sinks: list[ListSink] = []
    sup = _supervisor(fake_bus_client, sinks)
    try:
        rec = sup.spawn("sup-plain", "go", stub=True)
        assert rec.run_id.startswith("run-")
        assert rec.spec_name == "sup-plain"
        assert rec.version == "1"
        assert rec.model_id == "stub"

        assert sup.wait(rec.run_id, timeout=5)
        types = [e.type for e in sinks[0].events]
        assert EventType.RUN_STARTED in types
        assert EventType.RUN_FINISHED in types
        assert types.index(EventType.RUN_STARTED) < types.index(EventType.RUN_FINISHED)

        active = sup.active()
        assert active[0].run_id == rec.run_id
        assert active[0].spec_name == "sup-plain"
        assert active[0].state == "finished"
        assert active[0].started_at > 0
    finally:
        sup.shutdown(wait=True)


# --- (2) unknown spec → SpawnError, no handle leaked ------------------------ #


def test_unknown_spec_raises_and_leaks_no_handle(fake_bus_client: object) -> None:
    sinks: list[ListSink] = []
    sup = _supervisor(fake_bus_client, sinks)
    try:
        with pytest.raises(SpawnError):
            sup.spawn("does-not-exist", "go", stub=True)
        assert sup.active() == []
        assert sinks == []  # store_factory was never invoked
    finally:
        sup.shutdown(wait=True)


def test_unknown_version_raises(fake_bus_client: object) -> None:
    sinks: list[ListSink] = []
    sup = _supervisor(fake_bus_client, sinks)
    try:
        with pytest.raises(SpawnError):
            sup.spawn("sup-plain", "go", version="99", stub=True)
        assert sup.active() == []
    finally:
        sup.shutdown(wait=True)


# --- (3) QueueFull when the pool + queue are saturated ---------------------- #


def test_queue_full_when_saturated(
    fake_bus_client: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Deterministic: a fake run_worker blocks on a gate, so the single pool slot
    # stays occupied (inflight stays 1) while the second spawn is attempted.
    gate = threading.Event()

    def fake_run_worker(spec, input, store, **kwargs):  # type: ignore[no-untyped-def]
        gate.wait(5)
        return SimpleNamespace(status=RunStatus.FINISHED)

    monkeypatch.setattr("lab.heddle.runs.supervisor.run_worker", fake_run_worker)

    sinks: list[ListSink] = []
    sup = _supervisor(fake_bus_client, sinks, max_concurrent=1, max_queue=0)
    try:
        rec1 = sup.spawn("sup-plain", "go", stub=True)  # occupies the only slot
        assert _wait_until(
            lambda: any(a.run_id == rec1.run_id and a.state == "running" for a in sup.active())
        )
        with pytest.raises(QueueFull):
            sup.spawn("sup-plain", "go", stub=True)
        gate.set()
        assert sup.wait(rec1.run_id, timeout=5)
    finally:
        gate.set()
        sup.shutdown(wait=True)


# --- (4) interrupt reaches a live spawned run ------------------------------- #


def test_interrupt_reaches_live_spawned_run(fake_bus_client: object) -> None:
    sinks: list[ListSink] = []
    sup = _supervisor(fake_bus_client, sinks, max_concurrent=2)
    try:
        # `echo`'s shell_exec is confirmation-gated → the spawned run blocks at
        # its gate (steering is always bound). It does NOT finish on its own.
        rec = sup.spawn("echo", "go", stub=True)
        assert _wait_until(
            lambda: (
                bool(sinks)
                and any(e.type is EventType.CONFIRMATION_REQUESTED for e in sinks[0].events)
            )
        ), "gated run never reached its confirmation gate"
        assert not sup.wait(rec.run_id, timeout=0.2)  # still blocked, not terminal

        # An interrupt published on its channel via the same fakeredis bus drains
        # into the blocked await_confirmation and ends the run.
        publish_command(Bus(client=fake_bus_client), Command.new(rec.run_id, "interrupt"))  # type: ignore[arg-type]

        assert sup.wait(rec.run_id, timeout=5)
        state = {a.run_id: a.state for a in sup.active()}[rec.run_id]
        assert state in {"finished", "errored"}
        # The gated tool never ran (interrupt is the clean terminal stop).
        assert not any(e.type is EventType.TOOL_RESPONDED for e in sinks[0].events)
    finally:
        sup.shutdown(wait=True)


# --- (5) owns() / active() ordering ----------------------------------------- #


def test_owns_and_active_newest_first(fake_bus_client: object) -> None:
    sinks: list[ListSink] = []
    sup = _supervisor(fake_bus_client, sinks, max_concurrent=2)
    try:
        r1 = sup.spawn("sup-plain", "a", stub=True)
        r2 = sup.spawn("sup-plain", "b", stub=True)
        r3 = sup.spawn("sup-plain", "c", stub=True)
        for r in (r1, r2, r3):
            assert sup.wait(r.run_id, timeout=5)

        assert sup.owns(r1.run_id)
        assert sup.owns(r2.run_id)
        assert sup.owns(r3.run_id)
        assert not sup.owns("run-nonexistent")

        order = [a.run_id for a in sup.active()]
        assert order == [r3.run_id, r2.run_id, r1.run_id]  # newest first
    finally:
        sup.shutdown(wait=True)


# --- (6) concurrent spawns don't corrupt the handle map --------------------- #


def test_concurrent_spawns_all_complete(fake_bus_client: object) -> None:
    sinks: list[ListSink] = []
    sup = _supervisor(fake_bus_client, sinks, max_concurrent=2, max_queue=16)
    try:
        recs = [sup.spawn("sup-plain", f"go-{i}", stub=True) for i in range(8)]
        for r in recs:
            assert sup.wait(r.run_id, timeout=10)

        states = {a.run_id: a.state for a in sup.active()}
        assert len(states) == 8  # every handle present, none corrupted/dropped
        assert set(states) == {r.run_id for r in recs}
        assert all(s == "finished" for s in states.values())
    finally:
        sup.shutdown(wait=True)
