"""Aggregate MCP HTTP server + external MCP client — the two MCP deltas.

The lab already speaks MCP on both sides for its *own* tools:

* every tool under ``lab.agent.tools`` is a ``FastMCP`` **stdio** server
  (one subprocess per tool), and
* :mod:`lab.agent.tool_pool` is a long-lived MCP **stdio client** that drives
  those subprocesses inside the per-cell sandbox.

The build-vs-adopt scan (``docs/runbooks/nemo-agent-toolkit.md``) found exactly
two gaps versus NVIDIA's NeMo Agent Toolkit, both buildable on the ``mcp`` dep
the lab already carries — no LangChain/OTel dep tree:

(a) **Aggregate HTTP server** — one streamable-http endpoint that re-exports the
    whole :data:`lab.agent.tools.TOOL_SERVERS` registry, instead of one stdio
    subprocess per tool.
(b) **External MCP client** — a thin client so lab bodies can consume tools from
    a *third-party* MCP server (streamable-http) and slot them into the lab's
    :class:`~lab.platform.agent_runtime.Tool` shape.

Boundary note (ADR-017/022): this module lives in ``lab-platform`` — not
``lab-agent`` where ``TOOL_SERVERS`` lives — because the external client returns
``lab.platform.agent_runtime.Tool`` and ``lab-platform`` sits *above* ``lab-agent``
in the DAG (it may import ``lab-agent``; the reverse is forbidden). The server
half only needs ``TOOL_SERVERS`` + the tool modules, both importable here.

Security invariant (load-bearing — the scan's flagged risk)
-----------------------------------------------------------
An always-on HTTP endpoint publishing the registry must never become an
*un*-sandboxed path to the mutating tools (``shell_exec`` / ``fs_write`` /
``python_eval``). :func:`build_aggregate_server` therefore exposes **only** tools
whose ADR-013 ``side_effect`` is ``read`` or ``external_read`` BY DEFAULT.
Mutating tools (``write_local`` / ``irreversible``) are EXCLUDED unless the caller
opts in *by name* via ``allowlist=``. The classification is **fail-closed**: a
tool with no known side-effect class is treated as mutating and excluded.

Import-safety: no server is started and no tool module is imported at import
time — :func:`build_aggregate_server` imports tool modules lazily.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import importlib
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Collection, Mapping
from typing import TYPE_CHECKING, Any

from lab.agent.tools import TOOL_SERVERS
from lab.platform.agent_runtime import SideEffect, Tool

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# ADR-013 side-effect classification for the registry
# --------------------------------------------------------------------------- #

#: Authoritative ADR-013 ``side_effect`` per TOOL_SERVERS tool, sourced from
#: each tool module's declared class (docstring / comment in
#: ``lab.agent.tools``). Kept here as the machine-readable registry the HTTP
#: server gates on, since the tool modules declare the class only in prose.
#: A tool ABSENT from this map is treated as mutating (fail-closed) — see
#: :func:`is_readonly_tool`.
TOOL_SIDE_EFFECTS: dict[str, SideEffect] = {
    # pure computation / local read — side_effect="read"
    "fs_read": "read",
    "fs_grep": "read",
    "find_definition": "read",
    "find_references": "read",
    "kb_query": "read",
    "z3_solve": "read",
    "sympy_eval": "read",
    "prolog_query": "read",
    "stats_consult": "read",
    # external reads (network / external interpreter, no mutation) —
    # side_effect="external_read"
    "http_fetch": "external_read",
    "web_search": "external_read",
    "arxiv_search": "external_read",
    "github_search": "external_read",
    "fetch_url": "external_read",
    "quote": "external_read",
    "link_check": "external_read",
    "lean_check": "external_read",
    "hypothesis_check": "external_read",
    "pddl_solve": "external_read",
    # MUTATING — excluded from the read-only endpoint unless allowlisted by name
    "fs_write": "write_local",
    "shell_exec": "irreversible",
    "python_eval": "irreversible",
}

#: The two auto-execute classes (ADR-013 defaults; mirrors
#: ``agent_runtime.DEFAULT_ALLOWED``). These are exposed by the HTTP server
#: without an opt-in.
READONLY_SIDE_EFFECTS: frozenset[SideEffect] = frozenset({"read", "external_read"})


def is_readonly_tool(name: str) -> bool:
    """True iff ``name`` is a known read / external_read tool.

    Fail-closed: an unknown tool (not in :data:`TOOL_SIDE_EFFECTS`) returns
    ``False`` — a newly-added tool is never exposed by default until it is
    explicitly classified here.
    """
    return TOOL_SIDE_EFFECTS.get(name) in READONLY_SIDE_EFFECTS


def select_exposed_tools(
    allowlist: Collection[str] | None = None,
    *,
    tool_servers: Mapping[str, str] = TOOL_SERVERS,
) -> dict[str, str]:
    """Resolve which registry tools the HTTP server exposes.

    Read / external_read tools are always included. A mutating tool is included
    ONLY when its name appears in ``allowlist`` (the caller's explicit opt-in).
    Returns an ordered ``{tool_name: module_path}`` subset of ``tool_servers``.
    """
    allow = set(allowlist or ())
    selected: dict[str, str] = {}
    for name, module_path in tool_servers.items():
        if is_readonly_tool(name) or name in allow:
            selected[name] = module_path
    return selected


def excluded_tools(
    allowlist: Collection[str] | None = None,
    *,
    tool_servers: Mapping[str, str] = TOOL_SERVERS,
) -> list[str]:
    """Return the tool names NOT exposed under ``allowlist`` (for logging/audit)."""
    exposed = select_exposed_tools(allowlist, tool_servers=tool_servers)
    return sorted(set(tool_servers) - set(exposed))


def _tool_callable(module: Any, tool_name: str) -> Any:
    """Return the module-level callable implementing ``tool_name``.

    Every ``lab.agent.tools`` module exposes its tool as a module-level function
    named exactly ``tool_name`` — either because ``@mcp.tool()`` returns the
    decorated function unchanged (18 modules) or because the FastMCP server is
    built inside ``main()`` over that same module-level function
    (``hypothesis_check``). Re-registering that callable (rather than reaching
    into a private ``FastMCP`` tool registry) is both robust to the two module
    layouts and free of SDK-internal attributes. FastMCP re-derives the input
    schema from the callable's signature — identical to the standalone server.
    """
    fn = getattr(module, tool_name, None)
    if not callable(fn):
        raise AttributeError(
            f"{module.__name__} exposes no callable named {tool_name!r}; "
            "cannot re-export it over the aggregate server"
        )
    return fn


def build_aggregate_server(
    *,
    name: str = "lab-tools",
    allowlist: Collection[str] | None = None,
    tool_servers: Mapping[str, str] = TOOL_SERVERS,
) -> FastMCP:
    """Build one ``FastMCP`` server re-exporting the read-only registry.

    Every read / external_read tool in ``tool_servers`` is re-registered on a
    single aggregate server. Mutating tools are included only when named in
    ``allowlist`` (fail-closed default = read-only). Each tool's original
    callable + docstring are re-registered, so ``FastMCP`` re-derives the same
    input schema the standalone stdio server advertised.

    Serve the result with :func:`serve` (streamable-http) or the returned
    server's own ``run(...)``. Tool modules are imported lazily here.
    """
    from mcp.server.fastmcp import FastMCP  # local import keeps module import light

    server = FastMCP(name)
    exposed = select_exposed_tools(allowlist, tool_servers=tool_servers)
    for tool_name, module_path in exposed.items():
        module = importlib.import_module(module_path)
        fn = _tool_callable(module, tool_name)
        server.add_tool(fn, name=tool_name)
    dropped = excluded_tools(allowlist, tool_servers=tool_servers)
    logger.info(
        "mcp aggregate server built: exposed=%s excluded=%s",
        sorted(exposed),
        dropped,
    )
    return server


def serve(
    *,
    host: str = "127.0.0.1",
    port: int = 9931,
    name: str = "lab-tools",
    allowlist: Collection[str] | None = None,
) -> None:
    """Build the aggregate server and run it over streamable-http (blocking).

    Convenience entry point for ``python -m lab.platform.mcp``. Binds loopback
    by default; a mutating tool is served ONLY if named in ``allowlist``.
    """
    server = build_aggregate_server(name=name, allowlist=allowlist)
    server.settings.host = host
    server.settings.port = port
    server.run(transport="streamable-http")


# --------------------------------------------------------------------------- #
# External MCP client (streamable-http)
# --------------------------------------------------------------------------- #


def _run_sync[T](coro: Awaitable[T]) -> T:
    """Run an awaitable to completion from sync code.

    The lab's bodies / ``run_agent`` loop are synchronous, so there is normally
    no running loop and ``asyncio.run`` suffices. If a loop *is* already running
    (rare — an async caller), we hand the coroutine to a worker thread with its
    own loop rather than deadlock.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)  # type: ignore[arg-type]
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(coro)).result()  # type: ignore[arg-type]


