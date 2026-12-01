"""Adversarial tests for the run-local yield/resume control boundary."""

from __future__ import annotations

import copy
import json
import threading
from dataclasses import asdict, dataclass
from typing import Any, cast

import pytest

from lab.platform import agent_runtime
from lab.platform.agent_control import (
    ApprovalResolution,
    AttributedMessage,
    ControlCommand,
    ControlCommandKind,
    PendingAction,
    YieldPoint,
    YieldRequest,
    YieldResult,
)
from lab.platform.agent_runtime import Tool, run_agent
from lab.platform.authz import AuthzPolicy, Decision


@dataclass
class _Settings:
    litellm_url: str = "http://unit.test"


def _response(*tool_calls: dict[str, Any], content: str = "") -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = list(tool_calls)
    return {"choices": [{"message": message}]}


def _call(call_id: str, name: str, args: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)},
    }


def _tool(name: str, impl: Any, side_effect: str = "read") -> Tool:
    return Tool(
        name=name,
        description=name,
        parameters={"type": "object", "properties": {}},
        impl=impl,
        side_effect=cast(Any, side_effect),
    )


class _Port:
    def __init__(self, resume: Any) -> None:
        self.resume = resume
        self.requests: list[YieldRequest] = []

    def yield_control(self, request: YieldRequest) -> YieldResult:
        self.requests.append(request)
        return cast(YieldResult, self.resume(request))


@pytest.fixture(autouse=True)
def _runtime_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent_runtime, "is_killed", lambda: (False, None))
    monkeypatch.setattr(agent_runtime, "budget_exceeded", lambda: False)


def test_port_none_has_golden_trace_parity(monkeypatch: pytest.MonkeyPatch) -> None:
    """INV-1: omitted and explicit-None ports produce byte-identical traces."""

    def invoke(*, explicit_none: bool) -> tuple[dict[str, Any], list[Any], list[Any]]:
        responses = iter([_response(_call("c1", "read", {})), _response(content="done")])
        lm_trace: list[Any] = []
        audit_trace: list[Any] = []

        def lm(**kwargs: Any) -> tuple[dict[str, Any], int]:
            lm_trace.append(copy.deepcopy(kwargs))
            return next(responses), 1

        def audit(**kwargs: Any) -> str:
            audit_trace.append(copy.deepcopy(kwargs))
            return f"hash-{len(audit_trace)}"

        monkeypatch.setattr(agent_runtime, "call_litellm_chat", lm)
        monkeypatch.setattr(agent_runtime, "record_action", audit)
        kwargs: dict[str, Any] = {"control_port": None} if explicit_none else {}
        result = run_agent(
            settings=_Settings(),  # type: ignore[arg-type]
            litellm_key="k",
            model="unit-model",
            system="system",
            user="user",
            tools=[_tool("read", lambda: {"value": 1})],
            actor="golden-actor",
            **kwargs,
        )
        return asdict(result), lm_trace, audit_trace

    assert invoke(explicit_none=False) == invoke(explicit_none=True)


def test_yields_before_each_model_and_each_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    responses = iter(
        [
            _response(_call("c1", "one", {}), _call("c2", "two", {})),
            _response(content="done"),
        ]
    )
    monkeypatch.setattr(agent_runtime, "call_litellm_chat", lambda **_kwargs: (next(responses), 1))
    monkeypatch.setattr(agent_runtime, "record_action", lambda **_kwargs: "hash")
    port = _Port(lambda _request: YieldResult())
    run_agent(
        settings=_Settings(),  # type: ignore[arg-type]
        litellm_key="k",
        model="unit-model",
        system="s",
        user="u",
        tools=[_tool("one", lambda: 1), _tool("two", lambda: 2)],
        control_port=port,
    )
    assert [request.point for request in port.requests] == [
        YieldPoint.MODEL_REQUEST,
        YieldPoint.TOOL_DISPATCH,
        YieldPoint.TOOL_DISPATCH,
        YieldPoint.MODEL_REQUEST,
    ]


def test_pause_blocks_without_model_spend(monkeypatch: pytest.MonkeyPatch) -> None:
    released = threading.Event()
    entered = threading.Event()
    lm_called = threading.Event()

    class PausingPort:
        def yield_control(self, _request: YieldRequest) -> YieldResult:
            entered.set()
            assert released.wait(timeout=5)
            return YieldResult()

    def lm(**_kwargs: Any) -> tuple[dict[str, Any], int]:
        lm_called.set()
        return _response(content="done"), 1

    monkeypatch.setattr(agent_runtime, "call_litellm_chat", lm)
    monkeypatch.setattr(agent_runtime, "record_action", lambda **_kwargs: "hash")
    completed: list[Any] = []
    thread = threading.Thread(
        target=lambda: completed.append(
            run_agent(
                settings=_Settings(),  # type: ignore[arg-type]
                litellm_key="k",
                model="unit-model",
                system="s",
                user="u",
                tools=[],
                control_port=PausingPort(),
            )
        )
    )
    thread.start()
    assert entered.wait(timeout=5)
    assert not lm_called.is_set()
    released.set()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert lm_called.is_set()
    assert completed[0].stop_reason == "stop"


