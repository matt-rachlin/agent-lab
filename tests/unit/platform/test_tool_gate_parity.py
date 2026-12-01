"""Drift guard: the shared tool gate agrees with the runtime's inline gate.

``lab.platform.tool_gate.resolve_tier`` is the single source of truth for the
ADR-013 tier+approval verdict. The toolsdk invoker calls it directly; the
load-bearing ``agent_runtime._execute_tool`` keeps its own byte-for-byte inline
copy (unchanged, because it is welded to its exact audit strings / error text /
raise-vs-return contract). This test is what makes that safe: it feeds identical
inputs through BOTH and asserts the shared helper's verdict maps onto the exact
outcome the runtime produces, so the two implementations cannot silently diverge.

It also runs the toolsdk invoker end-to-end over the same authorizers to prove
the SDK's raise/allow contract follows the same verdict the runtime enforces.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from lab.heddle.toolsdk import (
    ApprovalDenied,
    FileReadTool,
    InvocationContext,
    ToolDenied,
    invoke_tool,
)

from lab.platform import agent_runtime
from lab.platform.agent_runtime import DEFAULT_ALLOWED, Tool, _execute_tool
from lab.platform.authz import Decision
from lab.platform.tool_gate import GateVerdict, resolve_tier

# --------------------------------------------------------------------------- #
# Stub authorizers / approvers exercising every branch of the decision tree.
# --------------------------------------------------------------------------- #


class _Fixed:
    """An authorizer that always returns ``decision`` (incl. out-of-contract)."""

    def __init__(self, decision: str) -> None:
        self._decision = decision

    def decide(self, actor: str, tool_name: str, side_effect: str, capability: str) -> Decision:
        return self._decision  # type: ignore[return-value]  # deliberately allows bogus values


class _Raises:
    """An authorizer whose ``decide`` raises — authority is unreadable."""

    def decide(self, actor: str, tool_name: str, side_effect: str, capability: str) -> Decision:
        raise RuntimeError("authz backend unavailable")


def _yes(_request: dict[str, Any]) -> bool:
    return True


def _no(_request: dict[str, Any]) -> bool:
    return False


def _boom(_request: dict[str, Any]) -> bool:
    raise RuntimeError("approver crashed")


#: A GateVerdict maps onto exactly one runtime ``_ToolExecution.outcome``.
_VERDICT_TO_OUTCOME: dict[GateVerdict, str] = {
    GateVerdict.ALLOW: "success",
    GateVerdict.DRY_RUN: "dry_run",
    GateVerdict.DENY: "denied",
    GateVerdict.APPROVAL_DENIED: "denied",
    GateVerdict.AUTHZ_UNAVAILABLE: "denied",
    GateVerdict.INVALID: "denied",
}

# (label, authorizer, approver, expected verdict)
_CASES = [
    ("allow", _Fixed("allow"), _no, GateVerdict.ALLOW),
    ("approve->yes", _Fixed("require_approval"), _yes, GateVerdict.ALLOW),
    ("approve->no", _Fixed("require_approval"), _no, GateVerdict.APPROVAL_DENIED),
    ("approve->raise", _Fixed("require_approval"), _boom, GateVerdict.APPROVAL_DENIED),
    ("deny", _Fixed("deny"), _no, GateVerdict.DENY),
    ("dry_run", _Fixed("dry_run"), _no, GateVerdict.DRY_RUN),
    ("authz-raises", _Raises(), _no, GateVerdict.AUTHZ_UNAVAILABLE),
    ("invalid", _Fixed("bogus"), _no, GateVerdict.INVALID),
]


def _read_tool() -> Tool:
    """A runtime tool whose ``side_effect='read'`` keeps the clean-write /
    ratchet path out of the parity check (the stub authorizers ignore the class
    anyway)."""
    return Tool(
        name="probe",
        description="d",
        parameters={"type": "object", "properties": {}},
        impl=lambda: {"k": 1},
        side_effect="read",
    )


@pytest.fixture(autouse=True)
def _no_audit_db(monkeypatch: pytest.MonkeyPatch) -> None:
    """``_execute_tool`` audits via ``record_action`` (Postgres); stub it out."""
    monkeypatch.setattr(agent_runtime, "record_action", lambda **kw: "")


@pytest.mark.parametrize(("label", "authorizer", "approver", "expected"), _CASES)
def test_resolve_tier_matches_runtime_execute_tool(
    label: str,
    authorizer: Any,
    approver: Any,
    expected: GateVerdict,
) -> None:
    """The shared verdict and the runtime's inline outcome agree, case by case."""
    verdict = resolve_tier(
        authorizer=authorizer,
        actor="agent",
        tool_name="probe",
        side_effect="read",
        capability="",
        approver=approver,
        approval_request={"actor": "agent", "tool": "probe", "side_effect": "read"},
    )
    assert verdict is expected, label

    execution = _execute_tool(
        tool=_read_tool(),
        name="probe",
        args={},
        args_error=None,
        actor="agent",
        allowed=DEFAULT_ALLOWED,
        authorizer=authorizer,
        approve=approver,
    )
    assert execution.outcome == _VERDICT_TO_OUTCOME[verdict], label


def test_toolsdk_invoke_follows_the_same_verdict(tmp_path: Path) -> None:
    """End-to-end: the toolsdk invoker's raise/allow contract tracks the verdict.

    ``FileReadTool`` is non-side-effecting, so the container gate never fires and
    this isolates the shared tier gate the SDK now delegates to.
    """
    (tmp_path / "hello.txt").write_text("hi", encoding="utf-8")

    def _ctx(authorizer: Any, approver: Any) -> InvocationContext:
        return InvocationContext(
            actor="agent",
            granted_scopes=frozenset({"fs:read"}),
            authorizer=authorizer,
            approver=approver,
        )

    for label, authorizer, approver, expected in _CASES:
        tool = FileReadTool(tmp_path)
        ctx = _ctx(authorizer, approver)
        if expected in {GateVerdict.ALLOW, GateVerdict.DRY_RUN}:
            # A read tool ignores dry_run and simply reads: both resolve to ok.
            result = invoke_tool(tool, {"path": "hello.txt"}, ctx)
            assert result["ok"] is True, label
        elif expected is GateVerdict.APPROVAL_DENIED:
            with pytest.raises(ApprovalDenied):
                invoke_tool(tool, {"path": "hello.txt"}, ctx)
        else:  # DENY / AUTHZ_UNAVAILABLE / INVALID
            with pytest.raises(ToolDenied):
                invoke_tool(tool, {"path": "hello.txt"}, ctx)
