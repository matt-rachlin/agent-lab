#!/usr/bin/env python3
# LAB_GATES: exempt=labjobs reason=sub-second static AST lint, no model/GPU
# EXP_PERSISTENCE_EXEMPT  # pure static analyzer
"""Reproducibility gate: every ``*.from_pretrained(...)`` must pin a ``revision=``.

A floating ``from_pretrained`` resolves to whatever the model's default branch
points at *today*; an upstream re-upload then silently changes eval/body results
— the worst kind of non-reproducibility in an ML lab. lab-vision already pins
every load (``model_id`` + 40-char Hub revision via its ``ModelSpec``); this gate
makes that the rule everywhere under ``packages/*/src``.

A call complies if a ``revision=`` keyword appears anywhere in its argument list
(a literal SHA, or a variable like ``self.spec.revision`` / ``spec.revision``).
Genuinely dynamic loads (the model id comes from untrusted/user input, not a
fixed lab asset) may carry an inline ``# MODEL_REVISION_EXEMPT: <reason>`` marker
on the call's first line — a debt indicator, not a silent bypass.

Usage:
    python scripts/lint_model_revision.py [PATH ...]      # default: packages/*/src
Exit 0 = clean, 1 = floating loads found.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
EXEMPT_MARKER = "MODEL_REVISION_EXEMPT"


class _Finding:
    __slots__ = ("line", "model", "path")

    def __init__(self, path: Path, line: int, model: str) -> None:
        self.path = path
        self.line = line
        self.model = model


def _call_is_from_pretrained(node: ast.Call) -> bool:
    return isinstance(node.func, ast.Attribute) and node.func.attr == "from_pretrained"


def _has_revision_kwarg(node: ast.Call) -> bool:
    # keyword arg `revision=...`  OR  `**kwargs` splat (can't prove absence).
    return any(kw.arg == "revision" or kw.arg is None for kw in node.keywords)


def _first_arg_repr(node: ast.Call) -> str:
    if not node.args:
        return "<no positional model id>"
    arg = node.args[0]
    if isinstance(arg, ast.Constant):
        return str(arg.value)
    try:
        return ast.unparse(arg)
    except Exception:
        return "<model id>"


def _exempt_lines(source: str) -> set[int]:
    return {i for i, line in enumerate(source.splitlines(), 1) if EXEMPT_MARKER in line}


def scan_file(path: Path) -> list[_Finding]:
    source = path.read_text(encoding="utf-8")
    if "from_pretrained" not in source:
        return []
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError:
        return []  # not our job to flag syntax errors
    exempt = _exempt_lines(source)
    out: list[_Finding] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not _call_is_from_pretrained(node):
            continue
        if _has_revision_kwarg(node):
            continue
        # allow an exempt marker on any line spanned by the call
        span = range(node.lineno, (node.end_lineno or node.lineno) + 1)
        if exempt & set(span):
            continue
        out.append(_Finding(path, node.lineno, _first_arg_repr(node)))
    return out


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    targets = [Path(a) for a in args] if args else sorted(REPO_ROOT.glob("packages/*/src"))
    files: list[Path] = []
    for t in targets:
        t = t if t.is_absolute() else REPO_ROOT / t
        if t.is_dir():
            files.extend(sorted(t.rglob("*.py")))
        elif t.suffix == ".py":
            files.append(t)
    findings: list[_Finding] = []
    for f in files:
        findings.extend(scan_file(f))
    if not findings:
        print(f"model-revision gate: OK ({len(files)} files, all from_pretrained loads pinned)")
        return 0
    print(
        "model-revision gate: FLOATING from_pretrained loads (no revision= pin):", file=sys.stderr
    )
    for finding in findings:
        try:
            rel: Path = finding.path.relative_to(REPO_ROOT)
        except ValueError:
            rel = finding.path
        print(f"  {rel}:{finding.line}  model={finding.model}", file=sys.stderr)
    print(
        f"\n{len(findings)} floating load(s). Pin with revision=<40-char sha> (or a spec/"
        f"config revision); genuinely-dynamic loads may carry # {EXEMPT_MARKER}: <reason>.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
