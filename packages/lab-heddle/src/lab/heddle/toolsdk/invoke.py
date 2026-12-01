"""The gated invocation path — the SDK's enforcement point.

``invoke_tool`` is the *only* sanctioned way to run a :class:`~lab.heddle.toolsdk.tool.Tool`.
It runs the declared surface through four gates, in order, before ``Tool.run`` is
ever reached:

1. **Over-scope (declaration).** The call's ``scopes_for(args)`` must be a subset
   of the tool's declared scopes — a tool may not out-reach its own manifest.
   This is the runtime mirror of the R4 tool-leg equality discipline: what is
   declared bounds what may be used.
2. **Over-scope (authority).** Those scopes must also be a subset of the run's
   ``granted_scopes`` — the deployed agent may not use a scope it was not granted.
3. **Authorization tier** (ADR-013). Resolved by the *shared* platform gate
   :func:`lab.platform.tool_gate.resolve_tier` — the single source of truth this
   invoker and ``agent_runtime._execute_tool`` both use, so the two enforcement
   sites cannot drift. ``deny`` refuses; ``require_approval`` calls the
   human-in-the-loop approver and refuses on a ``False`` verdict; ``dry_run``
   flips the context to shadow mode; ``allow`` proceeds. An irreversible tool
   always lands at ``require_approval``. An authorizer/approver error or an
   out-of-contract decision is fail-closed (refused), matching the runtime.
4. **Containerization** (ADR-039). A side-effecting tool run outside the
   container marker (:func:`lab.platform.tool_gate.is_containerized`) is refused
   — mutation must be contained.

A gate refusal *raises* (:mod:`lab.heddle.toolsdk.errors`); only the tool's own
execution is wrapped in a :data:`~lab.platform.tool_result.ToolResult`. That
split is deliberate: a raised error means "the surface was enforced and the call
never ran", a ``tool_err`` means "the call ran and failed on its own terms".
"""

from __future__ import annotations

import contextlib
from collections.abc import Mapping
from typing import Any

from lab.heddle.toolsdk.context import InvocationContext
from lab.heddle.toolsdk.errors import (
    ApprovalDenied,
    ContainerizationRequired,
    OverScopeError,
    ToolDenied,
)
from lab.heddle.toolsdk.tool import Tool

from lab.platform.tool_gate import GateVerdict, resolve_tier
from lab.platform.tool_result import ToolResult, tool_err, tool_ok


def _capability_id(tool: Tool) -> str:
    """The ADR-013 capability id the authorizer decides on for ``tool``."""
    return f"tool:{tool.name}"


def _audit(context: InvocationContext, tool: Tool, action: str, outcome: str | None) -> None:
    """Best-effort, fail-soft hash-chained audit of a gate outcome.

    Off by default (``context.audit`` is False) so the SDK is usable without a
    Postgres audit chain; when on, any failure to record is swallowed — an audit
    outage must never wedge a gate open or closed.
    """
    if not context.audit:
        return
    with contextlib.suppress(Exception):
        from lab.platform.control import record_action

        record_action(
            actor=context.actor,
            action=action,
            args={"tool": tool.name, "side_effect": tool.capabilities.side_effect},
            outcome=outcome,
        )


def invoke_tool(
    tool: Tool,
    args: Mapping[str, Any],
    context: InvocationContext,
) -> ToolResult:
    """Run ``tool`` through the SDK's gates and return its result.

    Raises :class:`~lab.heddle.toolsdk.errors.OverScopeError`,
    :class:`~lab.heddle.toolsdk.errors.ToolDenied`,
    :class:`~lab.heddle.toolsdk.errors.ApprovalDenied`, or
    :class:`~lab.heddle.toolsdk.errors.ContainerizationRequired` when a gate
    refuses. Returns :func:`~lab.platform.tool_result.tool_ok` /
    :func:`~lab.platform.tool_result.tool_err` for the tool's own execution.
    """
    caps = tool.capabilities
    requested = frozenset(tool.scopes_for(args))

    # Gate 1 — declaration bound: the tool may not exceed its own manifest.
    over_declared = requested - caps.scopes
    if over_declared:
        _audit(context, tool, "toolsdk_over_scope_declared", "refused")
        raise OverScopeError(
            f"tool {tool.name!r} requested scopes {sorted(over_declared)} outside its "
            f"declared capability {sorted(caps.scopes)} — a tool may not exceed its "
            "declared surface"
        )

    # Gate 2 — authority bound: the run may not use an ungranted scope.
    over_granted = requested - context.granted_scopes
    if over_granted:
        _audit(context, tool, "toolsdk_over_scope_granted", "refused")
        raise OverScopeError(
            f"tool {tool.name!r} requested scopes {sorted(over_granted)} not granted to "
            f"this run (granted {sorted(context.granted_scopes)})"
        )

    # Gate 3 — ADR-013 authorization tier, via the shared platform gate
    # (`lab.platform.tool_gate.resolve_tier`) so this invoker and
    # `agent_runtime._execute_tool` decide "is this call allowed" through ONE
    # implementation. The verdict is fail-closed on every error branch, exactly
    # as the runtime's inline gate is; only the raise-vs-return contract below is
    # toolsdk-specific.
    verdict = resolve_tier(
        authorizer=context.authorizer,
        actor=context.actor,
        tool_name=tool.name,
        side_effect=caps.side_effect,
        capability=_capability_id(tool),
        approver=context.approver,
        approval_request={
            "actor": context.actor,
            "tool": tool.name,
            "side_effect": caps.side_effect,
            "capability": _capability_id(tool),
            "args": dict(args),
            "context": {"workflow": context.workflow},
        },
    )
    run_context = context
    if verdict is GateVerdict.APPROVAL_DENIED:
        _audit(context, tool, "toolsdk_approval_denied", "refused")
        raise ApprovalDenied(f"tool {tool.name!r} requires approval and the approver denied it")
    if verdict in {GateVerdict.DENY, GateVerdict.AUTHZ_UNAVAILABLE, GateVerdict.INVALID}:
        _audit(context, tool, "toolsdk_denied", "refused")
        raise ToolDenied(
            f"tool {tool.name!r} ({caps.side_effect}) resolved to '{verdict.value}' for actor "
            f"{context.actor!r}"
        )
    if verdict is GateVerdict.DRY_RUN:
        run_context = context.as_dry_run()

    # Gate 4 — ADR-039 containerization for anything that mutates state. A
    # dry_run is exempt: it shadows the effect and never touches the real target.
    if caps.is_side_effecting and not run_context.dry_run and not run_context.containerized:
        _audit(context, tool, "toolsdk_uncontainerized", "refused")
        raise ContainerizationRequired(
            f"tool {tool.name!r} is side-effecting ({caps.side_effect}) but was invoked "
            "outside the ADR-039 container (LAB_AGENT_CONTAINERIZED unset) — mutation "
            "must be contained"
        )

    # All gates passed — run the tool. Its own failure is a tool_err, not a gate refusal.
    try:
        value = tool.run(args, run_context)
    except Exception as exc:
        _audit(context, tool, "toolsdk_run_error", "error")
        return tool_err(str(exc))
    _audit(context, tool, "toolsdk_run_ok", "ok")
    return tool_ok(value)
