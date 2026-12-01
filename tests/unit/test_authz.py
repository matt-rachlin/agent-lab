"""ADR-013 action-authorization enforcement — policy tiers, ratchet, and the
backward-compatible LAR hook. Pure unit tests; everything is mocked (no DB/GPU)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from unittest.mock import patch

import pytest

from lab.platform import authz
from lab.platform.agent_runtime import AgentResult, Tool
from lab.platform.authz import (
    ApprovalCallback,
    Authorizer,
    AuthzPolicy,
    InMemoryRatchetStore,
    Ratchet,
    default_authorizer,
    deny_approver,
)


@pytest.fixture(autouse=True)
def _unit_default_ratchet_store(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep this pure unit module off Postgres; persistence has its own suite."""

    def unit_default(*, workflow: str | None = None) -> AuthzPolicy:
        return AuthzPolicy(ratchet=Ratchet(store=InMemoryRatchetStore()), workflow=workflow or "")

    monkeypatch.setitem(globals(), "default_authorizer", unit_default)


# --------------------------------------------------------------------------- #
# Tier policy (ADR-013 §2 defaults)
# --------------------------------------------------------------------------- #


def test_read_classes_auto_allow() -> None:
    p = default_authorizer()
    assert p.decide("agent", "fs_read", "read", "fs") == "allow"
    assert p.decide("agent", "web_get", "external_read", "net") == "allow"


def test_write_local_requires_approval_by_default() -> None:
    p = default_authorizer()
    assert p.decide("agent", "fs_write", "write_local", "fs") == "require_approval"


def test_write_local_auto_when_granted() -> None:
    p = AuthzPolicy(grants={("agent", "write_local")})
    assert p.decide("agent", "fs_write", "write_local", "fs") == "allow"
    # grant is per-actor: a different actor is still gated.
    assert p.decide("other", "fs_write", "write_local", "fs") == "require_approval"


def test_irreversible_requires_approval_and_never_auto() -> None:
    # Even an explicit grant cannot make irreversible auto in v0.
    p = AuthzPolicy(grants={("agent", "irreversible")})
    assert p.decide("agent", "send_email", "irreversible", "mail") == "require_approval"


def test_unknown_class_denies() -> None:
    p = default_authorizer()
    assert p.decide("agent", "weird", "teleport", "x") == "deny"


def test_default_authorizer_installs_durable_ratchet_and_workflow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = InMemoryRatchetStore()
    constructed: list[bool] = []

    def _store() -> InMemoryRatchetStore:
        constructed.append(True)
        return store

    monkeypatch.setattr(authz, "PostgresRatchetStore", _store)
    policy = authz.default_authorizer(workflow="wf-production")
    assert constructed == [True]
    assert policy.ratchet is not None
    assert policy.ratchet.store is store
    assert policy.workflow == "wf-production"


def test_default_authorizer_fails_closed_when_store_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _unreachable() -> InMemoryRatchetStore:
        raise RuntimeError("ratchet database unavailable")

    monkeypatch.setattr(authz, "PostgresRatchetStore", _unreachable)
    with pytest.raises(RuntimeError, match="ratchet database unavailable"):
        authz.default_authorizer()


def test_force_dry_run_shadows_writes_but_not_reads() -> None:
    p = AuthzPolicy(force_dry_run=True)
    assert p.decide("agent", "fs_read", "read", "fs") == "allow"
    assert p.decide("agent", "fs_write", "write_local", "fs") == "dry_run"
    assert p.decide("agent", "send_email", "irreversible", "mail") == "dry_run"


# --------------------------------------------------------------------------- #
# Approval hook (fail-closed)
# --------------------------------------------------------------------------- #


def test_default_approver_denies() -> None:
    assert deny_approver({"tool": "fs_write"}) is False


# --------------------------------------------------------------------------- #
# Earned-autonomy ratchet (ADR-013 §3)
# --------------------------------------------------------------------------- #


def test_ratchet_flips_write_local_after_threshold() -> None:
    r = Ratchet(threshold=3, store=InMemoryRatchetStore(), approver=lambda _request: True)
    p = AuthzPolicy(ratchet=r, workflow="wf1")
    # Below threshold: still gated.
    r.record_clean("agent", "write_local", "wf1")
    r.record_clean("agent", "write_local", "wf1")
    assert p.decide("agent", "fs_write", "write_local", "fs") == "require_approval"
    # Third clean action crosses the threshold -> earned auto.
    r.record_clean("agent", "write_local", "wf1")
    assert r.is_ratcheted("agent", "write_local", "wf1")
    assert p.decide("agent", "fs_write", "write_local", "fs") == "allow"


def test_incident_resets_ratchet() -> None:
    r = Ratchet(threshold=2, store=InMemoryRatchetStore(), approver=lambda _request: True)
    p = AuthzPolicy(ratchet=r, workflow="wf1")
    r.record_clean("agent", "write_local", "wf1")
    r.record_clean("agent", "write_local", "wf1")
    assert p.decide("agent", "fs_write", "write_local", "fs") == "allow"
    # Any incident resets streak + revokes the ratchet.
    r.record_incident("agent", "write_local", "wf1")
    assert not r.is_ratcheted("agent", "write_local", "wf1")
    assert p.decide("agent", "fs_write", "write_local", "fs") == "require_approval"


def test_ratchet_is_per_workflow() -> None:
    r = Ratchet(threshold=1, store=InMemoryRatchetStore(), approver=lambda _request: True)
    r.record_clean("agent", "write_local", "wf1")
    assert r.is_ratcheted("agent", "write_local", "wf1")
    assert not r.is_ratcheted("agent", "write_local", "wf2")


