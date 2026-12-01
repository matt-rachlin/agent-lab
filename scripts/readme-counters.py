"""Regenerate the counters block in the repo README.

Lands per the 2026-06-15 audit (R-A7-01b): the README must not drift from the
real state of the repo on the axes audit F1 flagged (test count, commit count,
ADR count, package count, finding count, experiment count). The block lives
between ``<!-- counters:begin -->`` and ``<!-- counters:end -->`` markers in
``README.md`` at the repo root.

Modes:
    --check (default): regenerate the block and exit 0 if README matches,
        exit 1 with a unified diff if not.
    --write: regenerate and overwrite the block in place.

Uses only stdlib + the ``git`` CLI for the commit count.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
README = REPO_ROOT / "README.md"

BEGIN = "<!-- counters:begin -->"
END = "<!-- counters:end -->"

MARKER_RE = re.compile(
    re.escape(BEGIN) + r".*?" + re.escape(END),
    re.DOTALL,
)


def count_adrs() -> int:
    return len(list((REPO_ROOT / "docs" / "adr").glob("ADR-*.md")))


def count_packages() -> int:
    pkgs_dir = REPO_ROOT / "packages"
    return sum(1 for p in pkgs_dir.iterdir() if p.is_dir())


def count_unit_tests() -> int:
    return len(list((REPO_ROOT / "tests" / "unit").rglob("test_*.py")))


def count_commits() -> int:
    result = subprocess.run(
        ["git", "rev-list", "--count", "HEAD"],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return int(result.stdout.strip())


def count_findings() -> int:
    return len(list((REPO_ROOT / "docs" / "findings").glob("F-*.md")))


def count_experiments() -> int:
    return len(list((REPO_ROOT / "docs" / "exp").glob("EXP-*.md")))


def render_block() -> str:
    lines = [
        BEGIN,
        f"- **ADRs:** {count_adrs()}",
        f"- **Workspace packages:** {count_packages()} (`packages/lab-*`)",
        f"- **Unit-test files:** {count_unit_tests()}",
        f"- **Commits since scaffold:** {count_commits()}",
        f"- **Findings recorded:** {count_findings()}",
        f"- **Experiments pre-registered:** {count_experiments()}",
        END,
    ]
    return "\n".join(lines)


def regenerate(readme_text: str) -> str:
    block = render_block()
    if not MARKER_RE.search(readme_text):
        raise SystemExit(
            f"ERROR: README.md is missing the counters markers ({BEGIN!r} ... {END!r})."
        )
    return MARKER_RE.sub(block, readme_text, count=1)


# The "Commits since scaffold" line is intrinsically volatile: `git rev-list
# --count HEAD` increments on every commit, including the very commit that
# writes the README, so the committed value is always stale-by-one against
# CI's recomputation. Keep it in the rendered README (informational) but
# exclude it from the --check pass/fail comparison. Every other counter
# (ADRs, packages, test files, findings, experiments) is stable and still
# checked exactly.
COMMIT_LINE_RE = re.compile(r"^- \*\*Commits since scaffold:\*\* .+$", re.MULTILINE)


def _normalize_volatile(text: str) -> str:
    return COMMIT_LINE_RE.sub("- **Commits since scaffold:** <ignored for --check>", text)


def diff(expected: str, actual: str) -> str:
    import difflib

    return "".join(
        difflib.unified_diff(
            actual.splitlines(keepends=True),
            expected.splitlines(keepends=True),
            fromfile="README.md (actual)",
            tofile="README.md (expected)",
            n=3,
        )
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Regenerate counters block in README.md.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check",
        action="store_true",
        default=True,
        help="Check README counters block is up to date (default).",
    )
    mode.add_argument(
        "--write",
        action="store_true",
        help="Rewrite README.md in place with current counters.",
    )
    args = parser.parse_args(argv)

    current = README.read_text(encoding="utf-8")
    expected = regenerate(current)

    if args.write:
        if expected != current:
            README.write_text(expected, encoding="utf-8")
            print(f"wrote updated counters block to {README}")
        else:
            print("counters already up to date")
        return 0

    # --check ignores the volatile commit-count line (see COMMIT_LINE_RE) but
    # compares every other counter exactly.
    expected_check = _normalize_volatile(expected)
    current_check = _normalize_volatile(current)
    if expected_check == current_check:
        return 0

    sys.stdout.write(diff(expected_check, current_check))
    print(
        "\nERROR: README.md counters block is stale. "
        "Run `python scripts/readme-counters.py --write` to update.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
