"""Lightweight repo map — file inventory + Python top-level symbol index.

Built for the `lab.bodies.coder` body so the agent can ask "what symbols
exist?" / "where is `verify` defined?" without grep-and-pray. Intentionally
small surface:

- :class:`RepoMap` — frozen dataclass returned by :func:`build_repo_map`.
- :class:`FileEntry` — one row per file (path/lines/lang/mtime/weight).
- :class:`Symbol` — one row per indexed symbol (name/kind/file/line).
- :func:`build_repo_map` — walk a root with include/exclude globs, ast-parse
  Python files for top-level functions/classes.
- :func:`search_symbols` — substring + fuzzy lookup over the symbol index,
  optionally re-ranked by PageRank weight.
- :func:`signature_headers` — per-file signature-preserving headers (top-level
  ``class Foo:`` / ``def bar(x) -> y:`` lines, no bodies) capped at N lines.

Non-Python files get :class:`FileEntry` only — no treesitter dependency at
this stage (ADR-022 dep-order: lab-platform must stay light). When
``use_pagerank=True``, we build a Python-only symbol-reference graph via
``ast`` (call/attribute targets that match a known top-level symbol elsewhere
in the repo) and run a hand-rolled PageRank over it. networkx is not a
dependency.
"""

from __future__ import annotations

import ast
import difflib
import fnmatch
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path

#: Map of file suffix → coarse language label. Conservative; unknown suffixes
#: are recorded as ``"unknown"`` rather than guessed.
_LANG_BY_SUFFIX: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".rs": "rust",
    ".go": "go",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".md": "markdown",
    ".rst": "rst",
    ".toml": "toml",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".json": "json",
    ".sh": "bash",
    ".bash": "bash",
    ".sql": "sql",
    ".html": "html",
    ".css": "css",
}

#: Directories we always skip when walking — caches, VCS, build artefacts.
#: Keeps `build_repo_map` cheap on large monorepos.
_SKIP_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        "dist",
        "build",
        ".eggs",
        "target",
        ".idea",
        ".vscode",
        ".direnv",
    }
)

#: Default cap on signature-header lines per file in :func:`signature_headers`.
_DEFAULT_HEADER_LINES: int = 20


@dataclass(frozen=True)
class FileEntry:
    """One indexed file. ``path`` is relative to the map root.

    ``weight`` is the file's PageRank score when ``use_pagerank=True`` was
    passed to :func:`build_repo_map`; otherwise it stays at the default
    ``1.0`` so existing callers see no behavioural change.
    """

    path: str
    lines: int
    lang: str
    mtime: float
    weight: float = 1.0

    def __repr__(self) -> str:  # short — these print a lot under -v
        return f"FileEntry({self.path!r}, {self.lines} lines, lang={self.lang})"


@dataclass(frozen=True)
class Symbol:
    """One top-level symbol the map could resolve (Python ast for now)."""

    name: str
    kind: str  # "function" | "class" | "module"
    file: str
    line: int


@dataclass(frozen=True)
class RepoMap:
    """Result of :func:`build_repo_map`.

    ``symbols`` is keyed by symbol name → list of :class:`Symbol` (a name can
    appear in multiple files). Iterate ``symbols.values()`` to fan over every
    indexed symbol; use :func:`search_symbols` for fuzzy lookup.
    """

    root: Path
    files: list[FileEntry] = field(default_factory=list)
    symbols: dict[str, list[Symbol]] = field(default_factory=dict)


def _lang_of(path: Path) -> str:
    return _LANG_BY_SUFFIX.get(path.suffix.lower(), "unknown")


def _matches_any(rel: str, patterns: list[str]) -> bool:
    """fnmatch ``rel`` against any of ``patterns``. We test the full relative
    path AND the basename, so a glob like ``"*.py"`` works without forcing
    callers to write ``"**/*.py"``."""
    name = rel.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatch(rel, p) or fnmatch.fnmatch(name, p) for p in patterns)


