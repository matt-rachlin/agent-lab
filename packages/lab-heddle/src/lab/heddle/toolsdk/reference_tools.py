"""Reference tools implementing the SDK end-to-end.

Two real tools, chosen to exercise both ends of the gate ladder over a single
sandbox root:

* :class:`FileReadTool` — read-only (``side_effect='read'``, ``reversible``).
  Auto-allowed by the ADR-013 default gate; needs no container and no approval.
* :class:`FileWriteTool` — side-effecting and ``irreversible`` (an overwrite
  cannot be undone). Always lands at ``require_approval`` and must run contained;
  it honors ``context.dry_run`` by reporting what it *would* write without
  touching disk.

Both confine every path to a construction-time ``root`` (a ``..`` escape is
refused) — the same posture ``lab.agent.tools._common.resolve_workspace_path``
takes for the containerized agent tools.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from lab.heddle.bundle.manifest import ToolGrant
from lab.heddle.toolsdk.context import InvocationContext
from lab.heddle.toolsdk.registry import ToolRegistry
from lab.heddle.toolsdk.spec import ToolCapabilities
from lab.heddle.toolsdk.tool import Tool


class PathEscapeError(ValueError):
    """A tool argument resolved outside its sandbox root."""


def _resolve_within(root: Path, raw: str) -> Path:
    """Resolve ``raw`` under ``root``, refusing any escape past it."""
    candidate = (root / raw).resolve() if not Path(raw).is_absolute() else Path(raw).resolve()
    if candidate != root and root not in candidate.parents:
        raise PathEscapeError(f"{raw!r} resolves outside the sandbox root {root}")
    return candidate


class FileReadTool(Tool):
    """Read a UTF-8 file under ``root`` — a scoped, reversible, read-only tool."""

    _CAPABILITIES = ToolCapabilities(
        grant=ToolGrant(
            name="file_read",
            scopes=("fs:read",),
            reversibility="reversible",
            cost_class="free",
        ),
        side_effect="read",
    )

    def __init__(self, root: Path | str) -> None:
        self._root = Path(root).expanduser().resolve()

    @property
    def capabilities(self) -> ToolCapabilities:
        return self._CAPABILITIES

    def scopes_for(self, args: Mapping[str, Any]) -> frozenset[str]:
        return frozenset({"fs:read"})

    def run(self, args: Mapping[str, Any], context: InvocationContext) -> object:
        path = _resolve_within(self._root, str(args["path"]))
        if not path.is_file():
            raise FileNotFoundError(f"{args['path']!r} is not a readable file")
        content = path.read_text(encoding="utf-8")
        return {"path": str(path), "size": len(content.encode("utf-8")), "content": content}


class FileWriteTool(Tool):
    """Overwrite a file under ``root`` — a side-effecting, irreversible tool.

    Because an overwrite destroys the prior contents, the effect is
    ``irreversible``: the invoker always routes it through the approval gate and
    refuses it outside a container. On a ``dry_run`` tier it reports the intended
    write without performing it.
    """

    _CAPABILITIES = ToolCapabilities(
        grant=ToolGrant(
            name="file_write",
            scopes=("fs:write",),
            reversibility="irreversible",
            cost_class="free",
        ),
        side_effect="irreversible",
    )

    def __init__(self, root: Path | str) -> None:
        self._root = Path(root).expanduser().resolve()

    @property
    def capabilities(self) -> ToolCapabilities:
        return self._CAPABILITIES

    def scopes_for(self, args: Mapping[str, Any]) -> frozenset[str]:
        return frozenset({"fs:write"})

    def run(self, args: Mapping[str, Any], context: InvocationContext) -> object:
        path = _resolve_within(self._root, str(args["path"]))
        content = str(args["content"])
        n_bytes = len(content.encode("utf-8"))
        if context.dry_run:
            return {"path": str(path), "bytes": n_bytes, "written": False, "dry_run": True}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return {"path": str(path), "bytes": n_bytes, "written": True, "dry_run": False}


def reference_registry(root: Path | str) -> ToolRegistry:
    """A :class:`~lab.heddle.toolsdk.registry.ToolRegistry` with both reference tools.

    Convenience for tests/demos and the ``file_read`` / ``file_write`` capability
    pair; returns the registry so callers can extend it.
    """
    registry = ToolRegistry()
    registry.register(FileReadTool(root))
    registry.register(FileWriteTool(root))
    return registry
