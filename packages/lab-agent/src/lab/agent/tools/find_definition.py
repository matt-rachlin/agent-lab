"""``find_definition`` — resolve a Python symbol to its definition site(s).

EXP-027 H4 followup ("REFUTED via H4" path): the reviewer misses defects that
need reasoning across the diff about resource lifecycle / temporal behavior.
Adding ``find_definition`` / ``find_references`` lets a tool-enabled review lens
resolve a symbol to its definition and uses before judging a hunk.

Resolution is jedi-backed (scope- and import-aware), which is what makes the
answer trustworthy: a query is resolved against the project's real namespace
rather than compared as a string. A dotted query that does not exist resolves
to nothing even when its leaf name does.

This is ``workspace/symbol`` semantics: a *name* is a well-posed query for
"where is this defined". Note the asymmetry with ``find_references`` — see that
module's docstring.

side_effect="read" per ADR-013 — in-process jedi resolution over the working
tree, no filesystem or network mutation. (If a build wires this to an external
LSP subprocess instead, reclassify to "external_read" and update the tool's
authority row.)

Registered in ``lab.agent.tools.__init__.TOOL_SERVERS``:

    "find_definition": "lab.agent.tools.find_definition",

Run as a FastMCP stdio server:

    python -m lab.agent.tools.find_definition
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from lab.agent.tools import _jedi_nav

mcp: FastMCP = FastMCP("lab.find_definition")

#: Hard ceiling on returned definition sites, regardless of ``max_results``.
_MAX_RESULTS = 50


@mcp.tool()
def find_definition(
    symbol: str,
    lang: str = "python",
    root: str | None = None,
    max_results: int = 20,
) -> dict[str, Any]:
    """Locate the definition site(s) of ``symbol`` in the working tree.

    Args:
        symbol: dotted or bare name to resolve (e.g. ``"ExpRun"`` or
            ``"lab.platform.exp_persistence.ExpRun"``). A dotted path is
            resolved, not stripped: ``"wrong.path.ExpRun"`` returns nothing.
        lang: source language; ``"python"`` today.
        root: working-tree root to search; defaults to the process cwd.
        max_results: cap on returned sites (hard ceiling 50).

    Returns:
        ``{error, symbol, definitions, truncated, note}`` where ``definitions``
        is a list of ``{path, line, column, kind, snippet, full_name}`` and
        ``kind`` is one of ``"function" | "class" | "method" | "variable" |
        "module"``. ``full_name`` is the dotted path that disambiguates
        same-named symbols (e.g. two modules each defining ``main``). A symbol
        that resolves to nothing returns ``error=None`` with an empty list
        (absence is not an error) and a ``note`` naming the likely reason; on a
        resolver failure the top-level ``error`` string is set and
        ``definitions`` is ``[]``.
    """
    error, target_root, query, limit = _jedi_nav.validate_request(
        symbol, lang, root, max_results, _MAX_RESULTS
    )
    if error is not None or target_root is None or query is None or limit is None:
        return {
            "error": error,
            "symbol": symbol,
            "definitions": [],
            "truncated": False,
            "note": None,
        }

    try:
        resolved = _jedi_nav.resolve(query, target_root)
    except _jedi_nav.NavError as exc:
        return {
            "error": str(exc),
            "symbol": symbol,
            "definitions": [],
            "truncated": False,
            "note": None,
        }

    definitions: list[dict[str, Any]] = []
    for _, name in resolved:
        path = _jedi_nav.relative_path(name.module_path, target_root)
        if path is None or not name.line:
            continue
        line = int(name.line)
        definitions.append(
            {
                "path": path,
                "line": line,
                "column": _jedi_nav.column_of(name),
                "kind": _jedi_nav.kind_of(name),
                "snippet": _jedi_nav.snippet_at(name.module_path, line),
                "full_name": _jedi_nav.full_name_of(name),
            }
        )

    truncated = len(definitions) > limit
    return {
        "error": None,
        "symbol": symbol,
        "definitions": definitions[:limit],
        "truncated": truncated,
        "note": None if definitions else _no_match_note(query),
    }


def _no_match_note(query: str) -> str:
    return (
        f"{query!r} did not resolve to a project-level Python symbol. It may be a "
        "local variable, parameter, or attribute (which have no single definition "
        "site), a name from a third-party dependency, or misspelled. Use fs_grep "
        "for textual search."
    )


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
