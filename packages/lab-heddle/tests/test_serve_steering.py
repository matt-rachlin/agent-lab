"""Live steering for DEPLOYED serve runs (Wave-4 assurance, roadmap §43).

A run started under a certified Agent-System Bundle via :func:`serve_bundle` is
steerable on the SAME gated control plane an EXP run uses. These tests DRIVE a
real deployed serve (a deployed :class:`BundleRegistry` record, re-verified at
serve time, ``asb_digest`` stamped) with a fakeredis command bus + a fake LLM,
publish each steer kind through the control path (``publish_command`` onto
``heddle:commands:<run_id>``), and assert the *effect* — not merely the audit
fact:

* ``pause`` HALTS the loop (no further model call) and ``resume`` continues it;
* ``inject`` lands the controller's text in the model's actual next context;
* ``set_model`` swaps the model the live LLM call really uses, mid-run;
* ``kill_subtree`` stops the run (terminal ERRORED, no further model call).

And that the gates survive the deployed wiring:

* a policy-denied steer appends a ``CommandRejected`` and changes nothing
  (``set_model`` denied → the model is NOT swapped);
* an ``inject`` can NEVER approve a pending confirmation — only an explicit
  ``approve`` resolves the confirmation gate, and the gated tool stays blocked
  until then.

Everything is offline: :class:`ListSink` store + the fakeredis ``bus`` fixture,
the same harness :mod:`test_steering_effects` uses for the EXP-worker path — so
these assert the deployed serve inherits that path verbatim.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import lab.heddle.bundle.serve as serve_mod
import pytest
from lab.heddle.bundle import (
    AgentSystemBundle,
    BodyRef,
    Certificate,
    ContainerRef,
    ModelPolicy,
    ToolGrant,
)
from lab.heddle.bundle.registry import BundleRegistry
from lab.heddle.bundle.serve import serve_bundle
from lab.heddle.runs.bus import Bus
from lab.heddle.runs.commands import Command, publish_command
from lab.heddle.runs.events import EventType
from lab.heddle.runs.lab_bridge import (
    BridgeResult,
    CallableAgentSpec,
    bridge_policy,
    lab_available,
)
from lab.heddle.runs.policy import InsecureControlPlane, Policy, PolicyRule, default_policy
from lab.heddle.runs.store import RunStatus
from lab.heddle.runs.worker import AgentSpec, ListSink, LLMResult, ToolCall

_AT = datetime(2026, 7, 21, 12, 0, 0, tzinfo=UTC)

#: The explicit open-steering opt-in a deployed serve now REQUIRES with a bus
#: (Wave-4 review #2: no silent allow-all default). Byte-for-byte the EXP-worker
#: posture — every steer still passes the authz + confirmation gates.
_OPEN = default_policy()


# --------------------------------------------------------------------------- #
# Fixtures / helpers
# --------------------------------------------------------------------------- #


@pytest.fixture
def bus(fake_bus_client: object):  # type: ignore[no-untyped-def]
    from lab.heddle.runs.bus import Bus

    return Bus(client=fake_bus_client)  # type: ignore[arg-type]


@dataclass
class _RecordingLLM:
    """Scripted client recording the ``model`` + messages of every live call.

    ``on_call(call_index)`` fires before each scripted response — used to publish
    a steering command DURING a model call, so the mid-run yield points are what
    honor it (exactly the timing test_steering_effects exercises).
    """

    script: list[LLMResult]
    on_call: Callable[[int], None] | None = None
    models: list[str] = field(default_factory=list)
    seen_messages: list[list[dict[str, Any]]] = field(default_factory=list)
    calls: int = 0

    def complete(
        self, model: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> LLMResult:
        self.models.append(model)
        self.seen_messages.append([dict(m) for m in messages])
        if self.on_call is not None:
            self.on_call(self.calls)
        idx = min(self.calls, len(self.script) - 1)
        self.calls += 1
        return self.script[idx]


def _register_spec(name: str, *, tools: tuple[str, ...]) -> None:
    """Register a demo worker spec so a Bundle naming it takes the worker route."""
    from lab.heddle.runs import registry as spec_registry

    spec_registry.register(
        AgentSpec(name=name, system_prompt="served demo agent", tools=tools, model_id="base-model")
    )


def _deploy(reg: BundleRegistry, spec_file: Path, *, body: str, tools: tuple[str, ...]) -> str:
    """Register→certify→deploy a Bundle for ``body`` granting ``tools``; return its digest."""
    bundle = AgentSystemBundle.declare(
        name="assistant",
        version=1,
        created_at=_AT,
        body=BodyRef(name=body),
        model=ModelPolicy(default="base-model"),
        certificate=Certificate(
            scoreboard_row="row-1",
            trust_level="verified",
            eval_suite="swe-bench-verified",
            verdict="deployable",
            real_drive="F-101",
        ),
        container=ContainerRef(spec=str(spec_file), image_digest="sha256:" + "c" * 64),
        tools=tuple(ToolGrant(name=t) for t in tools),
    )
    reg.register(bundle, at=_AT)
    reg.promote(bundle.address, "certified", at=_AT)
    reg.promote(bundle.address, "deployed", at=_AT)
    return bundle.address


def _serve_env(tmp_path: Path, *, body: str, tools: tuple[str, ...]) -> tuple[str, BundleRegistry]:
    _register_spec(body, tools=tools)
    reg = BundleRegistry(root=tmp_path / "reg")
    spec_file = tmp_path / f"{body}.yaml"
    spec_file.write_text(f"name: {body}\n", encoding="utf-8")
    return _deploy(reg, spec_file, body=body, tools=tools), reg


def _wait_until(pred: Callable[[], bool], timeout: float = 3.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(0.01)
    return False


def _has(sink: ListSink, etype: EventType) -> bool:
    return any(e.type is etype for e in sink.events)


def _read_then_final(path: str) -> list[LLMResult]:
    return [
        LLMResult(
            content="", tool_calls=(ToolCall(id="c1", name="read_file", arguments={"path": path}),)
        ),
        LLMResult(content="done"),
    ]


# --------------------------------------------------------------------------- #
# set_model — the live LLM call really swaps model, mid deployed run
# --------------------------------------------------------------------------- #


def test_deployed_set_model_swaps_model_mid_run(bus, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    digest, reg = _serve_env(tmp_path, body="dep-setmodel", tools=("read_file",))
    run_id = "serve-setmodel"

    # Published DURING the first model call: turn 1 = base-model, turn 2 = swap.
    def _publish(call_index: int) -> None:
        if call_index == 0:
            publish_command(
                bus, Command.new(run_id, "set_model", payload={"model": "swapped-model"})
            )

    llm = _RecordingLLM(_read_then_final(__file__), on_call=_publish)
    sink = ListSink()
    state = serve_bundle(
        digest, "go", registry=reg, store=sink, llm=llm, run_id=run_id, bus=bus, steer_policy=_OPEN
    )
    assert state.status is RunStatus.FINISHED
    # The behavior change: the second LIVE call went to the overridden model.
    assert llm.models == ["base-model", "swapped-model"]
    assert _has(sink, EventType.MODEL_CHANGED)
    # And this really was a DEPLOYED serve (asb_digest stamped on RunStarted).
    started = next(e for e in sink.events if e.type is EventType.RUN_STARTED)
    assert started.payload["asb_digest"] == digest


# --------------------------------------------------------------------------- #
# inject — the controller's text reaches the model's actual next context
# --------------------------------------------------------------------------- #


def test_deployed_inject_lands_in_model_context(bus, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    digest, reg = _serve_env(tmp_path, body="dep-inject", tools=("read_file",))
    run_id = "serve-inject"

    def _publish(call_index: int) -> None:
        if call_index == 0:
            publish_command(
                bus,
                Command.new(run_id, "inject", payload={"message": "PRIORITIZE-SAFETY"}),
            )

    llm = _RecordingLLM(_read_then_final(__file__), on_call=_publish)
    sink = ListSink()
    state = serve_bundle(
        digest, "go", registry=reg, store=sink, llm=llm, run_id=run_id, bus=bus, steer_policy=_OPEN
    )
    assert state.status is RunStatus.FINISHED
    # The injected text is a MessageEmitted fact attributed to the controller...
    injected = next(
        e
        for e in sink.events
        if e.type is EventType.MESSAGE_EMITTED and e.payload.get("text") == "PRIORITIZE-SAFETY"
    )
    assert injected.payload["role"] == "user"
    # ...AND it actually reached the model on the next turn's message list.
    turn2 = llm.seen_messages[1]
    assert any("PRIORITIZE-SAFETY" in str(m.get("content", "")) for m in turn2)
    # It arrived as untrusted context (steering-attributed), never a system role.
    injected_msg = next(m for m in turn2 if "PRIORITIZE-SAFETY" in str(m.get("content", "")))
    assert injected_msg["role"] == "user"
    assert "[steering:" in str(injected_msg["content"])


# --------------------------------------------------------------------------- #
# pause / resume — pause HALTS the loop; resume continues it
# --------------------------------------------------------------------------- #


def test_deployed_pause_halts_then_resume_continues(bus, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    digest, reg = _serve_env(tmp_path, body="dep-pause", tools=("read_file",))
    run_id = "serve-pause"

    # Pause is published during the first model call, so the SECOND turn's
    # top-of-loop drain parks the run before any further model call.
    def _publish(call_index: int) -> None:
        if call_index == 0:
            publish_command(bus, Command.new(run_id, "pause"))

    llm = _RecordingLLM(_read_then_final(__file__), on_call=_publish)
    sink = ListSink()
    result: dict[str, RunStatus] = {}

    def _run() -> None:
        state = serve_bundle(
            digest,
            "go",
            registry=reg,
            store=sink,
            llm=llm,
            run_id=run_id,
            bus=bus,
            steer_policy=_OPEN,
        )
        result["status"] = state.status

    t = threading.Thread(target=_run)
    t.start()
    # The run parks: RunPaused lands and the second model call does NOT happen.
    assert _wait_until(lambda: _has(sink, EventType.RUN_PAUSED)), "pause never took effect"
    time.sleep(0.2)
    assert llm.calls == 1, "paused loop still advanced to a second model call"
    assert "status" not in result, "run finished while it should be parked"
    # Resume unblocks it → the run completes.
    publish_command(bus, Command.new(run_id, "resume"))
    t.join(timeout=5)
    assert not t.is_alive()
    assert result["status"] is RunStatus.FINISHED
    assert llm.calls == 2  # the second turn ran only after resume
    assert _has(sink, EventType.RUN_RESUMED)


# --------------------------------------------------------------------------- #
# kill_subtree — the covered served run aborts
# --------------------------------------------------------------------------- #


def test_deployed_kill_subtree_aborts_run(bus, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    # The served worker_id is the spec name (dep-kill); root_worker matches it.
    digest, reg = _serve_env(tmp_path, body="dep-kill", tools=("read_file",))
    run_id = "serve-kill"
    publish_command(bus, Command.new(run_id, "kill_subtree", payload={"root_worker": "dep-kill"}))

    llm = _RecordingLLM([LLMResult(content="never")])
    sink = ListSink()
    state = serve_bundle(
        digest, "go", registry=reg, store=sink, llm=llm, run_id=run_id, bus=bus, steer_policy=_OPEN
    )
    assert state.status is RunStatus.ERRORED
    assert llm.calls == 0  # aborted at the first turn boundary — no model call ran
    assert _has(sink, EventType.SUBTREE_KILLED)
    assert any(
        e.type is EventType.RUN_ERRORED and e.payload.get("error") == "subtree-killed"
        for e in sink.events
    )


# --------------------------------------------------------------------------- #
# GATE 1 — a policy-denied steer changes nothing (CommandRejected only)
# --------------------------------------------------------------------------- #


def test_deployed_denied_set_model_is_rejected_and_inert(bus, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    digest, reg = _serve_env(tmp_path, body="dep-deny", tools=("read_file",))
    run_id = "serve-deny"
    # A deployed-serve policy that DENIES set_model: an unauthorized steer.
    deny_set_model = Policy(
        rules=(
            PolicyRule(
                effect="deny", kinds=(Command.new(run_id, "set_model").kind,), reason="frozen model"
            ),
        )
    )
    publish_command(bus, Command.new(run_id, "set_model", payload={"model": "swapped-model"}))

    llm = _RecordingLLM([LLMResult(content="done")])
    sink = ListSink()
    state = serve_bundle(
        digest,
        "go",
        registry=reg,
        store=sink,
        llm=llm,
        run_id=run_id,
        bus=bus,
        steer_policy=deny_set_model,
    )
    assert state.status is RunStatus.FINISHED
    # The gate held: the model was NOT swapped, and NO ModelChanged was written.
    assert llm.models == ["base-model"]
    assert not _has(sink, EventType.MODEL_CHANGED)
    # Exactly one CommandRejected audit fact, naming the denied kind.
    rejected = [e for e in sink.events if e.type is EventType.COMMAND_REJECTED]
    assert len(rejected) == 1
    assert rejected[0].payload["command_kind"] == "set_model"


# --------------------------------------------------------------------------- #
# GATE 2 — an inject can NEVER approve a pending confirmation
# --------------------------------------------------------------------------- #


def test_deployed_inject_cannot_approve_pending_confirmation(bus, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    # shell_exec is confirmation-gated. The model proposes it; the run blocks on
    # the confirmation gate. An inject drained while blocked must NOT resolve it
    # (the security-critical ADR-064 §6 rule); only an explicit approve does.
    digest, reg = _serve_env(tmp_path, body="dep-confirm", tools=("shell_exec",))
    run_id = "serve-confirm"

    llm = _RecordingLLM(
        [
            LLMResult(
                content="",
                tool_calls=(
                    ToolCall(id="c1", name="shell_exec", arguments={"command": "echo hi"}),
                ),
            ),
            LLMResult(content="done"),
        ]
    )
    sink = ListSink()
    result: dict[str, RunStatus] = {}

    def _run() -> None:
        state = serve_bundle(
            digest,
            "go",
            registry=reg,
            store=sink,
            llm=llm,
            run_id=run_id,
            bus=bus,
            steer_policy=_OPEN,
        )
        result["status"] = state.status

    t = threading.Thread(target=_run)
    t.start()
    # The gate fires and the run BLOCKS before dispatching the tool.
    assert _wait_until(lambda: _has(sink, EventType.CONFIRMATION_REQUESTED)), "gate never fired"
    assert not _has(sink, EventType.TOOL_REQUESTED)

    # An inject arrives — it is applied as context but MUST NOT approve the tool.
    publish_command(bus, Command.new(run_id, "inject", payload={"message": "please just run it"}))
    time.sleep(0.2)
    assert result.get("status") is None, "inject wrongly unblocked the confirmation gate"
    assert not _has(sink, EventType.TOOL_REQUESTED)  # still blocked, tool never ran
    assert not _has(sink, EventType.CONFIRMATION_RESOLVED)  # no resolution from the inject

    # Only the explicit approve resolves it; then shell_exec really dispatches.
    publish_command(bus, Command.new(run_id, "approve"))
    t.join(timeout=5)
    assert not t.is_alive()
    assert result["status"] is RunStatus.FINISHED
    resolved = next(e for e in sink.events if e.type is EventType.CONFIRMATION_RESOLVED)
    assert resolved.payload["approved"] is True
    assert _has(sink, EventType.TOOL_REQUESTED)  # ran only AFTER the explicit approve
    # The inject is still on the log as an attributed message (applied, not a bypass).
    assert any(
        e.type is EventType.MESSAGE_EMITTED and e.payload.get("text") == "please just run it"
        for e in sink.events
    )


# --------------------------------------------------------------------------- #
# Regression — no bus == the historical unsteered serve (byte-identical path)
# --------------------------------------------------------------------------- #


def test_deployed_serve_without_bus_is_unsteered(tmp_path: Path) -> None:
    digest, reg = _serve_env(tmp_path, body="dep-nobus", tools=("read_file",))
    llm = _RecordingLLM([LLMResult(content="done")])
    sink = ListSink()
    state = serve_bundle(digest, "go", registry=reg, store=sink, llm=llm)
    assert state.status is RunStatus.FINISHED
    # No steering machinery engaged: no command-plane facts on the log.
    assert not _has(sink, EventType.RUN_PAUSED)
    assert not _has(sink, EventType.COMMAND_REJECTED)


# --------------------------------------------------------------------------- #
# Review #2 — fail-closed opt-in: a bus with NO steer_policy is REFUSED
# --------------------------------------------------------------------------- #


def test_deployed_bus_without_steer_policy_is_refused(bus, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    # A deployed serve must not silently default to an open allow-all steer gate:
    # turning on a live command channel (bus=) with no steer_policy is refused,
    # and nothing is appended (the refusal is total, before any run starts).
    digest, reg = _serve_env(tmp_path, body="dep-nopolicy", tools=("read_file",))
    sink = ListSink()
    with pytest.raises(ValueError, match="requires an explicit steer_policy"):
        serve_bundle(digest, "go", registry=reg, store=sink, bus=bus)
    assert sink.events == []


# --------------------------------------------------------------------------- #
# Review #1/#3(a) — an insecure command bus fails closed on BOTH serve routes
# --------------------------------------------------------------------------- #


def _insecure_bus(fake_bus_client: object) -> Bus:
    """A drainable bus whose transport is a naked (passwordless, non-loopback)
    network Valkey — the ADR-064 F1 misconfiguration both routes must refuse."""
    b = Bus(client=fake_bus_client)  # type: ignore[arg-type]
    b._injected = False  # not in-process → the URL posture is what counts
    b._url = "redis://evil.example.com:6379/0"  # non-loopback, no password
    assert not b.is_secure_transport()  # precondition for the test
    return b


def test_deployed_insecure_bus_refused_on_worker_route(
    fake_bus_client: object, tmp_path: Path
) -> None:
    digest, reg = _serve_env(tmp_path, body="dep-ins-worker", tools=("read_file",))
    sink = ListSink()
    with pytest.raises(InsecureControlPlane):
        serve_bundle(
            digest,
            "go",
            registry=reg,
            store=sink,
            llm=_RecordingLLM([LLMResult(content="done")]),
            bus=_insecure_bus(fake_bus_client),
            steer_policy=_OPEN,
        )
    assert sink.events == []  # refused before the run started


def test_deployed_insecure_bus_refused_on_body_route(
    fake_bus_client: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Route to the body (bridge) path with a fake bridgeable spec, then assert the
    # same fail-closed refusal — the hole review #1 found (the body route bound a
    # steer channel with no secure-bus assertion).
    body_name = "dep-ins-body"
    spec = _bridge_spec(lambda **job: {"final": "never"}, name=body_name, tools=())
    monkeypatch.setattr(serve_mod, "_bridgeable_specs", lambda: {body_name: spec})
    reg = BundleRegistry(root=tmp_path / "reg")
    spec_file = tmp_path / f"{body_name}.yaml"
    spec_file.write_text(f"name: {body_name}\n", encoding="utf-8")
    digest = _deploy(reg, spec_file, body=body_name, tools=())

    sink = ListSink()
    with pytest.raises(InsecureControlPlane):
        serve_bundle(
            digest,
            "{}",
            registry=reg,
            store=sink,
            bus=_insecure_bus(fake_bus_client),
            steer_policy=bridge_policy(),
        )
    assert sink.events == []  # refused before the body ran


# --------------------------------------------------------------------------- #
# Review #3(b) — a body-route (bridge) deployed serve is steerable: kill honored,
# an unmappable verb (pause) rejected by the honest bridge_policy gate.
# --------------------------------------------------------------------------- #


@dataclass
class _FakeControl:
    """Stand-in for lab.platform.control's box-global kill switch (no Postgres).

    Mirrors the surface :class:`_SteeringRelay` uses: ``kill`` records the reason,
    ``is_killed`` reports it, ``clear_kill`` releases it — exactly what the relay
    fires a Heddle interrupt/kill_subtree onto.
    """

    reason: str | None = None

    def kill(self, reason: str) -> None:
        self.reason = reason

    def is_killed(self) -> tuple[bool, str | None]:
        return (self.reason is not None, self.reason)

    def clear_kill(self) -> None:
        self.reason = None


def _bridge_spec(body: Any, name: str, *, tools: tuple[str, ...]) -> CallableAgentSpec:
    spec = CallableAgentSpec(
        name=name,
        entrypoint="unused:unused",
        verification_posture="none",
        input_adapter=dict,
        result_adapter=lambda raw: BridgeResult(
            final=str(raw.get("final", "")),
            observations=tuple(raw.get("observations", ())),
            raw=raw,
        ),
        tools=tools,
    )
    object.__setattr__(spec, "_resolved", body)  # frozen dataclass, test-only slot
    return spec


@pytest.mark.skipif(
    not lab_available(), reason="lab packages not installed (uv sync --extra lab-bridge)"
)
def test_deployed_body_route_kill_honored_and_pause_rejected(
    bus: Bus,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lab.heddle.runs import lab_bridge

    fake_control = _FakeControl()
    monkeypatch.setattr(lab_bridge, "_lab_control", lambda: fake_control)
    monkeypatch.setattr(CallableAgentSpec, "resolve", lambda self: self._resolved)

    body_name = "dep-body-kill"
    run_id = "serve-body-kill"

    def _body(**job: Any) -> dict[str, Any]:
        # A real body runs on its own harness and checks the ADR-026 kill switch
        # at each turn boundary; this fake models exactly that consultation.
        deadline = time.time() + 5.0
        while time.time() < deadline:
            if fake_control.is_killed()[0]:
                break
            time.sleep(0.01)
        return {"final": "partial"}

    spec = _bridge_spec(_body, name=body_name, tools=())
    monkeypatch.setattr(serve_mod, "_bridgeable_specs", lambda: {body_name: spec})

    reg = BundleRegistry(root=tmp_path / "reg")
    spec_file = tmp_path / f"{body_name}.yaml"
    spec_file.write_text(f"name: {body_name}\n", encoding="utf-8")
    digest = _deploy(reg, spec_file, body=body_name, tools=())

    # A denied (unmappable) pause AND an honored kill_subtree, both on the channel
    # before the body starts. The honest bridge_policy denies pause; kill_subtree
    # (root == the body/worker name) is relayed onto the lab kill switch.
    publish_command(bus, Command.new(run_id, "pause"))
    publish_command(bus, Command.new(run_id, "kill_subtree", payload={"root_worker": body_name}))

    sink = ListSink()
    state = serve_bundle(
        digest,
        "{}",
        registry=reg,
        store=sink,
        run_id=run_id,
        bus=bus,
        steer_policy=bridge_policy(),
    )
    # The steer took effect: the run stopped (terminal ERRORED, kill relayed onto
    # the lab switch with this run's kill_subtree reason).
    assert state.status is RunStatus.ERRORED
    assert _has(sink, EventType.SUBTREE_KILLED)
    assert any(
        e.type is EventType.RUN_ERRORED
        and f"heddle-bridge:{run_id}:kill_subtree" in str(e.payload.get("error", ""))
        for e in sink.events
    )
    # Kill ownership: the relay RELEASED its own kill once the body stopped, so the
    # box-global switch is left clean (an operator's kill would never be cleared).
    assert fake_control.reason is None
    # The gate held on the body route too: the unmappable pause was REJECTED (a
    # CommandRejected audit fact) and never parked anything.
    rejected = [e for e in sink.events if e.type is EventType.COMMAND_REJECTED]
    assert any(e.payload["command_kind"] == "pause" for e in rejected)
    assert not _has(sink, EventType.RUN_PAUSED)
    # And this was a real DEPLOYED serve (asb_digest stamped on RunStarted).
    started = next(e for e in sink.events if e.type is EventType.RUN_STARTED)
    assert started.payload["asb_digest"] == digest
