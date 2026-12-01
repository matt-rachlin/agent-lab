"""Tool SDK contract tests (Wave-2 substrate).

Proves the enforced surface end-to-end over the real gate path (ADR-013
:class:`~lab.platform.authz.AuthzPolicy` + a fake approval sink):

* declare -> register -> invoke (auto-allowed read tool);
* a side-effecting/irreversible invocation is approval-gated;
* an over-scope attempt is refused (both the declaration bound and the
  authority bound);
* a side-effecting tool run uncontained is refused;
* an under-claiming capability declaration is rejected at construction.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from lab.heddle.bundle.manifest import ToolGrant
from lab.heddle.toolsdk import (
    ApprovalDenied,
    ContainerizationRequired,
    FileReadTool,
    FileWriteTool,
    InvocationContext,
    OverScopeError,
    ToolCapabilities,
    ToolDenied,
    ToolRegistry,
    invoke_tool,
    reference_registry,
)
from lab.heddle.toolsdk.context import InvocationContext as Ctx
from lab.heddle.toolsdk.tool import Tool

from lab.platform.authz import AuthzPolicy, Decision
from lab.platform.tool_result import ToolResult

# --------------------------------------------------------------------------- #
# Fakes: a policy that denies, and an approval sink that records + verdicts.
# --------------------------------------------------------------------------- #


class _DenyAll:
    """An Authorizer that refuses everything (to exercise the deny tier)."""

    def decide(self, actor: str, tool_name: str, side_effect: str, capability: str) -> Decision:
        return "deny"


def _value(result: ToolResult) -> dict[str, Any]:
    """Narrow a successful result to its tool-owned payload dict."""
    assert result["ok"] is True, result
    payload = result["value"]
    assert isinstance(payload, dict)
    return payload


def _error(result: ToolResult) -> str:
    """Narrow a failed result to its error string."""
    assert result["ok"] is False, result
    return result["error"]


class _RecordingApprover:
    """A fake human-in-the-loop sink: returns ``verdict`` and logs the request."""

    def __init__(self, verdict: bool) -> None:
        self.verdict = verdict
        self.requests: list[dict[str, Any]] = []

    def __call__(self, request: dict[str, Any]) -> bool:
        self.requests.append(request)
        return self.verdict


def _read_ctx(**overrides: Any) -> InvocationContext:
    base: dict[str, Any] = {"actor": "agent", "granted_scopes": frozenset({"fs:read"})}
    base.update(overrides)
    return InvocationContext(**base)


# --------------------------------------------------------------------------- #
# declare -> register -> invoke
# --------------------------------------------------------------------------- #


def test_declare_register_invoke_readonly(tmp_path: Path) -> None:
    (tmp_path / "hello.txt").write_text("hi there", encoding="utf-8")
    registry = ToolRegistry()
    registry.register(FileReadTool(tmp_path))

    assert "file_read" in registry
    assert registry.names() == ("file_read",)
    tool = registry.get("file_read")
    caps = tool.capabilities
    assert caps.name == "file_read"
    assert caps.scopes == frozenset({"fs:read"})
    assert caps.reversibility == "reversible"
    assert not caps.is_side_effecting

    # read is auto-allowed by the ADR-013 default gate: no approver, no container.
    result = invoke_tool(tool, {"path": "hello.txt"}, _read_ctx())
    assert _value(result)["content"] == "hi there"


def test_registry_refuses_duplicate(tmp_path: Path) -> None:
    registry = ToolRegistry()
    registry.register(FileReadTool(tmp_path))
    with pytest.raises(ValueError, match="already registered"):
        registry.register(FileReadTool(tmp_path))


def test_registry_get_missing() -> None:
    with pytest.raises(KeyError, match="no tool named"):
        ToolRegistry().get("nope")


# --------------------------------------------------------------------------- #
# approval gating for the irreversible / side-effecting tool
# --------------------------------------------------------------------------- #


def test_irreversible_tool_is_approval_gated_and_denied(tmp_path: Path) -> None:
    tool = FileWriteTool(tmp_path)
    assert tool.capabilities.is_irreversible
    approver = _RecordingApprover(verdict=False)
    ctx = InvocationContext(
        actor="agent",
        granted_scopes=frozenset({"fs:write"}),
        approver=approver,
        containerized=True,  # isolate the approval gate from the container gate
    )
    with pytest.raises(ApprovalDenied):
        invoke_tool(tool, {"path": "out.txt", "content": "x"}, ctx)
    # the gate really consulted the approver, and nothing was written.
    assert len(approver.requests) == 1
    assert approver.requests[0]["tool"] == "file_write"
    assert approver.requests[0]["side_effect"] == "irreversible"
    assert not (tmp_path / "out.txt").exists()


def test_irreversible_tool_runs_when_approved_and_contained(tmp_path: Path) -> None:
    tool = FileWriteTool(tmp_path)
    approver = _RecordingApprover(verdict=True)
    ctx = InvocationContext(
        actor="agent",
        granted_scopes=frozenset({"fs:write"}),
        approver=approver,
        containerized=True,
    )
    result = invoke_tool(tool, {"path": "out.txt", "content": "written!"}, ctx)
    assert _value(result)["written"] is True
    assert (tmp_path / "out.txt").read_text(encoding="utf-8") == "written!"


def test_side_effecting_tool_refused_uncontained(tmp_path: Path) -> None:
    tool = FileWriteTool(tmp_path)
    approver = _RecordingApprover(verdict=True)  # approval passes; container gate is next
    ctx = InvocationContext(
        actor="agent",
        granted_scopes=frozenset({"fs:write"}),
        approver=approver,
        containerized=False,
    )
    with pytest.raises(ContainerizationRequired):
        invoke_tool(tool, {"path": "out.txt", "content": "x"}, ctx)
    assert not (tmp_path / "out.txt").exists()


def test_dry_run_shadows_without_writing_or_container(tmp_path: Path) -> None:
    tool = FileWriteTool(tmp_path)
    ctx = InvocationContext(
        actor="agent",
        granted_scopes=frozenset({"fs:write"}),
        authorizer=AuthzPolicy(force_dry_run=True),
        containerized=False,  # a shadow needs no container
    )
    result = invoke_tool(tool, {"path": "out.txt", "content": "x"}, ctx)
    payload = _value(result)
    assert payload["written"] is False
    assert payload["dry_run"] is True
    assert not (tmp_path / "out.txt").exists()


# --------------------------------------------------------------------------- #
# over-scope refusal — both the declaration bound and the authority bound
# --------------------------------------------------------------------------- #


def test_over_scope_authority_refused(tmp_path: Path) -> None:
    # The run is granted only fs:read but invokes the write tool (needs fs:write).
    tool = FileWriteTool(tmp_path)
    ctx = InvocationContext(
        actor="agent",
        granted_scopes=frozenset({"fs:read"}),
        approver=_RecordingApprover(verdict=True),
        containerized=True,
    )
    with pytest.raises(OverScopeError, match="not granted"):
        invoke_tool(tool, {"path": "out.txt", "content": "x"}, ctx)


class _GreedyTool(Tool):
    """A misbehaving tool whose per-call scopes exceed its own declaration."""

    _CAPS = ToolCapabilities(
        grant=ToolGrant(name="greedy", scopes=("fs:read",), reversibility="reversible"),
        side_effect="read",
    )

    @property
    def capabilities(self) -> ToolCapabilities:
        return self._CAPS

    def scopes_for(self, args: Mapping[str, Any]) -> frozenset[str]:
        return frozenset({"fs:read", "fs:write"})  # exceeds the declared surface

    def run(self, args: Mapping[str, Any], context: Ctx) -> object:  # pragma: no cover
        return "should never run"


def test_over_scope_declaration_refused() -> None:
    tool = _GreedyTool()
    ctx = InvocationContext(actor="agent", granted_scopes=frozenset({"fs:read", "fs:write"}))
    with pytest.raises(OverScopeError, match="declared surface"):
        invoke_tool(tool, {}, ctx)


# --------------------------------------------------------------------------- #
# deny tier + tool_err + under-claim rejection
# --------------------------------------------------------------------------- #


def test_deny_tier_refused(tmp_path: Path) -> None:
    tool = FileReadTool(tmp_path)
    ctx = InvocationContext(
        actor="agent", granted_scopes=frozenset({"fs:read"}), authorizer=_DenyAll()
    )
    with pytest.raises(ToolDenied):
        invoke_tool(tool, {"path": "x"}, ctx)


def test_tool_own_error_is_tool_err_not_a_gate_refusal(tmp_path: Path) -> None:
    tool = FileReadTool(tmp_path)
    result = invoke_tool(tool, {"path": "missing.txt"}, _read_ctx())
    assert "not a readable file" in _error(result)


def test_capability_underclaim_rejected() -> None:
    # A pure reader that claims to be irreversible: contradictory, refused.
    with pytest.raises(ValueError, match="under-claims danger"):
        ToolCapabilities(
            grant=ToolGrant(name="bad", scopes=("fs:read",), reversibility="irreversible"),
            side_effect="read",
        )
    # An irreversible effect gated as a mere local write: also refused.
    with pytest.raises(ValueError, match="under-claims danger"):
        ToolCapabilities(
            grant=ToolGrant(name="bad2", scopes=("fs:write",), reversibility="irreversible"),
            side_effect="write_local",
        )


def test_path_escape_is_refused_as_tool_err(tmp_path: Path) -> None:
    tool = FileReadTool(tmp_path)
    result = invoke_tool(tool, {"path": "../escape.txt"}, _read_ctx())
    assert "outside the sandbox root" in _error(result)


def test_reference_registry_has_both_tools(tmp_path: Path) -> None:
    registry = reference_registry(tmp_path)
    assert set(registry.names()) == {"file_read", "file_write"}
