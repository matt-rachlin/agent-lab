"""HeddleControlPort — Heddle steering translated onto the platform ControlPort.

HEDDLE-06: proves the bridge's half of full steering parity. The port drains the
real ``heddle:commands:<run_id>`` channel through the policy-gated Steering and
emits the platform's own YieldResult/ControlCommand protocol. Two layers:

* translation — ``yield_control`` returns the right ControlCommands for each
  Heddle verb (inject / edit / set_model / interrupt / kill_subtree / query),
  and realizes pause/resume by BLOCKING;
* cross-boundary — the platform's REAL ``_yield_to_control`` accepts and folds
  the port's output, and the interrupt/kill it applies is RUN-LOCAL (the
  box-global ADR-026 kill switch is never touched).

Offline: fakeredis Bus + ListSink; skips when the lab packages are absent.
"""

from __future__ import annotations

import threading
import time

import pytest
from lab.heddle.runs.bus import Bus
from lab.heddle.runs.commands import Command, Steering, publish_command
from lab.heddle.runs.lab_bridge import HeddleControlPort, lab_available
from lab.heddle.runs.worker import ListSink

try:
    import fakeredis as _fakeredis
except ImportError:
    _fakeredis = None  # type: ignore[assignment]

pytestmark = [
    pytest.mark.skipif(
        not lab_available(), reason="lab packages not installed (uv sync --extra lab-bridge)"
    ),
    pytest.mark.skipif(_fakeredis is None, reason="fakeredis not installed"),
]


def _bus() -> Bus:
    return Bus(client=_fakeredis.FakeStrictRedis(decode_responses=True))  # pyright: ignore[reportOptionalMemberAccess]


def _port(bus: Bus, run_id: str, worker_id: str = "critic") -> HeddleControlPort:
    steering = Steering.for_run(bus, ListSink(), run_id, poll_interval=0.01)
    return HeddleControlPort(steering=steering, worker_id=worker_id)


def _model_request(run_id: str):  # type: ignore[no-untyped-def]
    from lab.platform.agent_control import YieldPoint, YieldRequest

    return YieldRequest(
        run_id=run_id,
        point=YieldPoint.MODEL_REQUEST,
        actor="critic",
        model="qwen3-4b",
        messages=(),
    )


def _tool_dispatch(run_id: str, call_id: str = "c1"):  # type: ignore[no-untyped-def]
    from lab.platform.agent_control import PendingAction, YieldPoint, YieldRequest

    return YieldRequest(
        run_id=run_id,
        point=YieldPoint.TOOL_DISPATCH,
        actor="critic",
        model="qwen3-4b",
        messages=(),
        pending_action=PendingAction(call_id=call_id, tool_name="fs_read", arguments='{"p":"/a"}'),
    )


# --- translation ------------------------------------------------------------ #


def test_inject_translates_to_attributed_message() -> None:
    from lab.platform.agent_control import ControlCommandKind

    bus, rid = _bus(), f"test-{time.time_ns()}"
    port = _port(bus, rid)
    publish_command(bus, Command.new(rid, "inject", source="human", payload={"text": "focus on X"}))
    result = port.yield_control(_model_request(rid))
    kinds = [c.kind for c in result.commands]
    assert ControlCommandKind.INJECT_MESSAGE in kinds
    msg = next(c.message for c in result.commands if c.kind is ControlCommandKind.INJECT_MESSAGE)
    assert msg is not None
    assert msg.content == "focus on X"
    assert msg.attributed_to == "human"


def test_set_model_translates_once_per_change() -> None:
    from lab.platform.agent_control import ControlCommandKind

    bus, rid = _bus(), f"test-{time.time_ns()}"
    port = _port(bus, rid)
    publish_command(bus, Command.new(rid, "set_model", payload={"model": "gpt-oss-120b"}))
    first = port.yield_control(_model_request(rid))
    assert any(c.kind is ControlCommandKind.SET_MODEL for c in first.commands)
    # A second yield with no new change does NOT re-emit (idempotent, no audit spam).
    second = port.yield_control(_model_request(rid))
    assert not any(c.kind is ControlCommandKind.SET_MODEL for c in second.commands)