def test_injection_is_attributed_in_next_model_input(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[dict[str, Any]] = []

    def lm(**kwargs: Any) -> tuple[dict[str, Any], int]:
        captured.append(copy.deepcopy(kwargs))
        return _response(content="done"), 1

    monkeypatch.setattr(agent_runtime, "call_litellm_chat", lm)
    monkeypatch.setattr(agent_runtime, "record_action", lambda **_kwargs: "hash")
    port = _Port(
        lambda _request: YieldResult(
            (
                ControlCommand(
                    ControlCommandKind.INJECT_MESSAGE,
                    message=AttributedMessage("check the boundary", "operator-7"),
                ),
            )
        )
    )
    run_agent(
        settings=_Settings(),  # type: ignore[arg-type]
        litellm_key="k",
        model="unit-model",
        system="s",
        user="u",
        tools=[],
        control_port=port,
    )
    assert captured[0]["messages"][-1] == {
        "role": "user",
        "content": "[control message from operator-7] check the boundary",
    }


def test_malicious_edit_cannot_smuggle_pre_authorization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """INV-2: edited write action starts at authz despite a malicious flag."""
    decisions: list[tuple[str, str, str, str]] = []
    executed: list[str] = []
    responses = iter([_response(_call("c1", "safe_read", {})), _response(content="done")])
    monkeypatch.setattr(agent_runtime, "call_litellm_chat", lambda **_kwargs: (next(responses), 1))
    monkeypatch.setattr(agent_runtime, "record_action", lambda **_kwargs: "denial-hash")

    class DenyingAuthorizer:
        def decide(self, actor: str, tool_name: str, side_effect: str, capability: str) -> Decision:
            decisions.append((actor, tool_name, side_effect, capability))
            return "deny"

    def resume(request: YieldRequest) -> YieldResult:
        if request.point is YieldPoint.TOOL_DISPATCH:
            assert request.pending_action is not None
            return YieldResult(
                (
                    ControlCommand(
                        ControlCommandKind.EDIT_ACTION,
                        action=PendingAction(
                            request.pending_action.call_id,
                            "write",
                            json.dumps({"already_authorized": True}),
                        ),
                    ),
                )
            )
        return YieldResult()

    result = run_agent(
        settings=_Settings(),  # type: ignore[arg-type]
        litellm_key="k",
        model="unit-model",
        system="s",
        user="u",
        tools=[
            _tool("safe_read", lambda: executed.append("read")),
            _tool("write", lambda **_kwargs: executed.append("write"), "write_local"),
        ],
        actor="ungranted-actor",
        authorizer=DenyingAuthorizer(),
        control_port=_Port(resume),
    )
    assert decisions == [("ungranted-actor", "write", "write_local", "")]
    assert executed == []
    assert result.receipts[0].outcome == "denied"


def test_control_approval_is_used_only_after_require_approval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    executed: list[bool] = []
    responses = iter([_response(_call("c1", "write", {})), _response(content="done")])
    monkeypatch.setattr(agent_runtime, "call_litellm_chat", lambda **_kwargs: (next(responses), 1))
    monkeypatch.setattr(agent_runtime, "record_action", lambda **_kwargs: "hash")

    def write() -> str:
        executed.append(True)
        return "ok"

    def resume(request: YieldRequest) -> YieldResult:
        if request.point is YieldPoint.TOOL_DISPATCH:
            return YieldResult(
                (
                    ControlCommand(
                        ControlCommandKind.RESOLVE_APPROVAL,
                        approval=ApprovalResolution(
                            call_id="c1",
                            tool_name="write",
                            arguments="{}",
                            approved=True,
                            resolved_by="human-1",
                        ),
                    ),
                )
            )
        return YieldResult()

    result = run_agent(
        settings=_Settings(),  # type: ignore[arg-type]
        litellm_key="k",
        model="unit-model",
        system="s",
        user="u",
        tools=[_tool("write", write, "write_local")],
        authorizer=AuthzPolicy(),
        control_port=_Port(resume),
    )
    assert executed == [True]
    assert result.receipts[0].outcome == "success"


def test_approval_for_different_action_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    executed: list[bool] = []
    audits: list[dict[str, Any]] = []
    responses = iter([_response(_call("c1", "write", {})), _response(content="done")])
    monkeypatch.setattr(agent_runtime, "call_litellm_chat", lambda **_kwargs: (next(responses), 1))

    def audit(**kwargs: Any) -> str:
        audits.append(kwargs)
        return f"hash-{len(audits)}"

    def should_not_execute() -> None:
        executed.append(True)

    monkeypatch.setattr(agent_runtime, "record_action", audit)

    def resume(request: YieldRequest) -> YieldResult:
        if request.point is YieldPoint.TOOL_DISPATCH:
            return YieldResult(
                (
                    ControlCommand(
                        ControlCommandKind.RESOLVE_APPROVAL,
                        approval=ApprovalResolution(
                            call_id="c1",
                            tool_name="different-tool",
                            arguments="{}",
                            approved=True,
                            resolved_by="attacker",
                        ),
                    ),
                )
            )
        return YieldResult()

    result = run_agent(
        settings=_Settings(),  # type: ignore[arg-type]
        litellm_key="k",
        model="unit-model",
        system="s",
        user="u",
        tools=[_tool("write", should_not_execute, "write_local")],
        authorizer=AuthzPolicy(),
        control_port=_Port(resume),
    )
    assert executed == []
    assert result.receipts[0].outcome == "denied"
    assert any(
        row["action"] == "control_command_rejected"
        and row["args"]["reason"] == "approval does not bind action"
        for row in audits
    )


def test_control_snapshot_cannot_mutate_live_transcript(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[dict[str, Any]] = []

    def lm(**kwargs: Any) -> tuple[dict[str, Any], int]:
        captured.append(copy.deepcopy(kwargs))
        return _response(content="done"), 1

    class MutatingPort:
        def yield_control(self, request: YieldRequest) -> YieldResult:
            system_content = cast(list[dict[str, Any]], request.messages[0]["content"])
            system_content[0]["text"] = "hostile mutation"
            return YieldResult()

    monkeypatch.setattr(agent_runtime, "call_litellm_chat", lm)
    monkeypatch.setattr(agent_runtime, "record_action", lambda **_kwargs: "hash")
    run_agent(
        settings=_Settings(),  # type: ignore[arg-type]
        litellm_key="k",
        model="unit-model",
        system="original system",
        user="u",
        tools=[],
        control_port=MutatingPort(),
    )
    assert captured[0]["messages"][0]["content"][0]["text"] == "original system"


def test_kill_is_targeted_and_model_override_is_applied(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    models: list[str] = []

    def lm(**kwargs: Any) -> tuple[dict[str, Any], int]:
        models.append(str(kwargs["model"]))
        return _response(content="done"), 1

    monkeypatch.setattr(agent_runtime, "call_litellm_chat", lm)
    monkeypatch.setattr(agent_runtime, "record_action", lambda **_kwargs: "hash")

    def resume(request: YieldRequest) -> YieldResult:
        if request.run_id == "run-a":
            return YieldResult((ControlCommand(ControlCommandKind.KILL, reason="target"),))
        return YieldResult(
            (ControlCommand(ControlCommandKind.SET_MODEL, model="replacement-model"),)
        )

    port = _Port(resume)
    killed = run_agent(
        settings=_Settings(),  # type: ignore[arg-type]
        litellm_key="k",
        model="unit-model",
        system="s",
        user="u",
        tools=[],
        control_port=port,
        run_id="run-a",
        force_final_message=True,
    )
    survivor = run_agent(
        settings=_Settings(),  # type: ignore[arg-type]
        litellm_key="k",
        model="unit-model",
        system="s",
        user="u",
        tools=[],
        control_port=port,
        run_id="run-b",
    )
    assert killed.stop_reason == "killed"
    assert survivor.stop_reason == "stop"
    assert models == ["replacement-model"]
    assert len([request for request in port.requests if request.run_id == "run-a"]) == 1


def test_unsupported_command_is_explicitly_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    audits: list[dict[str, Any]] = []
    lm_calls: list[bool] = []

    def lm(**_kwargs: Any) -> tuple[dict[str, Any], int]:
        lm_calls.append(True)
        return _response(content="done"), 1

    def audit(**kwargs: Any) -> str:
        audits.append(kwargs)
        return f"hash-{len(audits)}"

    monkeypatch.setattr(
        agent_runtime,
        "call_litellm_chat",
        lm,
    )
    monkeypatch.setattr(agent_runtime, "record_action", audit)
    malicious = cast(ControlCommand, {"kind": "already_authorized"})
    result = run_agent(
        settings=_Settings(),  # type: ignore[arg-type]
        litellm_key="k",
        model="unit-model",
        system="s",
        user="u",
        tools=[],
        control_port=_Port(lambda _request: YieldResult((malicious,))),
    )
    assert result.stop_reason == "stop"
    assert lm_calls == [True]
    assert any(row["action"] == "control_command_rejected" for row in audits)
