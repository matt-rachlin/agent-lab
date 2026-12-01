"""`arxiv_search` — search arXiv via its query API.

Hits the public ``export.arxiv.org/api/query`` endpoint, parses the Atom
feed with a small regex (no XML dep in the sandbox), returns a list of
``{title, url, summary}`` entries.

This is the FastMCP-server version of
``lab.bodies.scout.tools.arxiv_search`` so the react scaffold can discover
it via ``TOOL_SERVERS``.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote as urlquote

import httpx
from mcp.server.fastmcp import FastMCP

from lab.agent.tools._safe_http import safe_get

mcp: FastMCP = FastMCP("lab.arxiv_search")


@mcp.tool()
def arxiv_search(query: str, max_results: int = 5) -> list[dict[str, Any]]:
    """Search arXiv for papers.

    Args:
        query: Free-form search query (joined into ``all:`` field).
        max_results: Maximum number of papers (capped at 20).

    Returns:
        List of ``{title, url, summary}`` dicts. ``summary`` is capped at
        400 chars. On HTTP failure returns ``[{error: <msg>}]``.
    """
    capped = max(1, min(int(max_results), 20))
    url = (
        "http://export.arxiv.org/api/query?search_query=all:"
        + urlquote(query)
        + f"&start=0&max_results={capped}"
    )
    try:
        r = safe_get(url, timeout=20)
    except (httpx.HTTPError, ValueError, OSError) as exc:
        return [{"error": str(exc)}]
    out: list[dict[str, Any]] = []
    for m in re.finditer(r"<entry>(.*?)</entry>", r.text, re.DOTALL):
        e = m.group(1)

        def _g(tag: str, blk: str = e) -> str:
            mm = re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", blk, re.DOTALL)
            return re.sub(r"\s+", " ", mm.group(1)).strip() if mm else ""

        out.append({"title": _g("title"), "url": _g("id"), "summary": _g("summary")[:400]})
        if len(out) >= capped:
            break
    return out


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
