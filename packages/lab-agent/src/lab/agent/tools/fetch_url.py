"""`fetch_url` — SSRF-guarded public-URL fetcher.

Fetches a public URL (follows redirects), returns status + extracted text
(trafilatura best-effort, 8000-char cap). Mirrors
`lab.bodies.scout.tools.fetch_url` but runs as a FastMCP stdio server so
it can be registered in `TOOL_SERVERS` for the react scaffold.

Hard caps:
- 15-second timeout (cannot be raised by the caller).
- 8000-char text cap.
- Non-public hosts (loopback / private / link-local) are rejected.
"""

from __future__ import annotations

from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP

from lab.agent.tools._safe_http import safe_get

mcp: FastMCP = FastMCP("lab.fetch_url")

MAX_TEXT_CHARS = 8000


@mcp.tool()
def fetch_url(url: str) -> dict[str, Any]:
    """Fetch a public URL (SSRF-guarded, follows redirects).

    Args:
        url: Absolute http(s) URL. Non-public hosts are rejected.

    Returns:
        ``{status, text, error}``. On network error or SSRF refusal,
        ``status=0`` and ``error`` is populated. ``text`` is trafilatura
        extraction if available, raw HTML otherwise, capped at 8000
        chars.
    """
    try:
        r = safe_get(url)
    except (httpx.HTTPError, ValueError, OSError) as exc:
        return {"status": 0, "error": str(exc), "text": ""}
    text = r.text[:MAX_TEXT_CHARS]
    try:
        import trafilatura

        extracted = trafilatura.extract(r.text)
        if extracted:
            text = extracted[:MAX_TEXT_CHARS]
    except (ImportError, ValueError, TypeError):
        pass
    return {"status": r.status_code, "text": text, "error": None}


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
