"""``find_references`` — locate a Python symbol's use sites in the working tree.

EXP-027 H4 followup ("REFUTED via H4" path): pairs with ``find_definition`` so a
tool-enabled review lens can see every use of a symbol before judging a hunk
about resource lifecycle / temporal behavior (the bug classes EXP-027 missed).

Resolution is two-phase, and the reason matters. Real reference-finding is
*position*-anchored: LSP's ``textDocument/references`` answers "what else refers
to the thing at file.py:66:14", because "references to the name ``path``" is not
a well-posed question — every scope may bind ``path`` to something different.
This tool's frozen signature takes a name, so it:

  1. resolves the name to its definition site(s) (``workspace/symbol`` semantics), then
  2. asks jedi for the references *to each resolved definition*, anchored at that
     definition's position.

Phase 2 is what makes the result sound. A name that binds nothing at project
level (a local, a parameter) resolves to zero definitions and therefore zero
references — reported with a ``note``, not silently as an empty list.

When a name resolves to several definitions (e.g. several modules each defining
``main``), references from every anchor are returned, each tagged with the
``full_name`` it belongs to, so the caller can tell them apart.

side_effect="read" per ADR-013 — in-process jedi resolution over the working
tree, no filesystem or network mutation. (If a build wires this to an external
LSP subprocess instead, reclassify to "external_read" and update the tool's
authority row.)

Registered in ``lab.agent.tools.__init__.TOOL_SERVERS``:

    "find_references": "lab.agent.tools.find_references",

Run as a FastMCP stdio server:

    python -m lab.agent.tools.find_references
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import jedi
from mcp.server.fastmcp import FastMCP

from lab.agent.tools import _jedi_nav

mcp: FastMCP = FastMCP("lab.find_references")

#: Hard ceiling on returned reference sites, regardless of ``max_results``.
_MAX_RESULTS = 200


@mcp.tool()
def find_references(
    symbol: str,
    lang: str = "python",
    root: str | None = None,
    max_results: int = 50,
) -> dict[str, Any]:
    """Locate the use site(s) of ``symbol`` in the working tree.

    Args:
        symbol: dotted or bare name to resolve (e.g. ``"run_agent"``). A dotted
            path is resolved, not stripped: ``"wrong.path.run_agent"`` returns
            nothing.
        lang: source language; ``"python"`` today.
        root: working-tree root to search; defaults to the process cwd.
        max_results: cap on returned sites (hard ceiling 200).

    Returns:
        ``{error, symbol, references, resolved_to, truncated, note}`` where
        ``references`` is a list of ``{path, line, column, snippet, full_name}``
        and ``resolved_to`` lists the dotted definition(s) the name bound to.
        A symbol with no project-level binding returns ``error=None`` with an
        empty list and a ``note`` (absence is not an error); on a resolver
        failure the top-level ``error`` string is set and ``references`` is
        ``[]``. When more than ``max_results`` (or the hard ceiling) sites
        exist, the list is truncated and ``truncated`` is ``True``.
    """
    error, target_root, query, limit = _jedi_nav.validate_request(
        symbol, lang, root, max_results, _MAX_RESULTS
    )
    if error is not None or target_root is None or query is None or limit is None:
        return _empty(symbol, error=error)

    try:
        resolved = _jedi_nav.resolve(query, target_root)
    except _jedi_nav.NavError as exc:
        return _empty(symbol, error=str(exc))

    if not resolved:
        return _empty(symbol, note=_no_match_note(query))

    references: list[dict[str, Any]] = []
    seen: set[tuple[str, int, int]] = set()
    resolved_to: list[str] = []

    for project, name in resolved:
        full_name = _jedi_nav.full_name_of(name)
        if full_name and full_name not in resolved_to:
            resolved_to.append(full_name)
        for ref in _references_for(project, name):
            if _jedi_nav.is_excluded(ref.module_path):
                continue
            path = _jedi_nav.relative_path(ref.module_path, target_root)
            if path is None or not ref.line:
                continue
            line = int(ref.line)
            column = _jedi_nav.column_of(ref)
            key = (path, line, column)
            if key in seen:
                continue
            seen.add(key)
            references.append(
                {
                    "path": path,
                    "line": line,
                    "column": column,
                    "snippet": _jedi_nav.snippet_at(ref.module_path, line),
                    "full_name": full_name,
                }
            )

    references.sort(key=lambda item: (item["path"], item["line"], item["column"]))
    truncated = len(references) > limit
    return {
        "error": None,
        "symbol": symbol,
        "references": references[:limit],
        "resolved_to": resolved_to,
        "truncated": truncated,
        "note": None,
    }


def _references_for(project: jedi.Project, name: Any) -> list[Any]:
    """Return project-scoped references anchored at ``name``'s definition site."""
    if not name.module_path or not name.line:
        return []
    try:
        script = jedi.Script(path=str(Path(str(name.module_path))), project=project)
        return list(
            script.get_references(
                line=int(name.line),
                column=_jedi_nav.column_of(name),
                scope="project",
            )
        )
    except Exception:
        # jedi raises a wide, unstable set; one unresolvable anchor must not
        # fail the whole query.
        return []


def _empty(
    symbol: str,
    *,
    error: str | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    return {
        "error": error,
        "symbol": symbol,
        "references": [],
        "resolved_to": [],
        "truncated": False,
        "note": note,
    }


def _no_match_note(query: str) -> str:
    return (
        f"{query!r} did not resolve to a project-level Python symbol, so it has no "
        "references to find. It may be a local variable, parameter, or attribute "
        "(which are scoped per-function and have no project-wide identity), a name "
        "from a third-party dependency, or misspelled. Use fs_grep for textual search."
    )


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
