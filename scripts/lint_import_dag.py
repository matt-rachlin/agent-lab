#!/usr/bin/env python3
"""Run the ADR-017 package-DAG import-linter contract (ARCH-1 / ARCH-2).

import-linter needs the ``lab`` namespace package importable to build the
dependency graph. The uv workspace installs all 12 packages editable, but grimp
only *parses* the source (it never imports it), so the graph builds fine as long
as every ``packages/*/src`` root is on ``sys.path`` — which is what this wrapper
guarantees. That also lets the pre-commit hook run in its own isolated venv (with
only import-linter installed) without needing the whole lab environment.

Invoked by ``just check`` and the ``import-dag`` pre-commit hook. Fails CLOSED:
if import-linter is not importable it returns non-zero rather than silently
skipping the DAG check.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CONFIG = REPO_ROOT / ".importlinter"


def main() -> int:
    # A shared gate venv may contain editable workspace paths from a different
    # checkout (notably the primary worktree). Grimp treats both copies of a
    # namespace contribution as one package and would then lint stale source
    # that is not present in this checkout. Remove only foreign workspace
    # ``packages/*/src`` entries before adding this worktree's complete set.
    local_packages = (REPO_ROOT / "packages").resolve()
    sys.path[:] = [
        entry
        for entry in sys.path
        if not (
            entry
            and Path(entry).name == "src"
            and Path(entry).parent.parent.name == "packages"
            and Path(entry).parent.parent.resolve() != local_packages
        )
    ]
    for src in sorted((REPO_ROOT / "packages").glob("*/src")):
        p = str(src)
        if p not in sys.path:
            sys.path.insert(0, p)

    try:
        from importlinter.cli import lint_imports
    except ImportError:
        print(
            "import-linter not installed — the ADR-017 DAG gate cannot run.\n"
            "  install: uv pip install import-linter   (or `uv sync` with the dev group)\n"
            "  This gate FAILS CLOSED: a missing linter is refused, not skipped.",
            file=sys.stderr,
        )
        return 1

    if not CONFIG.exists():
        print(f"import-dag: config not found at {CONFIG}", file=sys.stderr)
        return 1

    return lint_imports(config_filename=str(CONFIG), no_cache=True)


if __name__ == "__main__":
    raise SystemExit(main())
