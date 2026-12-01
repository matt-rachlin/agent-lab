"""Shared jedi-backed resolution for the code-navigation tools.

``find_definition`` and ``find_references`` both need the same first step:
turn a *name* into resolved definition site(s). This module owns that step so
the two tools cannot drift apart.

Why jedi rather than ``ast`` name-matching: a bare ``ast`` walk compares
identifier strings, so ``find_references("path")`` returned every unrelated
local named ``path`` (52 of them across one package), and ``rglob("*.py")``
descended into ``.venv`` and reported ``pandas``' test suite as a definition
site. jedi resolves scope and imports, so a name is answered against the
project's real namespace.

jedi is not sufficient on its own, and neither of its gaps is obvious:

  - Searching from a repository root, it treats *every* directory as a package,
    so it will report ``.venv-diffusion/.../redis/commands/json/path.py`` as a
    definition of ``path``. Hence :func:`is_excluded`.
  - A ``Project`` resolves imports against its own path, so one pointed at a
    workspace root finds nothing at all under a ``src`` layout — silently, as a
    "not found" rather than an error. Hence :func:`source_roots`.

Why not an external language server: an LSP subprocess would make these tools
``side_effect="external_read"`` under ADR-013 and require the authority row to
change. jedi runs in-process, so ``side_effect="read"`` stays accurate.
"""

from __future__ import annotations

import itertools
from pathlib import Path
from typing import Any

import jedi

#: jedi's ``Name.type`` vocabulary mapped onto the tools' published ``kind``.
_KIND_BY_JEDI_TYPE = {
    "class": "class",
    "function": "function",
    "module": "module",
    "instance": "variable",
    "statement": "variable",
    "param": "variable",
    "property": "variable",
}

#: Ceiling on jedi hits pulled from the search generator before capping.
_SEARCH_SCAN_LIMIT = 200

#: Directory names that are never the user's source, matched per path segment.
#: Searching from a repository root, jedi treats every directory as a package
#: and will happily report
#: ``.venv-diffusion/lib/python3.12/site-packages/redis/commands/json/path.py``
#: as a definition of ``path``. Excluding these is explicit, not incidental.
_EXCLUDED_DIRS = frozenset(
    {
        "site-packages",
        "dist-packages",
        "node_modules",
        "__pycache__",
        ".git",
        ".tox",
        ".nox",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".hypothesis",
        "build",
        "dist",
    }
)


def is_excluded(module_path: Any) -> bool:
    """True when ``module_path`` lives in vendored or generated territory.

    Matches ``.venv``/``venv`` prefixes too, so sibling environments like
    ``.venv-interp`` and ``.venv-diffusion`` are covered.
    """
    if not module_path:
        return True
    for part in Path(str(module_path)).parts:
        if part in _EXCLUDED_DIRS:
            return True
        if part == "venv" or part.startswith(".venv"):
            return True
    return False


class NavError(Exception):
    """A resolver failure that should surface as the tool's ``error`` field."""


def validate_request(
    symbol: str,
    lang: str,
    root: str | None,
    max_results: int,
    hard_ceiling: int,
) -> tuple[str | None, Path | None, str | None, int | None]:
    """Validate the frozen ``(symbol, lang, root, max_results)`` tool signature.

    Returns ``(error, target_root, symbol, limit)``; ``error`` is non-None only
    when the request is malformed.
    """
    if not isinstance(symbol, str) or not symbol.strip():
        return "symbol must be a non-empty string", None, None, None
    if lang.lower() != "python":
        return f"unsupported language: {lang!r}", None, None, None
    if not isinstance(max_results, int) or isinstance(max_results, bool) or max_results <= 0:
        return "max_results must be a positive integer", None, None, None
    target_root = Path.cwd() if root is None else Path(root).expanduser()
    try:
        target_root = target_root.resolve()
    except OSError as exc:
        return f"invalid root {root!r}: {exc}", None, None, None
    if not target_root.is_dir():
        return f"root is not a directory: {target_root}", None, None, None
    query = symbol.strip().rstrip(".")
    if not query:
        return "symbol must contain a name", None, None, None
    return None, target_root, query, min(max_results, hard_ceiling)


