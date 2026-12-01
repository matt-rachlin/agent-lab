"""Typed internal results for agent tool dispatch.

The discriminator makes dispatch failures exhaustive to type checkers.  The
``value`` carried by a successful result is deliberately opaque: individual
tools own their payload schemas, and the runtime must preserve those payloads
byte-for-byte when it passes them to the model.
"""

from __future__ import annotations

from typing import Literal, TypedDict


class ToolOk(TypedDict):
    """A successful tool dispatch and its unchanged tool-owned payload."""

    ok: Literal[True]
    value: object


class ToolErr(TypedDict):
    """A failed tool dispatch."""

    ok: Literal[False]
    error: str


ToolResult = ToolOk | ToolErr


def tool_ok(value: object) -> ToolOk:
    """Construct a successful tool result around ``value``."""

    return {"ok": True, "value": value}


def tool_err(error: str) -> ToolErr:
    """Construct a failed tool result with a model-readable message."""

    return {"ok": False, "error": error}