def test_edit_translates_only_at_tool_boundary() -> None:
    from lab.platform.agent_control import ControlCommandKind

    bus, rid = _bus(), f"test-{time.time_ns()}"
    port = _port(bus, rid)
    publish_command(
        bus, Command.new(rid, "edit", payload={"name": "fs_grep", "args": {"pattern": "TODO"}})
    )
    # At a model boundary an edit is not applicable → not emitted.
    at_model = port.yield_control(_model_request(rid))
    assert not any(c.kind is ControlCommandKind.EDIT_ACTION for c in at_model.commands)
    # Re-publish (the first drain already consumed it) and yield at a tool boundary.
    publish_command(
        bus, Command.new(rid, "edit", payload={"name": "fs_grep", "args": {"pattern": "TODO"}})
    )
    at_tool = port.yield_control(_tool_dispatch(rid))
    edit = next(c for c in at_tool.commands if c.kind is ControlCommandKind.EDIT_ACTION)
    assert edit.action is not None
    assert edit.action.tool_name == "fs_grep"
    assert edit.action.call_id == "c1"  # bound to the pending call, not a new authority


def test_interrupt_and_kill_are_terminal_and_stand_alone() -> None:
    from lab.platform.agent_control import ControlCommandKind

    bus, rid = _bus(), f"test-{time.time_ns()}"
    port = _port(bus, rid, worker_id="critic")
    publish_command(bus, Command.new(rid, "interrupt"))
    result = port.yield_control(_model_request(rid))
    assert [c.kind for c in result.commands] == [ControlCommandKind.INTERRUPT]

    bus2, rid2 = _bus(), f"test-{time.time_ns()}b"
    port2 = _port(bus2, rid2, worker_id="critic")
    publish_command(bus2, Command.new(rid2, "kill_subtree", payload={"root_worker": "critic"}))
    result2 = port2.yield_control(_model_request(rid2))
    assert [c.kind for c in result2.commands] == [ControlCommandKind.KILL]


def test_pause_blocks_until_resume() -> None:
    bus, rid = _bus(), f"test-{time.time_ns()}"
    port = _port(bus, rid)
    publish_command(bus, Command.new(rid, "pause"))

    done = threading.Event()

    def _yield() -> None:
        port.yield_control(_model_request(rid))
        done.set()

    t = threading.Thread(target=_yield)
    t.start()
    # The yield must be parked (pause realized by blocking) — no spend possible.
    assert not done.wait(0.2)
    publish_command(bus, Command.new(rid, "resume"))
    assert done.wait(2.0)
    t.join(timeout=2)
    assert not t.is_alive()


# --- cross-boundary: the platform's real yield handler accepts + folds it ---- #


def test_platform_folds_inject_and_edit_through_the_port(monkeypatch: pytest.MonkeyPatch) -> None:
    import lab.platform.agent_runtime as ar

    monkeypatch.setattr(ar, "record_action", lambda **_kw: "hash", raising=True)

    bus, rid = _bus(), f"test-{time.time_ns()}"
    port = _port(bus, rid)
    publish_command(
        bus, Command.new(rid, "inject", source="controller", payload={"text": "redirect"})
    )
    publish_command(
        bus, Command.new(rid, "edit", payload={"name": "fs_grep", "args": {"pattern": "X"}})
    )
    effects = ar._yield_to_control(port=port, request=_tool_dispatch(rid), authorizer=None)
    # The platform folded the injection as attributed context.
    assert any(m.content == "redirect" for m in effects.injections)
    # The edited action replaced the pending one and re-enters _execute_tool.
    assert effects.action is not None
    assert effects.action.tool_name == "fs_grep"
    assert effects.stop_reason is None


def test_platform_kill_via_port_is_run_local(monkeypatch: pytest.MonkeyPatch) -> None:
    # The load-bearing HEDDLE-06 property: a bridged interrupt stops THIS run
    # through the platform's per-run stop_reason and NEVER trips the box-global
    # ADR-026 kill switch.
    import lab.platform.agent_runtime as ar
    from lab.platform import control

    monkeypatch.setattr(ar, "record_action", lambda **_kw: "hash", raising=True)

    bus, rid = _bus(), f"test-{time.time_ns()}"
    port = _port(bus, rid)
    publish_command(bus, Command.new(rid, "interrupt"))
    effects = ar._yield_to_control(port=port, request=_model_request(rid), authorizer=None)
    assert effects.stop_reason == "interrupted"
    # Run-local: the global kill switch was not touched by the port path.
    killed, _reason = control.is_killed()
    assert killed is False