def source_roots(target_root: Path) -> list[Path]:
    """Return the directories jedi should treat as import roots under ``target_root``.

    A ``jedi.Project`` resolves imports against its own path, so pointing one at a
    repository root whose code lives in ``src`` layouts finds nothing: a bare
    ``search("ExpRun")`` at ``/data/lab/code`` returns 0 hits even though the class
    exists, because ``lab.*`` lives under ``packages/lab-*/src`` (PEP 420 namespace
    packages, no ``src/lab/__init__.py``). Wrong-root failure is silent — jedi
    reports "not found" rather than erroring — so discover the roots instead.

    ``target_root`` itself is always searched last, to catch top-level modules
    (``scripts/``, ``tests/``) that no ``src`` dir covers.
    """
    roots: list[Path] = []
    if (target_root / "src").is_dir():
        roots.append(target_root / "src")
    roots.extend(sorted(p for p in target_root.glob("packages/*/src") if p.is_dir()))
    roots.append(target_root)
    return roots


def resolve(query: str, target_root: Path) -> list[tuple[jedi.Project, Any]]:
    """Resolve ``query`` to project definition site(s), paired with their project.

    ``query`` may be bare (``"ExpRun"``) or dotted
    (``"lab.platform.exp_persistence.ExpRun"``). Unlike name matching, a dotted
    path that does not exist resolves to nothing even when its leaf does.

    Each hit is returned with the ``jedi.Project`` that found it, because
    ``find_references`` must anchor a ``Script`` in the same project to resolve
    the definition's use sites.

    Raises:
        NavError: every candidate source root failed to search.
    """
    found: list[tuple[jedi.Project, Any]] = []
    seen: set[tuple[str, int, int]] = set()
    failures: list[str] = []

    for root in source_roots(target_root):
        project = jedi.Project(str(root))
        try:
            names = list(itertools.islice(project.search(query), _SEARCH_SCAN_LIMIT))
        except Exception as exc:
            failures.append(f"{root}: {exc}")
            continue
        for name in names:
            if not name.module_path or not name.line or is_excluded(name.module_path):
                continue
            key = (str(name.module_path), int(name.line), column_of(name))
            if key in seen:
                continue
            seen.add(key)
            found.append((project, name))

    if failures and not found and len(failures) == len(source_roots(target_root)):
        raise NavError(
            f"failed to resolve {query!r} under {target_root}: {'; '.join(failures[:3])}"
        )
    return found


def kind_of(name: Any) -> str:
    """Map a jedi ``Name`` onto the published ``kind`` vocabulary."""
    jedi_type = name.type
    if jedi_type == "function" and _is_method(name):
        return "method"
    return _KIND_BY_JEDI_TYPE.get(jedi_type, "variable")


def _is_method(name: Any) -> bool:
    try:
        parent = name.parent()
    except Exception:
        return False
    return parent is not None and parent.type == "class"


def relative_path(module_path: Any, target_root: Path) -> str | None:
    """Render ``module_path`` relative to ``target_root``, or None if unusable."""
    if not module_path:
        return None
    path = Path(str(module_path))
    try:
        return path.relative_to(target_root).as_posix()
    except ValueError:
        # jedi followed an import outside the project root; report the absolute
        # path rather than dropping a real site.
        return path.as_posix()


def snippet_at(module_path: Any, line: int) -> str:
    """Return the stripped source line at ``line``, or '' if unreadable."""
    if not module_path or line < 1:
        return ""
    try:
        with Path(str(module_path)).open(encoding="utf-8") as handle:
            for index, text in enumerate(handle, start=1):
                if index == line:
                    return text.strip()
    except (OSError, UnicodeError):
        return ""
    return ""


def full_name_of(name: Any) -> str | None:
    """Return jedi's dotted ``full_name``, or None when it cannot be computed."""
    try:
        full_name = name.full_name
    except Exception:
        return None
    return str(full_name) if full_name else None


def column_of(name: Any) -> int:
    """Return ``name``'s 0-based column.

    jedi leaves ``column`` unset on some synthetic names; a missing column would
    otherwise poison the ``(path, line, column)`` dedup key with ``None``.
    """
    column = getattr(name, "column", None)
    return int(column) if isinstance(column, int) else 0
