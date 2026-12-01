"""Unit tests for `lab.platform.mcp` — aggregate MCP HTTP server + external client.

Two surfaces under test:

* :func:`build_aggregate_server` — the security default: read / external_read
  tools are exposed, mutating tools (``shell_exec`` / ``fs_write`` /
  ``python_eval``) are EXCLUDED unless allowlisted by name. Verified over the
  ``mcp`` SDK's in-memory client/server transport (no ports, no model calls).
* :class:`ExternalMCPClient` — lists + calls tools against a real in-process
  streamable-http server (uvicorn on a loopback port; no external network).
"""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator

import pytest
import uvicorn
from mcp.shared.memory import create_connected_server_and_client_session

from lab.platform.mcp import (
    READONLY_SIDE_EFFECTS,
    TOOL_SIDE_EFFECTS,
    ExternalMCPClient,
    build_aggregate_server,
    excluded_tools,
    is_readonly_tool,
    select_exposed_tools,
)

_MUTATING = {"fs_write", "shell_exec", "python_eval"}


# --------------------------------------------------------------------------- #
# 1. classification + selection (pure, no I/O)
# --------------------------------------------------------------------------- #


def test_mutating_tools_are_not_readonly() -> None:
    for name in _MUTATING:
        assert TOOL_SIDE_EFFECTS[name] not in READONLY_SIDE_EFFECTS
        assert not is_readonly_tool(name)


def test_unknown_tool_is_failclosed() -> None:
    # An unclassified tool is treated as mutating -> never exposed by default.
    assert not is_readonly_tool("some_future_tool")


def test_select_default_excludes_mutating() -> None:
    exposed = select_exposed_tools()
    for name in _MUTATING:
        assert name not in exposed
    # sanity: a couple of read-only tools ARE present
    assert "sympy_eval" in exposed
    assert "web_search" in exposed


def test_select_allowlist_opts_in_by_name() -> None:
    exposed = select_exposed_tools(allowlist={"fs_write"})
    assert "fs_write" in exposed
    # allowlisting one mutating tool does NOT leak the others
    assert "shell_exec" not in exposed
    assert "python_eval" not in exposed


def test_excluded_tools_reports_the_dropped_mutating_set() -> None:
    assert set(excluded_tools()) == _MUTATING
    assert set(excluded_tools(allowlist={"shell_exec"})) == {"fs_write", "python_eval"}


# --------------------------------------------------------------------------- #
# 2. aggregate server exposure — in-memory transport
# --------------------------------------------------------------------------- #


async def _listed_names(server: object) -> set[str]:
    async with create_connected_server_and_client_session(server) as session:  # type: ignore[arg-type]
        await session.initialize()
        listed = await session.list_tools()
        return {t.name for t in listed.tools}


async def test_server_exposes_readonly_excludes_mutating_by_default() -> None:
    names = await _listed_names(build_aggregate_server())
    assert _MUTATING.isdisjoint(names)
    assert {"sympy_eval", "z3_solve", "hypothesis_check", "web_search"} <= names


async def test_server_includes_mutating_only_when_allowlisted() -> None:
    names = await _listed_names(build_aggregate_server(allowlist={"fs_write"}))
    assert "fs_write" in names
    assert "shell_exec" not in names
    assert "python_eval" not in names


async def test_server_call_roundtrip_and_schema() -> None:
    server = build_aggregate_server()
    async with create_connected_server_and_client_session(server) as session:  # type: ignore[arg-type]
        await session.initialize()
        listed = await session.list_tools()
        hc = next(t for t in listed.tools if t.name == "hypothesis_check")
        # schema is re-derived from the callable signature
        assert set(hc.inputSchema.get("required", [])) >= {"function_source", "property_body"}
        result = await session.call_tool(
            "sympy_eval",
            {"expression": "x**2 - 4", "operation": "solve", "symbol": "x"},
        )
        assert result.structuredContent is not None
        assert result.structuredContent["result"] == "[-2, 2]"


# --------------------------------------------------------------------------- #
# 3. external client — real streamable-http round-trip (in-process uvicorn)
# --------------------------------------------------------------------------- #


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    sock.close()
    return port


@pytest.fixture
def live_server() -> Iterator[str]:
    """Serve the read-only aggregate registry over streamable-http on loopback.

    Yields the ``/mcp`` URL. Binds a random loopback port; no external network.
    """
    port = _free_port()
    app = build_aggregate_server().streamable_http_app()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10.0
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    if not server.started:  # pragma: no cover - startup failure
        server.should_exit = True
        pytest.fail("uvicorn server did not start within 10s")
    try:
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)


def test_external_client_lists_tools_in_lab_tool_shape(live_server: str) -> None:
    client = ExternalMCPClient(live_server)
    tools = client.list_tools()
    names = {t.name for t in tools}
    assert "sympy_eval" in names
    assert _MUTATING.isdisjoint(names)  # server exposed read-only only
    sympy = next(t for t in tools if t.name == "sympy_eval")
    # adapted into the lab Tool shape
    assert sympy.side_effect == "external_read"
    assert sympy.capability == "external_mcp"
    assert callable(sympy.impl)
    assert sympy.parameters.get("type") == "object"


def test_external_client_call_via_adapted_impl(live_server: str) -> None:
    client = ExternalMCPClient(live_server)
    tools = client.list_tools()
    sympy = next(t for t in tools if t.name == "sympy_eval")
    out = sympy.impl(expression="2 + 2", operation="simplify")
    assert out["result"] == "4"


def test_external_client_direct_call(live_server: str) -> None:
    client = ExternalMCPClient(live_server)
    out = client.call("sympy_eval", {"expression": "x + x", "operation": "simplify", "symbol": "x"})
    assert out["result"] == "2*x"
