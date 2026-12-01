# EXP_PERSISTENCE_EXEMPT  one-shot manifest validator, no cell loop
# LABJOBS_EXEMPT           sub-second YAML parse
"""EXP-046d manifest floor-check.

Validates a vendored miniF2F manifest against the EXP-046d pre-reg's
§Eval-suite floor:

* total task count >= --min-tasks (default 200)
* all 5 expected strata present with n >= --min-per-stratum (default 5)
* schema fields match the F-038 manifest (so the parameterized runner
  can load it without changes)

Exits 0 on PASS, 1 on FAIL with a per-rule diagnostic.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

EXPECTED_STRATA = {"algebra", "competition", "numbertheory", "induction", "other"}
REQUIRED_TASK_KEYS = {"slug", "category", "input", "rubric", "gold_answer"}
REQUIRED_RUBRIC_KEYS = {
    "type",
    "source_dataset",
    "id",
    "split",
    "formal_statement",
    "header",
}


def _main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--in", dest="in_path", type=Path, required=True)
    p.add_argument("--min-tasks", type=int, default=200)
    p.add_argument("--min-per-stratum", type=int, default=5)
    args = p.parse_args()

    if not args.in_path.exists():
        print(f"FAIL: manifest not found: {args.in_path}", file=sys.stderr)
        return 1

    raw: dict[str, Any] = yaml.safe_load(args.in_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or "tasks" not in raw:
        print("FAIL: manifest missing top-level 'tasks'", file=sys.stderr)
        return 1

    tasks = raw["tasks"]
    n = len(tasks)
    if n < args.min_tasks:
        print(f"FAIL: tasks={n} < min-tasks={args.min_tasks}", file=sys.stderr)
        return 1

    strata = Counter(t.get("category", "") for t in tasks)
    missing = EXPECTED_STRATA - set(strata)
    if missing:
        print(f"FAIL: strata missing: {sorted(missing)}", file=sys.stderr)
        return 1
    under = {s: strata[s] for s in EXPECTED_STRATA if strata[s] < args.min_per_stratum}
    if under:
        print(
            f"FAIL: strata below --min-per-stratum={args.min_per_stratum}: {under}",
            file=sys.stderr,
        )
        return 1

    # Schema parity check on first 5 tasks (cheap + catches accidental
    # vendoring schema drift).
    for i, t in enumerate(tasks[:5]):
        if not REQUIRED_TASK_KEYS.issubset(t):
            missing_keys = REQUIRED_TASK_KEYS - set(t)
            print(
                f"FAIL: task[{i}] missing keys: {sorted(missing_keys)}",
                file=sys.stderr,
            )
            return 1
        r = t["rubric"]
        if not REQUIRED_RUBRIC_KEYS.issubset(r):
            missing_keys = REQUIRED_RUBRIC_KEYS - set(r)
            print(
                f"FAIL: task[{i}].rubric missing keys: {sorted(missing_keys)}",
                file=sys.stderr,
            )
            return 1
        if r["type"] != "lean_check":
            print(
                f"FAIL: task[{i}].rubric.type='{r['type']}' (expected lean_check)",
                file=sys.stderr,
            )
            return 1

    print(f"PASS: {args.in_path.name} n={n} strata={dict(strata)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
