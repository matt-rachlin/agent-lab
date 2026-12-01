"""The ``Tool`` interface a real-world tool implements to be invoked by an agent.

A ``Tool`` is the runtime generalization of the hand-built ``lab.agent.tools.*``
servers (``fs_read`` / ``shell_exec`` / ``fs_write`` …): each of those is a bare
function the harness trusts. A ``Tool`` instead **declares** its capability
(:class:`~lab.heddle.toolsdk.spec.ToolCapabilities` — scopes, reversibility,
cost, gate class) and exposes the minimal scopes a *given* call needs, so the
declared surface can be enforced at invocation rather than assumed.

Contract:

* ``capabilities`` is the tool's authoritative, immutable declaration.
* ``scopes_for(args)`` returns the scopes *this* call requires — a subset of the
  declared scopes. The default reports the full declared surface; a tool with
  per-call scope granularity overrides it. The invoker refuses any call whose
  ``scopes_for`` exceeds the declaration (a tool may not out-reach its manifest).
* ``run(args, context)`` performs the work and returns an opaque, tool-owned
  payload. **It is never called directly** — only
  :func:`lab.heddle.toolsdk.invoke.invoke_tool` calls it, and only after every
  gate has passed. A side-effecting tool must honor ``context.dry_run`` by
  shadowing instead of mutating.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from lab.heddle.toolsdk.spec import ToolCapabilities

if TYPE_CHECKING:
    from lab.heddle.toolsdk.context import InvocationContext


class Tool(ABC):
    """A capability-declaring, gate-enforced invocable unit."""

    @property
    @abstractmethod
    def capabilities(self) -> ToolCapabilities:
        """This tool's authoritative capability declaration."""

    @property
    def name(self) -> str:
        """The tool's name — always its declared grant name."""
        return self.capabilities.name

    def scopes_for(self, args: Mapping[str, Any]) -> frozenset[str]:
        """Scopes this specific call requires (default: the full declared set).

        Override to narrow per call; the invoker enforces that the result is a
        subset of :attr:`ToolCapabilities.scopes` (a tool cannot exceed its
        declaration) and of the run's granted scopes (authority).
        """
        return self.capabilities.scopes

    @abstractmethod
    def run(self, args: Mapping[str, Any], context: InvocationContext) -> object:
        """Execute the tool. Called by the invoker only, after all gates pass."""
