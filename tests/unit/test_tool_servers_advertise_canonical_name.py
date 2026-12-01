"""Regression: every TOOL_SERVERS entry must advertise a FastMCP tool whose
name matches its registry key.

The `discover_tool_schemas()` invariant (lab.inspect_bridge.tools) raises if
a server advertises e.g. `'check'` when the registry key is `'hypothesis_check'`,
which silently bricks every sweep that goes through the inspect bridge.
The daily canary catches it next morning; this test catches it at CI.
"""

from __future__ import annotations

from lab.inspect_bridge.tools import discover_tool_schemas


def test_every_tool_server_advertises_its_canonical_name() -> None:
    schemas = discover_tool_schemas()
    from lab.agent.tools import TOOL_SERVERS

    assert set(schemas) == set(TOOL_SERVERS)
