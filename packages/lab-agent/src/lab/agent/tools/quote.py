"""`quote` — check that ``substring`` appears verbatim at ``url``.

Re-fetches the URL with the same SSRF guard as ``fetch_url`` and runs a
case-insensitive substring match on the extracted text. Returns
``{found, match_index, context, status}``.

This is the FastMCP-server version of ``lab.bodies.verifier.tools.quote``,
adapted for the global tool registry where there is no shared
``researcher_output`` closure to read from — instead the tool fetches
the URL fresh per call. The trade-off: an extra network call per
verification, but the tool is stateless and registry-discoverable.

Hard caps:
- 15-second timeout.
- 8000-char text scan window (same as fetch_url's extraction cap).
- Non-public hosts rejected.
"""

from __future__ import annotations

from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP

from lab.agent.tools._safe_http import safe_get

mcp: FastMCP = FastMCP("lab.quote")

MAX_TEXT_CHARS = 8000
CONTEXT_WINDOW = 80


@mcp.tool()
def quote(url: str, substring: str) -> dict[str, Any]:
    """Verify that ``substring`` appears at ``url``.

    Args:
        url: Absolute http(s) URL to verify.
        substring: Case-insensitive substring to look for. Whitespace is
            normalised (consecutive whitespace collapses to a single space)
            before matching to make the check robust to HTML reformatting.

    Returns:
        ``{found, match_index, context, status, error}``. ``found`` is
        True iff the substring appears in the page's extracted text.
        ``context`` shows a small window around the match (or empty if not
        found). ``error`` is populated only on fetch failure.
    """
    if not substring or not substring.strip():
        return {
            "found": False,
            "match_index": -1,
            "context": "",
            "status": 0,
            "error": "empty substring",
        }
    try:
        r = safe_get(url)
    except (httpx.HTTPError, ValueError, OSError) as exc:
        return {
            "found": False,
            "match_index": -1,
            "context": "",
            "status": 0,
            "error": str(exc),
        }
    text = r.text[:MAX_TEXT_CHARS]
    try:
        import trafilatura

        extracted = trafilatura.extract(r.text)
        if extracted:
            text = extracted[:MAX_TEXT_CHARS]
    except (ImportError, ValueError, TypeError):
        pass

    haystack_lower = " ".join(text.split()).lower()
    needle_lower = " ".join(substring.split()).lower()
    idx = haystack_lower.find(needle_lower)
    if idx < 0:
        return {
            "found": False,
            "match_index": -1,
            "context": "",
            "status": r.status_code,
            "error": None,
        }
    start = max(0, idx - CONTEXT_WINDOW)
    end = min(len(haystack_lower), idx + len(needle_lower) + CONTEXT_WINDOW)
    return {
        "found": True,
        "match_index": idx,
        "context": haystack_lower[start:end],
        "status": r.status_code,
        "error": None,
    }


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