def _ast_symbols(file_rel: str, source: str) -> list[Symbol]:
    """Top-level defs/classes from ``source``. Silent on syntax errors —
    one broken file shouldn't poison the whole map."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []
    out: list[Symbol] = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            out.append(Symbol(name=node.name, kind="function", file=file_rel, line=node.lineno))
        elif isinstance(node, ast.ClassDef):
            out.append(Symbol(name=node.name, kind="class", file=file_rel, line=node.lineno))
    return out


@dataclass(frozen=True)
class _FileRefs:
    """References extracted from one file's source.

    ``names`` is the bag of plain identifiers referenced (call targets,
    attribute roots, attr names). ``from_imports`` is a list of
    ``(module, [imported names])`` pairs from ``from <module> import …``,
    which lets the graph builder prefer the file whose module name matches
    when several files define the same symbol.
    """

    names: set[str]
    from_imports: list[tuple[str, list[str]]]
    plain_imports: list[str]


def _ast_references(source: str) -> _FileRefs:
    """References from ``source``.

    Captures call targets (``foo()``, ``Foo()``), attribute roots (``foo.bar``
    → ``foo``), bare attribute names, ``from … import name`` (with the source
    module retained), and plain ``import x``. Intentionally coarse: we don't
    resolve scopes, we just collect names the file "uses" so we can edge them
    against names other files "define".
    """
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return _FileRefs(names=set(), from_imports=[], plain_imports=[])
    names: set[str] = set()
    from_imports: list[tuple[str, list[str]]] = []
    plain_imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Name):
                names.add(f.id)
            elif isinstance(f, ast.Attribute):
                names.add(f.attr)
                # Also catch the root (e.g. `synthesizer.synthesize` → both).
                root = f.value
                while isinstance(root, ast.Attribute):
                    root = root.value
                if isinstance(root, ast.Name):
                    names.add(root.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.ImportFrom):
            module = (node.module or "").split(".")[-1]
            imported = [a.asname or a.name.split(".")[-1] for a in node.names]
            for n in imported:
                names.add(n)
            if module:
                from_imports.append((module, imported))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.asname or alias.name.split(".")[0])
                plain_imports.append(alias.name.split(".")[-1])
    return _FileRefs(names=names, from_imports=from_imports, plain_imports=plain_imports)


def _ast_signature_lines(source: str, *, max_lines: int) -> list[str]:
    """Top-level signature lines for ``source`` — no bodies.

    Returns lines like ``class Foo(Bar):`` and ``def bar(x: int) -> str:``,
    plus one level of nesting inside classes (``    def method(self): ...``).
    Capped at ``max_lines``. Decorators are included to keep ``@dataclass``
    etc. visible. Defaults preserved with their literal source slice.
    """
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []
    out: list[str] = []
    src_lines = source.splitlines()

    def _sig_for(
        node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef,
        indent: str = "",
    ) -> list[str]:
        lines: list[str] = []
        # Decorators above the def — preserve verbatim from source.
        for dec in node.decorator_list:
            dec_line = src_lines[dec.lineno - 1] if 0 < dec.lineno <= len(src_lines) else ""
            lines.append(dec_line)
        # The signature itself: from node.lineno through whichever earlier of
        # (line before first body statement) or (line where the def `:` lives).
        # For one-liners like ``def f(): pass`` the body lineno equals the def
        # lineno, so we keep just the def line itself and strip the inline body.
        start = node.lineno
        if node.body:
            body_start = node.body[0].lineno
            header_end = max(start, body_start - 1) if body_start > start else start
        else:
            header_end = start
        for ln in range(start, header_end + 1):
            if 0 < ln <= len(src_lines):
                src = src_lines[ln - 1]
                if ln == start and node.body and node.body[0].lineno == start:
                    # Inline body on the def line: keep up through the colon.
                    idx = src.find(":")
                    if idx != -1:
                        src = src[: idx + 1]
                lines.append(src)
        return lines

    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            out.extend(_sig_for(node))
        elif isinstance(node, ast.ClassDef):
            out.extend(_sig_for(node))
            # One level of nesting: methods on the class.
            for child in node.body:
                if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                    out.extend(_sig_for(child))
        if len(out) >= max_lines:
            break
    return out[:max_lines]


def _pagerank(
    nodes: list[str],
    edges: dict[str, set[str]],
    *,
    damping: float = 0.85,
    max_iter: int = 50,
    tol: float = 1.0e-6,
) -> dict[str, float]:
    """Plain-old PageRank over a directed graph.

    ``edges[a]`` is the set of nodes ``a`` links *to* (an edge from a→b means
    "file a references a symbol defined in file b"). Result is a dict
    ``node → score`` summing to ~1.0.
    """
    n = len(nodes)
    if n == 0:
        return {}
    base = 1.0 / n
    rank: dict[str, float] = dict.fromkeys(nodes, base)
    # Pre-compute out-degree and a reverse adjacency for the iteration.
    out_deg: dict[str, int] = {node: len(edges.get(node, ())) for node in nodes}
    incoming: dict[str, list[str]] = {node: [] for node in nodes}
    for src, dsts in edges.items():
        if src not in incoming:
            continue
        for dst in dsts:
            if dst in incoming:
                incoming[dst].append(src)
    teleport = (1.0 - damping) / n
    for _ in range(max_iter):
        # Dangling-node mass: nodes with no outgoing edges redistribute
        # uniformly, the standard PageRank patch.
        dangling = sum(rank[node] for node in nodes if out_deg[node] == 0)
        dangling_share = damping * dangling / n
        new_rank: dict[str, float] = {}
        delta = 0.0
        for node in nodes:
            s = teleport + dangling_share
            for src in incoming[node]:
                s += damping * rank[src] / out_deg[src]
            new_rank[node] = s
            delta += abs(s - rank[node])
        rank = new_rank
        if delta < tol:
            break
    return rank


def _build_reference_graph(
    files_text: dict[str, str],
    symbols: dict[str, list[Symbol]],
) -> tuple[list[str], dict[str, set[str]]]:
    """Build a file→file directed graph using AST symbol references.

    Edge ``a → b`` exists when file ``a`` references a name that is defined
    as a top-level symbol in file ``b`` (and ``b != a``). Self-references are
    skipped so a file isn't rewarded for using its own helpers.

    Resolution rules when a referenced name is defined in multiple files:

    1. Prefer a file whose module stem matches the import. ``from popular
       import shared`` resolves ``shared`` to ``popular.py`` even if other
       files also define ``shared``.
    2. Otherwise edge against every file that defines the name (the standard
       Aider behaviour — names are noisy, PageRank averages it out).
    """
    # name → set of files that define it as a top-level symbol
    defined_in: dict[str, set[str]] = {}
    for name, syms in symbols.items():
        for s in syms:
            defined_in.setdefault(name, set()).add(s.file)

    # Index Python files by their module stem for import resolution.
    # e.g. "pkg/sub/foo.py" → stem "foo".
    by_stem: dict[str, set[str]] = {}
    for f in files_text:
        stem = Path(f).stem
        if stem and stem != "__init__":
            by_stem.setdefault(stem, set()).add(f)

    nodes: list[str] = list(files_text.keys())
    edges: dict[str, set[str]] = {f: set() for f in nodes}
    for f, text in files_text.items():
        if not text:
            continue
        refs = _ast_references(text)
        # 1) Module-qualified resolution from `from <module> import …`.
        resolved_names: set[str] = set()
        for module, imported in refs.from_imports:
            candidates = by_stem.get(module, set())
            if candidates:
                for name in imported:
                    defs = defined_in.get(name, set())
                    targeted = defs & candidates
                    if targeted:
                        for tgt in targeted:
                            if tgt != f:
                                edges[f].add(tgt)
                        resolved_names.add(name)
        # 2) Generic name-based resolution for everything else.
        for name in refs.names:
            if name in resolved_names:
                continue
            for tgt in defined_in.get(name, ()):
                if tgt != f:
                    edges[f].add(tgt)
    return nodes, edges


def build_repo_map(
    root: Path,
    *,
    include_globs: list[str] | None = None,
    exclude_globs: list[str] | None = None,
    max_files: int = 5000,
    use_pagerank: bool = False,
) -> RepoMap:
    """Walk ``root`` and return a :class:`RepoMap`.

    Python files are ast-parsed for top-level functions/classes; everything
    else is recorded as a :class:`FileEntry` only. The walk skips well-known
    cache/build directories (see :data:`_SKIP_DIRS`).

    Args:
        root: directory to index. Must exist and be a directory.
        include_globs: if given, a file's path-relative-to-root (or basename)
            must match at least one of these. Useful to restrict the map to
            (e.g.) ``["*.py"]``.
        exclude_globs: if given, a file matching any of these is dropped
            after the include filter.
        max_files: hard cap on indexed files. The walk stops early once hit.
        use_pagerank: when ``True``, build a Python symbol-reference graph
            and assign each :class:`FileEntry` a ``weight`` equal to its
            PageRank score (normalised so the max non-zero score is ``1.0``;
            files with no graph signal stay at ``1.0`` rather than ``0`` so
            ranking degrades gracefully on tiny maps). Default off — existing
            callers see ``weight == 1.0`` for every file.
    """
    root = root.resolve()
    if not root.is_dir():
        raise ValueError(f"repo_map root {root} is not a directory")

    files: list[FileEntry] = []
    symbols: dict[str, list[Symbol]] = {}
    # When PageRank is requested we keep file text around to extract refs.
    files_text: dict[str, str] = {}

    for current, dirnames, filenames in _safe_walk(root):
        # Prune cache/build dirs in place so os.walk doesn't descend.
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS and not d.startswith(".")]
        dirnames.sort()
        for fn in sorted(filenames):
            if fn.startswith("."):
                continue
            abs_path = current / fn
            try:
                rel = str(abs_path.relative_to(root))
            except ValueError:
                continue
            if include_globs and not _matches_any(rel, include_globs):
                continue
            if exclude_globs and _matches_any(rel, exclude_globs):
                continue
            try:
                stat = abs_path.stat()
            except OSError:
                continue
            try:
                text = abs_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            lines = text.count("\n") + (1 if text and not text.endswith("\n") else 0)
            lang = _lang_of(abs_path)
            files.append(FileEntry(path=rel, lines=lines, lang=lang, mtime=stat.st_mtime))
            if lang == "python" and text:
                for sym in _ast_symbols(rel, text):
                    symbols.setdefault(sym.name, []).append(sym)
                if use_pagerank:
                    files_text[rel] = text
            if len(files) >= max_files:
                return _finalize(root, files, symbols, files_text, use_pagerank)
    return _finalize(root, files, symbols, files_text, use_pagerank)


def _finalize(
    root: Path,
    files: list[FileEntry],
    symbols: dict[str, list[Symbol]],
    files_text: dict[str, str],
    use_pagerank: bool,
) -> RepoMap:
    """Common tail of :func:`build_repo_map` — optionally apply PageRank
    weights to the :class:`FileEntry` list before sealing the result."""
    if not use_pagerank or not files_text:
        return RepoMap(root=root, files=files, symbols=symbols)
    nodes, edges = _build_reference_graph(files_text, symbols)
    ranks = _pagerank(nodes, edges)
    # Normalise: max score → 1.0 so weights are comparable across maps and
    # the substring path's "1.0" baseline still makes sense. Files outside
    # the Python graph keep weight 1.0 so non-Python entries aren't punished.
    max_r = max(ranks.values(), default=0.0)
    weighted: list[FileEntry] = []
    for fe in files:
        r = ranks.get(fe.path)
        if r is None or max_r <= 0:
            weighted.append(fe)
        else:
            weighted.append(replace(fe, weight=r / max_r))
    return RepoMap(root=root, files=weighted, symbols=symbols)


def _safe_walk(root: Path) -> Iterator[tuple[Path, list[str], list[str]]]:
    """``os.walk`` wrapper that yields :class:`Path` for the current dir
    instead of the str ``os.walk`` returns. Pure ergonomics."""
    import os

    for current_str, dirnames, filenames in os.walk(root):
        yield Path(current_str), dirnames, filenames


def search_symbols(
    repo_map: RepoMap,
    query: str,
    *,
    limit: int = 20,
    use_pagerank: bool = False,
) -> list[Symbol]:
    """Find symbols matching ``query``.

    Ranking:
        1. exact name match (case-sensitive)
        2. exact name match (case-insensitive)
        3. substring match (case-insensitive)
        4. ``difflib.get_close_matches`` fuzzy match

    Within each tier the order is normally insertion order (which is walk
    order). When ``use_pagerank=True`` and the :class:`RepoMap` carries
    PageRank weights, within-tier order becomes descending by
    ``file.weight`` so symbols in "central" files surface first.

    Capped at ``limit``.
    """
    if not query:
        return []
    q = query
    q_low = q.lower()
    exact: list[Symbol] = []
    case_insensitive: list[Symbol] = []
    substring: list[Symbol] = []
    for name, syms in repo_map.symbols.items():
        name_low = name.lower()
        if name == q:
            exact.extend(syms)
        elif name_low == q_low:
            case_insensitive.extend(syms)
        elif q_low in name_low:
            substring.extend(syms)
    fuzzy: list[Symbol] = []
    if len(exact) + len(case_insensitive) + len(substring) < limit:
        # Restrict fuzzy candidates to names we have not already surfaced.
        already = {
            name for tier in (exact, case_insensitive, substring) for name in (s.name for s in tier)
        }
        candidates = [n for n in repo_map.symbols if n not in already]
        for fuzzy_name in difflib.get_close_matches(q, candidates, n=limit, cutoff=0.6):
            fuzzy.extend(repo_map.symbols[fuzzy_name])
    if use_pagerank:
        weight_by_file = {f.path: f.weight for f in repo_map.files}

        def _key(s: Symbol) -> float:
            # Negative so descending sort surfaces high-weight files first.
            return -weight_by_file.get(s.file, 1.0)

        exact.sort(key=_key)
        case_insensitive.sort(key=_key)
        substring.sort(key=_key)
        fuzzy.sort(key=_key)
    merged = exact + case_insensitive + substring + fuzzy
    return merged[:limit]


def signature_headers(
    repo_map: RepoMap,
    *,
    files: list[str] | None = None,
    max_lines: int = _DEFAULT_HEADER_LINES,
) -> dict[str, list[str]]:
    """Per-file signature headers — top-level classes/functions, no bodies.

    Args:
        repo_map: a :class:`RepoMap` from :func:`build_repo_map`.
        files: restrict to these relative paths. ``None`` means every Python
            :class:`FileEntry` in the map.
        max_lines: cap on signature lines per file. Default ``20``.

    Returns:
        Mapping ``file_path → list[str]`` (one line per element). Each list is
        ready to ``"\\n".join(...)`` into an LLM context block. Non-Python
        files are absent from the result.
    """
    wanted = set(files) if files is not None else None
    out: dict[str, list[str]] = {}
    for fe in repo_map.files:
        if fe.lang != "python":
            continue
        if wanted is not None and fe.path not in wanted:
            continue
        abs_path = repo_map.root / fe.path
        try:
            text = abs_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        sigs = _ast_signature_lines(text, max_lines=max_lines)
        if sigs:
            out[fe.path] = sigs
    return out


__all__ = [
    "FileEntry",
    "RepoMap",
    "Symbol",
    "build_repo_map",
    "search_symbols",
    "signature_headers",
]
