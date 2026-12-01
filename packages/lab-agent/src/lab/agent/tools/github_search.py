"""`github_search` — search GitHub repositories via the ``gh`` CLI.

Shells out to ``gh search repos`` with a fixed-arg subprocess. Requires
``gh`` on PATH inside the sandbox; the sandbox image bundles it.

This is the FastMCP-server version of
``lab.bodies.scout.tools.github_search`` so the react scaffold can
discover it via ``TOOL_SERVERS``.
"""

from __future__ import annotations

import json
import subprocess
from typing import Any

from mcp.server.fastmcp import FastMCP

mcp: FastMCP = FastMCP("lab.github_search")


@mcp.tool()
def github_search(query: str, max_results: int = 5) -> list[dict[str, Any]]:
    """Search GitHub repos.

    Args:
        query: Free-form search query passed verbatim to ``gh search repos``.
        max_results: Maximum number of repos (capped at 20).

    Returns:
        List of ``{fullName, url, description}`` dicts (the JSON shape ``gh``
        produces). On subprocess / parse failure returns ``[{error: <msg>}]``.
    """
    capped = max(1, min(int(max_results), 20))
    try:
        proc = subprocess.run(
            [
                "gh",
                "search",
                "repos",
                "--json",
                "fullName,url,description",
                "--limit",
                str(capped),
                "--",
                query,
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return [{"error": str(exc)}]
    if proc.returncode != 0:
        return [{"error": (proc.stderr or "").strip()[:200]}]
    try:
        result: list[dict[str, Any]] = json.loads(proc.stdout or "[]")
    except json.JSONDecodeError as exc:
        return [{"error": f"json parse failed: {exc}"}]
    return result


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
