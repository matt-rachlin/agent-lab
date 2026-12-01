#!/usr/bin/env python3
"""Commit-time pre-registration numeric gate for ``docs/exp/*.md`` (TS-11).

The runtime validator lives in :mod:`lab.core.experiment` (``validate_plan``);
this hook wires it into pre-commit so a non-compliant EXP plan is refused at the
commit boundary rather than only at ``lab exp register`` time.

For each staged ``docs/exp/*.md`` it runs the same textual numeric checks the
registrar enforces:

  * N>=8 seeds (or a written single-seed justification);
  * an FT-adjacency contamination-probe declaration when the doc trains a model;
  * a BH-FDR / multiplicity control when the plan runs many comparisons or makes
    a significance claim across >1 hypothesis; and
  * a well-formed, unexpired exemption (a bare ``# PRE_REG_NUMERIC_EXEMPT`` no
    longer disables the checks — it must carry ``reason=`` + ``expires=``, and it
    stamps the plan non-certifiable).

Grandfathering matches the registrar: docs whose frontmatter ``created`` date
predates ``NUMERIC_CHECKS_EFFECTIVE_DATE``, or that carry no parseable date, are
skipped (fail-open) so legacy plans never break.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
# Make the lab namespace importable when run outside `uv run` (pre-commit uses
# `uv run`, but keep this robust for direct invocation / tests).
for _pkg in sorted((REPO_ROOT / "packages").glob("lab-*/src")):
    if str(_pkg) not in sys.path:
        sys.path.insert(0, str(_pkg))

from lab.core.experiment import validate_plan  # noqa: E402


def lint_file(path: Path) -> list[str]:
    """Return numeric pre-registration issues for one EXP plan (empty = OK)."""
    try:
        v = validate_plan(path)
    except OSError as exc:
        return [f"{path}: could not read plan ({exc})"]
    out = [f"{path}: {issue}" for issue in v.numeric_issues]
    if v.exempt_noncertifiable and not out:
        # Not a failure — a loud reminder that an exempted plan cannot certify.
        print(
            f"{path}: NOTE numeric-check exemption active — plan is non-certifiable "
            "(cannot ground a deployable/verified claim).",
            file=sys.stderr,
        )
    return out


def _default_paths() -> list[Path]:
    return sorted((REPO_ROOT / "docs" / "exp").glob("*.md"))


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    paths = [Path(a) for a in args] if args else _default_paths()
    paths = [p for p in paths if p.suffix == ".md" and p.name != "index.md"]
    issues = [msg for p in paths for msg in lint_file(p)]
    for msg in issues:
        print(msg)
    if issues:
        print(
            "\npre-registration numeric checks failed (ADR-004 / TS-11). Fix the "
            "plan, or add a reasoned expiring exemption "
            '(`# PRE_REG_NUMERIC_EXEMPT reason="..." expires=YYYY-MM-DD`), which '
            "marks the plan non-certifiable.",
            file=sys.stderr,
        )
    return 1 if issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
