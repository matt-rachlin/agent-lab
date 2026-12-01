"""`web_search` — SearXNG-backed general web search.

Talks to the lab-local SearXNG service (trusted loopback) over its JSON
API. Default endpoint is ``http://localhost:8888`` (override via
``LAB_SEARXNG_URL``). Returns a list of ``{title, url, content}`` items
capped at the requested ``max_results``.

This is the FastMCP-server version of
``lab.bodies.scout.tools.web_search`` so the react scaffold can discover
it via ``TOOL_SERVERS``.
"""

from __future__ import annotations

import os
from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP

from lab.agent.tools._safe_http import USER_AGENT

mcp: FastMCP = FastMCP("lab.web_search")

SEARXNG_URL = os.environ.get("LAB_SEARXNG_URL", "http://localhost:8888").rstrip("/")
CATEGORIES = ("general", "science", "it", "news")


@mcp.tool()
def web_search(
    query: str, max_results: int = 6, categories: str = "general"
) -> list[dict[str, Any]]:
    """Search the web via SearXNG.

    Args:
        query: Search query string.
        max_results: Maximum number of results (capped at 20).
        categories: One of ``general``, ``science``, ``it``, ``news``.
            Falls back to ``general`` on unknown.

    Returns:
        List of ``{title, url, content}`` dicts. The ``content`` field is
        a snippet capped at 400 chars. On HTTP / JSON failure returns a
        single-item list ``[{error: <msg>}]``.
    """
    if categories not in CATEGORIES:
        categories = "general"
    capped = max(1, min(int(max_results), 20))
    try:
        r = httpx.get(
            f"{SEARXNG_URL}/search",
            params={"q": query, "format": "json", "categories": categories},
            headers={"User-Agent": USER_AGENT},
            timeout=20.0,
        )
        r.raise_for_status()
        data = r.json()
    except (httpx.HTTPError, ValueError) as exc:
        return [{"error": str(exc)}]
    out: list[dict[str, Any]] = []
    for item in data.get("results", [])[:capped]:
        out.append(
            {
                "title": str(item.get("title") or "")[:200],
                "url": str(item.get("url") or ""),
                "content": str(item.get("content") or "")[:400],
            }
        )
    return out


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
