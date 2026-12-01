"""Gate refusals raised by the Tool SDK invocation path.

These are **hard refusals** — a gate decided the call must not run — and are
distinct from a tool that *ran* and returned :func:`lab.platform.tool_result.tool_err`.
The invoker (:func:`lab.heddle.toolsdk.invoke.invoke_tool`) raises one of these
*before* ``Tool.run`` is ever reached; a raised gate error therefore proves the
declared surface was enforced, not merely advertised.
"""

from __future__ import annotations


class ToolGateError(RuntimeError):
    """Base for every refusal the SDK's gates produce before a tool executes."""


class OverScopeError(ToolGateError):
    """The invocation requested a scope outside the enforceable surface.

    Two shapes, both blocking (mirror of the manifest's declare-vs-enforce
    equality discipline — a call may never exceed what was declared *or* what
    the run was granted):

    * the tool's per-call scopes exceed its own declared capability, or
    * the per-call scopes exceed the scopes this run was granted.
    """


class ToolDenied(ToolGateError):
    """The authorization policy resolved the call to ``deny`` (fail-closed)."""


class ApprovalDenied(ToolGateError):
    """A ``require_approval`` call was refused by the human-in-the-loop approver.

    The default approver denies, so an unwired approval gate lands here rather
    than silently executing an irreversible action.
    """


class ContainerizationRequired(ToolGateError):
    """A side-effecting tool was invoked outside the ADR-039 container marker.

    Mirrors :class:`lab.platform.agent_runtime.ContainerizationError`: a tool
    that mutates state must run contained. Set ``LAB_AGENT_CONTAINERIZED=1``
    (the container runner does) or pass ``containerized=True`` on the context
    for an explicit, audited host exception (tests / read-only debugging).
    """
