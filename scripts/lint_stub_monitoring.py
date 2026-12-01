"""Reject stubbed monitoring functions in experiment and build scripts.

Target names end in ``_check`` or ``_monitor``, or start with ``abort_``.
Exempt a deliberately unwired function with a reason inside its body:

    # STUB_MONITOR_EXEMPT: wired in EXP-031

With no arguments, the linter scans ``scripts/exp*.py`` and
``scripts/build_*.py``. Pre-commit passes matching paths explicitly.
"""

from __future__ import annotations

import ast
import io
import re
import sys
import tokenize
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TARGET_NAME = re.compile(r"(?:.*_(?:check|monitor)|abort_.*)\Z")
EXEMPT_MARKER = "STUB_MONITOR_EXEMPT:"

FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef


@dataclass(frozen=True)
class Violation:
    path: Path
    line: int
    function: str
    reason: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.function}: {self.reason}"


class _BodyFacts(ast.NodeVisitor):
    """Collect facts from one function body without entering nested scopes."""

    def __init__(self) -> None:
        self.has_call = False
        self.has_stub_literal = False
        self.has_todo_literal = False

    def visit_Call(self, node: ast.Call) -> None:
        self.has_call = True
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        if not isinstance(node.value, str):
            return
        self.has_stub_literal |= node.value.lower().startswith("stub")
        self.has_todo_literal |= "TODO" in node.value

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        pass

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        pass

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        pass

    def visit_Lambda(self, node: ast.Lambda) -> None:
        pass


def _facts(node: FunctionNode) -> _BodyFacts:
    facts = _BodyFacts()
    for statement in node.body:
        facts.visit(statement)
    return facts


def _is_empty_body(node: FunctionNode) -> bool:
    """Return whether the body consists only of pass, ..., and a docstring."""
    for index, statement in enumerate(node.body):
        if isinstance(statement, ast.Pass):
            continue
        if (
            isinstance(statement, ast.Expr)
            and isinstance(statement.value, ast.Constant)
            and statement.value.value is Ellipsis
        ):
            continue
        if (
            index == 0
            and isinstance(statement, ast.Expr)
            and isinstance(statement.value, ast.Constant)
            and isinstance(statement.value.value, str)
        ):
            continue
        return False
    return True


def _tokens(source: str) -> list[tokenize.TokenInfo]:
    return list(tokenize.generate_tokens(io.StringIO(source).readline))


def _suite_colon_index(node: FunctionNode, tokens: list[tokenize.TokenInfo]) -> int:
    """Locate the colon ending a function header, ignoring bracketed colons."""
    start = (node.lineno, node.col_offset)
    depth = 0
    saw_def = False
    for index, token in enumerate(tokens):
        if token.start < start:
            continue
        if token.type == tokenize.NAME and token.string == "def":
            saw_def = True
            continue
        if not saw_def or token.type != tokenize.OP:
            continue
        if token.string in "([{":
            depth += 1
        elif token.string in ")]}" and depth:
            depth -= 1
        elif token.string == ":" and depth == 0:
            return index
    raise AssertionError(f"function header has no suite colon at line {node.lineno}")


def _body_comments(
    node: FunctionNode, tokens: list[tokenize.TokenInfo]
) -> list[tokenize.TokenInfo]:
    """Return comments in the suite, including comments after its last statement."""
    comments: list[tokenize.TokenInfo] = []
    after_colon = tokens[_suite_colon_index(node, tokens) + 1 :]

    # A simple suite (``def check(): pass``) ends at the first NEWLINE. For a
    # block suite, that NEWLINE is followed eventually by its INDENT token;
    # comment-only lines before the first statement precede the INDENT.
    saw_simple_statement = False
    newline_index = next(
        index for index, token in enumerate(after_colon) if token.type == tokenize.NEWLINE
    )
    for token in after_colon[: newline_index + 1]:
        if token.type == tokenize.COMMENT:
            comments.append(token)
        elif token.type not in {
            tokenize.NL,
            tokenize.NEWLINE,
            tokenize.INDENT,
            tokenize.DEDENT,
        }:
            saw_simple_statement = True
    if saw_simple_statement:
        return comments

    depth = 0
    for token in after_colon[newline_index + 1 :]:
        if token.type == tokenize.COMMENT:
            comments.append(token)
        elif token.type == tokenize.INDENT:
            depth += 1
        elif token.type == tokenize.DEDENT:
            depth -= 1
            if depth == 0:
                break
    return comments


def _exempt(comments: list[tokenize.TokenInfo]) -> bool:
    for comment in comments:
        text = comment.string.removeprefix("#").strip()
        if text.startswith(EXEMPT_MARKER) and text.removeprefix(EXEMPT_MARKER).strip():
            return True
    return False


def lint_source(source: str, path: Path) -> list[Violation]:
    tree = ast.parse(source, filename=str(path))
    tokens = _tokens(source)
    violations: list[Violation] = []

    functions = (
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and TARGET_NAME.fullmatch(node.name)
    )
    for node in sorted(functions, key=lambda item: (item.lineno, item.col_offset)):
        comments = _body_comments(node, tokens)
        if _exempt(comments):
            continue

        facts = _facts(node)
        reasons: list[str] = []
        if facts.has_stub_literal:
            reasons.append("string literal starts with STUB")
        if _is_empty_body(node):
            reasons.append("empty body (only pass, ..., or a docstring)")
        if (
            facts.has_todo_literal or any("TODO" in c.string for c in comments)
        ) and not facts.has_call:
            reasons.append("TODO present but body contains no call expressions")

        violations.extend(Violation(path, node.lineno, node.name, reason) for reason in reasons)
    return violations


def lint_file(path: Path) -> list[Violation]:
    try:
        source = path.read_text(encoding="utf-8")
        return lint_source(source, path)
    except (OSError, SyntaxError, tokenize.TokenError) as exc:
        line = exc.lineno if isinstance(exc, SyntaxError) and exc.lineno else 1
        return [Violation(path, line, "<parse>", str(exc))]


def _default_paths() -> list[Path]:
    scripts = REPO_ROOT / "scripts"
    return sorted({*scripts.glob("exp*.py"), *scripts.glob("build_*.py")})


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    paths = [Path(arg) for arg in args] if args else _default_paths()
    violations = [violation for path in paths for violation in lint_file(path)]
    for violation in violations:
        print(violation)
    return 1 if violations else 0


if __name__ == "__main__":
    raise SystemExit(main())
