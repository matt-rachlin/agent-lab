"""Tests for the tool capability manifest + reconcile (ADR-079, roadmap §1b item 23)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from lab.heddle.bundle import (
    AgentSystemBundle,
    BodyRef,
    ModelPolicy,
    ToolCapability,
    ToolGrant,
    has_danger,
    reconcile,
)

_CREATED = datetime(2026, 7, 21, 12, 0, 0, tzinfo=UTC)


def _bundle(*tools: ToolGrant, **overrides: Any) -> AgentSystemBundle:
    fields: dict[str, Any] = {
        "name": "assistant",
        "version": 1,
        "created_at": _CREATED,
        "body": BodyRef(name="coder"),
        "model": ModelPolicy(default="m"),
        "tools": tools,
    }
    fields.update(overrides)
    return AgentSystemBundle.declare(**fields)


def test_consistent_grants_produce_no_issues() -> None:
    bundle = _bundle(
        ToolGrant(name="email_send", reversibility="irreversible"),
        ToolGrant(name="fs_read", reversibility="reversible"),
    )
    assert reconcile(bundle) == []


def test_under_claim_is_flagged_as_danger() -> None:
    # email_send is registered irreversible; declaring it reversible is the dangerous lie.
    bundle = _bundle(ToolGrant(name="email_send", reversibility="reversible"))
    issues = reconcile(bundle)
    assert len(issues) == 1
    assert issues[0].startswith("DANGER")
    assert has_danger(issues)


def test_over_claim_is_allowed() -> None:
    # Declaring fs_read (reversible) as irreversible only makes the control plane safer.
    bundle = _bundle(ToolGrant(name="fs_read", reversibility="irreversible"))
    assert reconcile(bundle) == []


def test_unknown_tool_warns_but_is_not_danger() -> None:
    bundle = _bundle(ToolGrant(name="teleport", reversibility="reversible"))
    issues = reconcile(bundle)
    assert len(issues) == 1
    assert "unknown tool" in issues[0]
    assert not has_danger(issues)


def test_custom_registry_is_honored() -> None:
    registry = {"gizmo": ToolCapability(name="gizmo", reversibility="irreversible")}
    bundle = _bundle(ToolGrant(name="gizmo", reversibility="compensable"))
    issues = reconcile(bundle, registry)
    assert has_danger(issues)
