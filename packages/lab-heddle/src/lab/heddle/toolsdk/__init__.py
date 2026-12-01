"""Tool SDK — the runtime interface a real-world tool implements to be invoked
by a deployed agent, with its scopes / side-effects / reversibility / cost
declared (Wave-0 capability manifest) and **enforced at invocation**.

Layering: the Wave-0 :class:`~lab.heddle.bundle.manifest.ToolGrant` is the
*declaration*; this package is the *runtime* — a :class:`Tool` interface, a
:class:`ToolRegistry`, and a gated :func:`invoke_tool` path that runs a tool's
declared surface through the ADR-013 authorization tier
(:class:`~lab.platform.authz.Authorizer`), the approval broker
(:data:`~lab.platform.authz.ApprovalCallback`), and the ADR-039 containerization
marker. A tool cannot exceed its declared scopes, an irreversible tool is
approval-gated, and a side-effecting tool run uncontained is refused.

This is the substrate later Wave-2 items (auth-scopes, competence, approval-wire,
marketplace) build on: the single point where a tool's authority is *checked*,
not just advertised.
"""

from __future__ import annotations

from lab.heddle.toolsdk.context import InvocationContext
from lab.heddle.toolsdk.errors import (
    ApprovalDenied,
    ContainerizationRequired,
    OverScopeError,
    ToolDenied,
    ToolGateError,
)
from lab.heddle.toolsdk.invoke import invoke_tool
from lab.heddle.toolsdk.reference_tools import (
    FileReadTool,
    FileWriteTool,
    PathEscapeError,
    reference_registry,
)
from lab.heddle.toolsdk.registry import ToolRegistry
from lab.heddle.toolsdk.spec import ToolCapabilities
from lab.heddle.toolsdk.tool import Tool

__all__ = [
    "ApprovalDenied",
    "ContainerizationRequired",
    "FileReadTool",
    "FileWriteTool",
    "InvocationContext",
    "OverScopeError",
    "PathEscapeError",
    "Tool",
    "ToolCapabilities",
    "ToolDenied",
    "ToolGateError",
    "ToolRegistry",
    "invoke_tool",
    "reference_registry",
]
