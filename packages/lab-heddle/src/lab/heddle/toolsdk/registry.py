"""A registry of :class:`~lab.heddle.toolsdk.tool.Tool` instances keyed by name.

The registry is the runtime counterpart to a Bundle's tool grants: a deployed
agent is handed a registry, and every tool it can name resolves through here.
Registration is strict — a duplicate name or a name/declaration mismatch is a
programming error, refused eagerly rather than silently shadowing.
"""

from __future__ import annotations

from collections.abc import Iterator

from lab.heddle.toolsdk.tool import Tool


class ToolRegistry:
    """A name -> ``Tool`` map with strict registration."""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> Tool:
        """Register ``tool`` under its declared name; refuse a duplicate."""
        name = tool.name
        if name in self._tools:
            raise ValueError(f"a tool named {name!r} is already registered")
        self._tools[name] = tool
        return tool

    def get(self, name: str) -> Tool:
        """Resolve ``name`` to its ``Tool``; raise ``KeyError`` if absent."""
        try:
            return self._tools[name]
        except KeyError as exc:
            raise KeyError(f"no tool named {name!r} is registered") from exc

    def __contains__(self, name: object) -> bool:
        return name in self._tools

    def __iter__(self) -> Iterator[Tool]:
        return iter(self._tools.values())

    def __len__(self) -> int:
        return len(self._tools)

    def names(self) -> tuple[str, ...]:
        """Registered tool names, in registration order."""
        return tuple(self._tools)