def test_threshold_without_human_promotion_stays_gated() -> None:
    r = Ratchet(threshold=1, store=InMemoryRatchetStore())
    state = r.record_clean("agent", "write_local", "wf1")
    assert state.clean_streak == 1
    assert not state.ratcheted


def test_irreversible_never_ratchets() -> None:
    r = Ratchet(threshold=1, store=InMemoryRatchetStore())
    for _ in range(10):
        r.record_clean("agent", "irreversible", "wf1")
    assert not r.is_ratcheted("agent", "irreversible", "wf1")
    p = AuthzPolicy(ratchet=r, workflow="wf1")
    assert p.decide("agent", "send_email", "irreversible", "mail") == "require_approval"


# --------------------------------------------------------------------------- #
# LAR hook — enforcement + backward-compat
# --------------------------------------------------------------------------- #


def _stub_litellm(
    tool_calls: list[dict[str, Any]] | None,
) -> Callable[..., tuple[dict[str, Any], int]]:
    """Return one assistant turn with `tool_calls`, then an empty turn (stop)."""
    turns: list[dict[str, Any]] = [
        {"choices": [{"message": {"role": "assistant", "tool_calls": tool_calls or []}}]},
        {"choices": [{"message": {"role": "assistant", "content": "done"}}]},
    ]
    state = {"i": 0}

    def _call(**_kwargs: Any) -> tuple[dict[str, Any], int]:
        i = min(state["i"], len(turns) - 1)
        state["i"] += 1
        return turns[i], 1

    return _call


def _tool_call(name: str, args: str = "{}") -> dict[str, Any]:
    return {"id": "c1", "function": {"name": name, "arguments": args}}


def _make_tool(name: str, side_effect: str, spy: list[str]) -> Tool:
    def impl(**_kwargs: Any) -> dict[str, str]:
        spy.append(name)
        return {"ok": name}

    return Tool(
        name=name,
        description=name,
        parameters={"type": "object", "properties": {}},
        impl=impl,
        side_effect=side_effect,  # type: ignore[arg-type]
    )


def _run(
    tool: Tool,
    *,
    authorizer: Authorizer | None = None,
    allow: set[str] | None = None,
    approver: ApprovalCallback | None = None,
) -> AgentResult:
    from lab.platform import agent_runtime

    kwargs: dict[str, Any] = {}
    if allow is not None:
        kwargs["allow_side_effects"] = allow
    if authorizer is not None:
        kwargs["authorizer"] = authorizer
    if approver is not None:
        kwargs["approver"] = approver
    with (
        patch.object(agent_runtime, "call_litellm_chat", _stub_litellm([_tool_call(tool.name)])),
        patch.object(agent_runtime, "record_action", return_value="h"),
    ):
        return agent_runtime.run_agent(
            settings=object(),  # type: ignore[arg-type]
            litellm_key="k",
            model="m",
            system="s",
            user="u",
            tools=[tool],
            **kwargs,
        )


def test_backward_compat_authorizer_none_uses_old_gate() -> None:
    # write_local not in the (default) allow-set -> blocked, exactly as before.
    spy: list[str] = []
    tool = _make_tool("fs_write", "write_local", spy)
    res = _run(tool)  # authorizer=None
    assert spy == []  # never executed
    assert "blocked" in str(res.tool_results[0]["result"])


def test_backward_compat_allow_set_executes_read() -> None:
    spy: list[str] = []
    tool = _make_tool("fs_read", "read", spy)
    res = _run(tool)
    assert spy == ["fs_read"]
    assert res.tool_results[0]["result"] == {"ok": "fs_read"}


def test_authorizer_allow_executes() -> None:
    spy: list[str] = []
    tool = _make_tool("fs_read", "read", spy)
    res = _run(tool, authorizer=default_authorizer())
    assert spy == ["fs_read"]
    assert res.tool_results[0]["result"] == {"ok": "fs_read"}


def test_authorizer_require_approval_approver_yes_executes() -> None:
    spy: list[str] = []
    tool = _make_tool("fs_write", "write_local", spy)
    res = _run(tool, authorizer=default_authorizer(), approver=lambda _req: True)
    assert spy == ["fs_write"]
    assert res.tool_results[0]["result"] == {"ok": "fs_write"}


def test_authorizer_require_approval_approver_no_denies() -> None:
    spy: list[str] = []
    tool = _make_tool("fs_write", "write_local", spy)
    res = _run(tool, authorizer=default_authorizer(), approver=lambda _req: False)
    assert spy == []  # never executed
    assert "denied" in str(res.tool_results[0]["result"]).lower()


def test_authorizer_require_approval_default_is_fail_closed() -> None:
    # No approver wired -> fail-closed deny.
    spy: list[str] = []
    tool = _make_tool("fs_write", "write_local", spy)
    _run(tool, authorizer=default_authorizer())
    assert spy == []


def test_authorizer_dry_run_shadows_without_executing() -> None:
    spy: list[str] = []
    tool = _make_tool("fs_write", "write_local", spy)
    res = _run(tool, authorizer=AuthzPolicy(force_dry_run=True))
    assert spy == []  # shadow: real impl never called
    assert res.tool_results[0]["result"].get("dry_run") is True


def test_authorizer_deny_refuses() -> None:
    spy: list[str] = []
    tool = _make_tool("weird", "teleport", spy)
    res = _run(tool, authorizer=default_authorizer())
    assert spy == []
    assert "denied" in str(res.tool_results[0]["result"]).lower()