def _parse_call_result(result: Any) -> Any:
    """Normalize an MCP ``CallToolResult`` to a lab-friendly value.

    Mirrors :meth:`lab.agent.tool_pool._PooledServer._call_locked`: prefer
    ``structuredContent`` when present, else join the text content and parse it
    as JSON when possible (raw string otherwise). Raises ``RuntimeError`` if the
    tool reported an error.
    """
    if getattr(result, "isError", False):
        text_chunks = [
            getattr(c, "text", "") for c in getattr(result, "content", []) if hasattr(c, "text")
        ]
        raise RuntimeError("; ".join(t for t in text_chunks if t) or "tool execution failed")
    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        return structured
    text_chunks = [
        getattr(c, "text", "") for c in getattr(result, "content", []) if hasattr(c, "text")
    ]
    joined = "\n".join(t for t in text_chunks if t)
    with contextlib.suppress(json.JSONDecodeError):
        return json.loads(joined)
    return joined


class ExternalMCPClient:
    """Consume tools from an EXTERNAL streamable-http MCP server.

    Symmetric to :mod:`lab.agent.tool_pool` (which drives the lab's *own* stdio
    servers) but pointed at a third-party HTTP endpoint. :meth:`list_tools`
    returns the remote tools already adapted into the lab's
    :class:`~lab.platform.agent_runtime.Tool` shape, so a body can drop them
    straight into ``run_agent(tools=...)``.

    A fresh streamable-http session is opened per operation — simple and
    robust for the MVP; a pooled long-lived session is a follow-up if call
    volume warrants it. Each adapted tool's ``side_effect`` defaults to
    ``external_read`` (a network call to an untrusted server) unless overridden.

    Import-safety: constructing the client opens no connection; the first I/O
    happens on :meth:`list_tools` / :meth:`call`.
    """

    def __init__(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        default_side_effect: SideEffect = "external_read",
        timeout_sec: float = 30.0,
    ) -> None:
        self.url = url
        self.headers = dict(headers) if headers else None
        self.default_side_effect: SideEffect = default_side_effect
        self.timeout_sec = timeout_sec

    # -- async primitives ------------------------------------------------- #

    @contextlib.asynccontextmanager
    async def _session(self) -> AsyncIterator[Any]:
        """Open an initialized streamable-http ``ClientSession`` to ``self.url``.

        Auth is carried via an ``httpx.AsyncClient`` seeded with ``self.headers``
        (the SDK's ``streamable_http_client`` takes an http client rather than a
        bare headers dict). A fresh session per call keeps the MVP simple.
        """
        import httpx
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        async with (
            httpx.AsyncClient(headers=self.headers, timeout=self.timeout_sec) as http_client,
            streamable_http_client(self.url, http_client=http_client) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            yield session

    async def _alist_tools(self) -> list[dict[str, Any]]:
        async with self._session() as session:
            listed = await session.list_tools()
            return [
                {
                    "name": t.name,
                    "description": t.description or "",
                    "inputSchema": t.inputSchema or {"type": "object", "properties": {}},
                }
                for t in listed.tools
            ]

    async def _acall(self, tool_name: str, arguments: Mapping[str, Any]) -> Any:
        async with self._session() as session:
            result = await session.call_tool(tool_name, dict(arguments))
            return _parse_call_result(result)

    # -- sync public API -------------------------------------------------- #

    def list_tool_specs(self) -> list[dict[str, Any]]:
        """Return the raw remote tool specs (``name`` / ``description`` /
        ``inputSchema``) without adapting them to :class:`Tool`."""
        return _run_sync(self._alist_tools())

    def call(self, tool_name: str, arguments: Mapping[str, Any] | None = None) -> Any:
        """Call ``tool_name`` on the remote server; return the parsed result."""
        return _run_sync(self._acall(tool_name, arguments or {}))

    def list_tools(self) -> list[Tool]:
        """List remote tools adapted into the lab's :class:`Tool` shape.

        Each returned ``Tool.impl`` is a sync callable that dispatches back to
        the remote server via :meth:`call`. ``parameters`` is the remote input
        JSON schema; ``side_effect`` is :attr:`default_side_effect`.
        """
        specs = self.list_tool_specs()
        return [self._adapt(spec) for spec in specs]

    def _adapt(self, spec: Mapping[str, Any]) -> Tool:
        tool_name = str(spec["name"])

        def impl(**kwargs: Any) -> Any:
            return self.call(tool_name, kwargs)

        impl.__name__ = tool_name
        return Tool(
            name=tool_name,
            description=str(spec.get("description", "")),
            parameters=dict(spec.get("inputSchema") or {"type": "object", "properties": {}}),
            impl=impl,
            side_effect=self.default_side_effect,
            capability="external_mcp",
        )


__all__ = [
    "READONLY_SIDE_EFFECTS",
    "TOOL_SIDE_EFFECTS",
    "ExternalMCPClient",
    "build_aggregate_server",
    "excluded_tools",
    "is_readonly_tool",
    "select_exposed_tools",
    "serve",
]


def _main() -> None:  # pragma: no cover - CLI shim
    import argparse

    parser = argparse.ArgumentParser(description="Serve the lab tool registry over MCP HTTP.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9931)
    parser.add_argument("--name", default="lab-tools")
    parser.add_argument(
        "--allow",
        action="append",
        default=[],
        metavar="TOOL",
        help="expose a MUTATING tool by name (repeatable); read-only tools are always exposed",
    )
    args = parser.parse_args()
    serve(host=args.host, port=args.port, name=args.name, allowlist=set(args.allow))


if __name__ == "__main__":  # pragma: no cover
    _main()
