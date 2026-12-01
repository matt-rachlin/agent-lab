"""Audit-receipt binding and ratchet lifecycle security tests."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, cast

import pytest

from lab.platform import agent_runtime
from lab.platform.agent_control import (
    ControlCommand,
    ControlCommandKind,
    PendingAction,
    YieldPoint,
    YieldRequest,
    YieldResult,
)
from lab.platform.agent_runtime import Tool, run_agent
from lab.platform.authz import AuthzPolicy, Ratchet, RatchetState


@dataclass
class _Settings:
    litellm_url: str = "http://unit.test"


def _call(call_id: str, name: str, arguments: str = "{}") -> dict[str, Any]:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": arguments},
    }


def _response(*calls: dict[str, Any], content: str = "") -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if calls:
        message["tool_calls"] = list(calls)
    return {"choices": [{"message": message}]}


def _tool(name: str, impl: Any, side_effect: str = "read") -> Tool:
    return Tool(
        name=name,
        description=name,
        parameters={"type": "object", "properties": {}},
        impl=impl,
        side_effect=cast(Any, side_effect),
    )


@pytest.fixture(autouse=True)
def _runtime_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent_runtime, "is_killed", lambda: (False, None))
    monkeypatch.setattr(agent_runtime, "budget_exceeded", lambda: False)


def _patch_turns(
    monkeypatch: pytest.MonkeyPatch,
    turns: list[dict[str, Any]],
    audits: list[dict[str, Any]],
) -> None:
    responses = iter(turns)
    monkeypatch.setattr(agent_runtime, "call_litellm_chat", lambda **_kwargs: (next(responses), 1))

    def record(**kwargs: Any) -> str:
        audits.append(kwargs)
        return f"audit-{len(audits)}-{kwargs['action']}"

    monkeypatch.setattr(agent_runtime, "record_action", record)


def test_receipts_bind_two_calls_without_changing_legacy_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """INV-4: call/name/actor/outcome/hash cannot cross-bind in one turn."""
    audits: list[dict[str, Any]] = []
    executed: list[str] = []
    _patch_turns(
        monkeypatch,
        [
            _response(_call("call-a", "alpha"), _call("call-b", "beta")),
            _response(content="done"),
        ],
        audits,
    )

    class MixedAuthorizer:
        def decide(self, _actor: str, tool_name: str, _side_effect: str, _capability: str) -> str:
            return "allow" if tool_name == "alpha" else "deny"

    def alpha() -> dict[str, int]:
        executed.append("alpha")
        return {"alpha": 1}

    def beta() -> dict[str, int]:
        executed.append("beta")
        return {"beta": 2}

    result = run_agent(
        settings=_Settings(),  # type: ignore[arg-type]
        litellm_key="k",
        model="unit-model",
        system="s",
        user="u",
        tools=[
            _tool("alpha", alpha),
            _tool("beta", beta),
        ],
        actor="receipt-actor",
        authorizer=cast(Any, MixedAuthorizer()),
    )
    assert executed == ["alpha"]
    assert result.actor == "receipt-actor"
    assert result.tool_results == [
        {"name": "alpha", "args": {}, "result": {"alpha": 1}},
        {
            "name": "beta",
            "args": {},
            "result": {"error": "denied: side_effect 'read' not authorized"},
        },
    ]
    assert [
        (r.call_id, r.tool_name, r.actor, r.outcome, r.audit_row_hash) for r in result.receipts
    ] == [
        ("call-a", "alpha", "receipt-actor", "success", "audit-1-tool:alpha"),
        ("call-b", "beta", "receipt-actor", "denied", "audit-2-blocked:beta"),
    ]


def test_error_dry_run_and_bad_args_receipts_bind_audit_hashes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    audits: list[dict[str, Any]] = []
    _patch_turns(
        monkeypatch,
        [
            _response(
                _call("err", "explode"),
                _call("dry", "shadow"),
                _call("bad", "explode", "{bad json"),
            ),
            _response(content="done"),
        ],
        audits,
    )

    class Outcomes:
        def decide(self, _actor: str, tool_name: str, _side_effect: str, _capability: str) -> str:
            return "dry_run" if tool_name == "shadow" else "allow"

    result = run_agent(
        settings=_Settings(),  # type: ignore[arg-type]
        litellm_key="k",
        model="unit-model",
        system="s",
        user="u",
        tools=[
            _tool("explode", lambda: (_ for _ in ()).throw(RuntimeError("boom"))),
            _tool("shadow", lambda: pytest.fail("dry-run dispatched"), "write_local"),
        ],
        actor="evidence-actor",
        authorizer=cast(Any, Outcomes()),
    )
    assert [(r.call_id, r.outcome, r.audit_row_hash) for r in result.receipts] == [
        ("err", "error", "audit-1-tool:explode"),
        ("dry", "dry_run", "audit-2-dry_run:shadow"),
        ("bad", "error", "audit-3-badargs:explode"),
    ]


class _SpyRatchet:
    def __init__(self) -> None:
        self.clean: list[tuple[str, str, str]] = []
        self.incidents: list[tuple[str, str, str]] = []

    def is_ratcheted(self, _actor: str, _side_effect: str, _workflow: str) -> bool:
        return False

    def record_clean(self, actor: str, side_effect: str, workflow: str) -> RatchetState:
        self.clean.append((actor, side_effect, workflow))
        return RatchetState(len(self.clean))

    def record_incident(self, actor: str, side_effect: str, workflow: str) -> RatchetState:
        self.incidents.append((actor, side_effect, workflow))
        return RatchetState()


def test_ratchet_advances_only_approved_successful_earnable_action(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """INV-3: failure, denial, dry-run, and irreversible never earn credit."""
    spy = _SpyRatchet()
    policy = AuthzPolicy(ratchet=cast(Any, spy), workflow="wf-secure")
    audit: list[dict[str, Any]] = []

    def run_one(tool: Tool, *, approve: bool = True) -> Any:
        _patch_turns(
            monkeypatch,
            [_response(_call("c", tool.name)), _response(content="done")],
            audit,
        )
        return run_agent(
            settings=_Settings(),  # type: ignore[arg-type]
            litellm_key="k",
            model="unit-model",
            system="s",
            user="u",
            tools=[tool],
            actor="ratchet-actor",
            authorizer=policy,
            approver=lambda _request: approve,
        )

    success = run_one(_tool("success", lambda: "ok", "write_local"))
    failed = run_one(
        _tool("failed", lambda: (_ for _ in ()).throw(RuntimeError("boom")), "write_local")
    )
    denied = run_one(
        _tool("denied", lambda: pytest.fail("denied dispatched"), "write_local"), approve=False
    )
    policy.force_dry_run = True
    dry_run = run_one(_tool("dry", lambda: pytest.fail("dry-run dispatched"), "write_local"))
    policy.force_dry_run = False
    irreversible = run_one(_tool("send", lambda: "sent", "irreversible"))

    assert [
        result.receipts[0].outcome for result in (success, failed, denied, dry_run, irreversible)
    ] == [
        "success",
        "error",
        "denied",
        "dry_run",
        "success",
    ]
    assert spy.clean == [("ratchet-actor", "write_local", "wf-secure")]


def test_unreachable_ratchet_denies_without_execution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """INV-3: authority-state failure cannot widen a write into execution."""

    class UnreachableStore:
        def get(self, _actor: str, _side_effect: str, _workflow: str) -> RatchetState:
            raise RuntimeError("database unreachable")

        def put(
            self,
            _actor: str,
            _side_effect: str,
            _workflow: str,
            _state: RatchetState,
        ) -> None:
            raise RuntimeError("database unreachable")

    audits: list[dict[str, Any]] = []
    _patch_turns(
        monkeypatch,
        [_response(_call("c1", "write")), _response(content="done")],
        audits,
    )
    executed: list[bool] = []
    result = run_agent(
        settings=_Settings(),  # type: ignore[arg-type]
        litellm_key="k",
        model="unit-model",
        system="s",
        user="u",
        tools=[_tool("write", lambda: executed.append(True), "write_local")],
        authorizer=AuthzPolicy(ratchet=Ratchet(store=cast(Any, UnreachableStore())), workflow="wf"),
    )
    assert executed == []
    assert result.receipts[0].outcome == "denied"
    assert "authorization unavailable" in str(result.tool_results[0]["result"])


def test_kill_override_and_safety_veto_reset_ratchet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """INV-3: all three incident classes reset before further action."""
    spy = _SpyRatchet()
    policy = AuthzPolicy(ratchet=cast(Any, spy), workflow="wf-incidents")
    monkeypatch.setattr(agent_runtime, "record_action", lambda **_kwargs: "hash")
    monkeypatch.setattr(
        agent_runtime,
        "call_litellm_chat",
        lambda **_kwargs: (_response(_call("c1", "read")), 1),
    )

    class EditPort:
        def yield_control(self, request: YieldRequest) -> YieldResult:
            if request.point is YieldPoint.TOOL_DISPATCH:
                return YieldResult(
                    (
                        ControlCommand(
                            ControlCommandKind.EDIT_ACTION,
                            action=PendingAction("c1", "read", json.dumps({})),
                        ),
                    )
                )
            return YieldResult()

    run_agent(
        settings=_Settings(),  # type: ignore[arg-type]
        litellm_key="k",
        model="unit-model",
        system="s",
        user="u",
        tools=[_tool("read", lambda: "ok")],
        authorizer=policy,
        control_port=EditPort(),
        max_tool_calls=1,
    )

    class VetoPort:
        def yield_control(self, _request: YieldRequest) -> YieldResult:
            return YieldResult((ControlCommand(ControlCommandKind.SAFETY_VETO, reason="unsafe"),))

    vetoed = run_agent(
        settings=_Settings(),  # type: ignore[arg-type]
        litellm_key="k",
        model="unit-model",
        system="s",
        user="u",
        tools=[],
        authorizer=policy,
        control_port=VetoPort(),
    )
    monkeypatch.setattr(agent_runtime, "is_killed", lambda: (True, "global kill"))
    killed = run_agent(
        settings=_Settings(),  # type: ignore[arg-type]
        litellm_key="k",
        model="unit-model",
        system="s",
        user="u",
        tools=[],
        authorizer=policy,
    )
    assert vetoed.stop_reason == "safety_veto"
    assert killed.stop_reason == "killed"
    assert spy.incidents == [
        ("agent", "write_local", "wf-incidents"),
        ("agent", "write_local", "wf-incidents"),
        ("agent", "write_local", "wf-incidents"),
    ]
