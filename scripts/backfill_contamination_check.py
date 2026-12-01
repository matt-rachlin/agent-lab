#!/usr/bin/env python3
# LAB_GATES: exempt=all reason=one-shot text-mutation over tasks/*.yaml; sub-second, no LLM/sweep
"""One-shot: backfill an honest `metadata.contamination_check` block into every
task suite YAML under ``tasks/``.

``docs/protocols/contamination-check.md`` §6 mandates a
``metadata.contamination_check`` block in every PBS task YAML; zero currently
carry one. This inserts a HONEST placeholder — ``status: not_run``, ``method:
none``, ``result: unknown`` — that does NOT fabricate a check result. The block
is inserted as text immediately before the top-level ``tasks:`` key so the
file's comments and formatting are preserved (a YAML round-trip would strip
them).

Idempotent: a file that already has a top-level ``metadata:`` key is skipped.

Usage:  uv run python scripts/backfill_contamination_check.py [--check]
        --check → report which files WOULD change, exit 1 if any (no writes).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
TASKS_DIR = REPO_ROOT / "tasks"

BLOCK = """\
# Contamination check (docs/protocols/contamination-check.md §6). Backfilled
# 2026-07-10: NO check has been run for these tasks — the result is UNKNOWN, do
# NOT treat as clean. `status: not_run` is the honest placeholder until a real
# check (verbatim_web_search | oren_shuffle | dates_after_cutoff |
# perturbed_twin) is executed and its result recorded here per the protocol.
metadata:
  contamination_check:
    status: not_run
    method: none
    checked_at: null
    result: unknown
    notes: >-
      backfilled 2026-07-10 per docs/protocols/contamination-check.md; no
      contamination check has been run for this suite — result unknown, do not
      treat as clean.

"""


def _task_files() -> list[Path]:
    return sorted([p for ext in ("*.yaml", "*.yml") for p in TASKS_DIR.rglob(ext)])


def _needs_backfill(path: Path) -> bool:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return False
    return "metadata" not in raw


def _insert_block(text: str) -> str:
    """Insert BLOCK immediately before the first top-level ``tasks:`` line."""
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if line.startswith("tasks:"):
            return "".join(lines[:i]) + BLOCK + "".join(lines[i:])
    raise ValueError("no top-level `tasks:` key found")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="report only; do not write")
    args = ap.parse_args(argv)

    changed: list[Path] = []
    skipped: list[Path] = []
    for path in _task_files():
        if not _needs_backfill(path):
            skipped.append(path)
            continue
        new_text = _insert_block(path.read_text(encoding="utf-8"))
        # Sanity: the mutated file must still parse and expose the block.
        parsed = yaml.safe_load(new_text)
        assert isinstance(parsed, dict)
        assert parsed["metadata"]["contamination_check"]["status"] == "not_run"
        changed.append(path)
        if not args.check:
            path.write_text(new_text, encoding="utf-8")

    verb = "would change" if args.check else "backfilled"
    for p in changed:
        print(f"{verb}: {p.relative_to(REPO_ROOT).as_posix()}")
    print(f"\n{len(changed)} {verb}, {len(skipped)} already had metadata")
    if args.check and changed:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
