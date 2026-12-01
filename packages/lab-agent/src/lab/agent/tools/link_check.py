"""`link_check` — verify a URL is alive (HEAD request, falls back to GET).

Returns ``{status, alive, final_url, error}``. Never raises — all errors are
captured in the ``error`` field with ``alive=False``.

Hard caps:
- 5-second timeout.
- Non-public hosts rejected.
- Follows redirects to capture the final URL.
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from lab.agent.tools._safe_http import safe_head

mcp: FastMCP = FastMCP("lab.link_check")


@mcp.tool()
def link_check(url: str) -> dict[str, Any]:
    """Probe `url` for liveness.

    Args:
        url: Absolute http(s) URL.

    Returns:
        ``{status, alive, final_url, error}``. ``alive`` is True iff the
        final status code is 200-399 (redirect chain followed). On SSRF
        refusal or network error, ``alive=False`` and ``error`` is set.
    """
    return safe_head(url)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
