#!/usr/bin/env python3
"""Audit unpinned HuggingFace dataset/model calls.

Scans the lab repo (packages/, scripts/) and /data/lab/ft/ for any HF
loader call without a ``revision=`` kwarg in the same call. Added by the
2026-06-15 audit, P3.5.a.

Stdlib only — no external deps. Honors common ignore directories.

Exit codes:
  0 — no hits (or hits <= --allow-hits)
  1 — hits > --allow-hits

Patterns flagged (with ``revision=`` absent in the same call):
  * load_dataset(...)
  * hf_hub_download(...)
  * snapshot_download(...)
  * from_pretrained(...)  (any class — CrossEncoder, AutoTokenizer, etc.)
  * raw URL: huggingface.co/datasets/<owner>/<name>/resolve/main/

NOT flagged: a ``def <name>(...)`` *definition*. Defining a method named
``from_pretrained`` (a test double, or a wrapper around a vendor API) is
categorically not a load call, so flagging it is a false positive with no true
positive behind it — and the only way to silence it would be to misname the
method, which the caller's contract forbids. Excluding definitions costs no
detection: a real load is always a *call*.

Usage:
  python scripts/audit_dataset_revisions.py
  python scripts/audit_dataset_revisions.py --allow-hits 12
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# Roots to scan.
ROOTS_RECURSIVE = (
    Path("/data/lab/code/packages"),
    Path("/data/lab/code/scripts"),
)
# /data/lab/ft scanned at depth 1 only.
FT_ROOT = Path("/data/lab/ft")

# Directories to skip during traversal (basename match).
SKIP_DIRS = {
    ".venv",
    "venv",
    "__pycache__",
    ".git",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    "node_modules",
    "site",
    "build",
    "dist",
    ".tox",
    "unsloth_compiled_cache",
}

# Pattern → (regex matching a call's *opening*, kind label).
# We compile patterns that match the function name plus an opening "(" and
# then capture the parenthesised arg list via a balanced scan because Python
# call args can span many lines.
_CALL_NAMES: tuple[tuple[str, str], ...] = (
    (r"\bload_dataset\b", "load_dataset"),
    (r"\bhf_hub_download\b", "hf_hub_download"),
    (r"\bsnapshot_download\b", "snapshot_download"),
    (r"\bfrom_pretrained\b", "from_pretrained"),
)
_CALL_RES = tuple((re.compile(pat), label) for pat, label in _CALL_NAMES)

# CrossEncoder("model")-style: not from_pretrained, but a direct ctor we
# explicitly retrofit. Treat as a separate category so its hits aren't
# missed.
_CTOR_RES = (
    (re.compile(r"\bCrossEncoder\b"), "CrossEncoder"),
    (re.compile(r"\bSentenceTransformer\b"), "SentenceTransformer"),
)

# Raw HF URL fetches at /resolve/main/.
_RAW_URL_RE = re.compile(r"huggingface\.co/datasets/[^/\s\"']+/[^/\s\"']+/resolve/main\b")

# A `def name(` / `async def name(` DEFINITION, not a call — see the module
# docstring. Matched against the text immediately preceding the name.
_DEF_PREFIX_RE = re.compile(r"\b(?:async\s+)?def\s+$")


def _find_call_span(src: str, start: int) -> tuple[int, int] | None:
    """Return (open_paren_idx, close_paren_idx) for the call at ``start``.

    ``start`` is the index just past the function name. Walks forward to the
    first ``(``, then matches the balanced close paren respecting string
    literals (best-effort; we tolerate triple-quoted strings poorly but the
    files we scan don't put them inside HF calls).
    """
    i = start
    n = len(src)
    while i < n and src[i] != "(":
        if not src[i].isspace():
            return None
        i += 1
    if i >= n:
        return None
    open_paren = i
    depth = 0
    in_str: str | None = None
    while i < n:
        ch = src[i]
        if in_str:
            if ch == "\\":
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch in ("'", '"'):
            in_str = ch
            i += 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return (open_paren, i)
        i += 1
    return None


def _line_of(src: str, idx: int) -> int:
    return src.count("\n", 0, idx) + 1


def _context_line(src: str, idx: int) -> str:
    line_start = src.rfind("\n", 0, idx) + 1
    line_end = src.find("\n", idx)
    if line_end == -1:
        line_end = len(src)
    return src[line_start:line_end].strip()


def scan_text(src: str) -> list[tuple[int, str, str]]:
    """Return a list of ``(line_no, kind, context)`` hits in ``src``."""
    hits: list[tuple[int, str, str]] = []

    for regex, label in _CALL_RES + _CTOR_RES:
        for m in regex.finditer(src):
            # `def from_pretrained(...)` defines a method; it never loads anything.
            if _DEF_PREFIX_RE.search(src[max(0, m.start() - 16) : m.start()]):
                continue
            span = _find_call_span(src, m.end())
            if not span:
                continue
            open_p, close_p = span
            args = src[open_p + 1 : close_p]
            if re.search(r"\brevision\s*=", args):
                continue
            line_no = _line_of(src, m.start())
            ctx = _context_line(src, m.start())
            hits.append((line_no, label, ctx))

    for m in _RAW_URL_RE.finditer(src):
        line_no = _line_of(src, m.start())
        ctx = _context_line(src, m.start())
        hits.append((line_no, "resolve/main URL", ctx))

    hits.sort(key=lambda h: h[0])
    return hits


_SELF = Path(__file__).resolve()


def iter_python_files() -> list[Path]:
    files: list[Path] = []
    for root in ROOTS_RECURSIVE:
        if not root.exists():
            continue
        for path in root.rglob("*.py"):
            if any(part in SKIP_DIRS for part in path.parts):
                continue
            if path.resolve() == _SELF or path.name == _SELF.name:
                # name-match too: running a worktree copy must still exclude
                # the main-tree copy's own docstring examples (2026-07-15)
                continue
            files.append(path)
    if FT_ROOT.exists():
        for path in FT_ROOT.iterdir():
            if path.is_file() and path.suffix == ".py":
                files.append(path)
    return files


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--allow-hits",
        type=int,
        default=0,
        help="Exit 0 if hit count <= this value. Default 0 (any hit fails).",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress per-hit output; only print the summary.",
    )
    args = parser.parse_args()

    total = 0
    files = iter_python_files()
    for path in sorted(files):
        try:
            src = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        hits = scan_text(src)
        if not hits:
            continue
        total += len(hits)
        if not args.quiet:
            for line_no, kind, ctx in hits:
                print(f"{path}:{line_no}: [{kind}] {ctx}")

    print(
        f"--- audit_dataset_revisions: {total} hit(s) (allow={args.allow_hits})",
        file=sys.stderr,
    )
    return 0 if total <= args.allow_hits else 1


if __name__ == "__main__":
    sys.exit(main())
