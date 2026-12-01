#!/usr/bin/env python3
# usage: uv run python scripts/backfill-pipeline-tokens.py [--dry-run]
"""Backfill ``experiment_runs.tokens_in`` / ``tokens_out`` / ``cost_usd`` for
completed composition-pipeline rows where the parent row is NULL.

F-032 followup (2026-06-18): the composition cell did not aggregate
per-stage tokens into the parent ``experiment_runs`` row before the H5
operational fix landed. EXP-030 v4 (experiment_id=105) wrote NULL on
every pipeline cell so ``cost_usd`` was structurally unmeasurable.

This script:

1. Reads ``composition_attribution.stage_outputs`` for completed cells
   where the parent row's ``tokens_in`` is NULL and the cell is from a
   target experiment (default: experiment_id=105 only).
2. Sums per-stage ``tokens_in`` / ``tokens_out`` (the keys the
   synthesizer / verifier now emit post-H5 fix).
3. Updates the parent ``experiment_runs`` row, and recomputes ``cost_usd``
   via the tier price table.

In-flight experiment safety: pueue 199 (KB build) and pueue 200
(multilingual baseline) MAY be writing experiment_runs while this script
runs. We hard-restrict the WHERE clause to a single, pre-completed target
experiment (default 105 — EXP-030 v4) AND skip any row whose parent
status is not 'done'. The script never touches another experiment unless
``--experiment-id`` is passed explicitly.

Run from the lab workspace root::

    uv run python scripts/backfill-pipeline-tokens.py            # exp 105, dry-run-safe report
    uv run python scripts/backfill-pipeline-tokens.py --apply    # actually write

Pass ``--dry-run`` (default) to print the breakdown without writing.
"""

from __future__ import annotations

import argparse
import contextlib
import sys
from decimal import Decimal
from typing import Any

import psycopg

from lab.core.settings import get_settings
from lab.observability.cost import compute_cost_usd

# Default target: EXP-030 v4 — the experiment F-032 diagnosed.
DEFAULT_EXPERIMENT_ID = 105

# Experiments we MUST NOT touch while this script runs. Treated as
# belt-and-suspenders: the --experiment-id flag already pins us to one
# experiment, but if a user passes --all this list is the floor.
KNOWN_IN_FLIGHT: frozenset[int] = frozenset(
    {
        # Reserved for in-flight pueue 199 (KB build) / pueue 200 (multilingual
        # baseline) when those start writing experiment_runs. Add by ID here
        # before re-running over --all to prevent any race.
    }
)


_SELECT_SQL = """
    SELECT r.run_id, m.litellm_id, ca.stage_outputs
    FROM experiment_runs r
    JOIN composition_attribution ca ON ca.run_id = r.run_id
    JOIN models m ON m.model_id = r.model_id
    WHERE r.tokens_in IS NULL
      AND r.completed_at IS NOT NULL
      AND r.status = 'done'
      AND r.experiment_id = %s
      AND r.experiment_id != ALL(%s)
"""

_UPDATE_SQL = """
    UPDATE experiment_runs
    SET tokens_in = %s, tokens_out = %s, cost_usd = COALESCE(%s, cost_usd)
    WHERE run_id = %s
"""


def _aggregate_stage_tokens(stage_outputs: Any) -> tuple[int | None, int | None]:
    """Mirror of ``lab.sweep.runner.composition_cell._aggregate_stage_tokens``.

    Duplicated locally to keep the backfill script independent of import
    order — it has to run even if the runner code regresses.
    """
    if not isinstance(stage_outputs, list):
        return None, None
    saw_any = False
    tin = 0
    tout = 0
    for out in stage_outputs:
        if not isinstance(out, dict):
            continue
        if "tokens_in" in out or "tokens_out" in out:
            saw_any = True
            with contextlib.suppress(TypeError, ValueError):
                tin += int(out.get("tokens_in") or 0)
            with contextlib.suppress(TypeError, ValueError):
                tout += int(out.get("tokens_out") or 0)
    if not saw_any:
        return None, None
    return tin, tout


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--experiment-id",
        type=int,
        default=DEFAULT_EXPERIMENT_ID,
        help=(
            f"Target experiment_id. Default: {DEFAULT_EXPERIMENT_ID} (EXP-030 v4). "
            "The script refuses to touch any in-flight experiment listed in "
            "KNOWN_IN_FLIGHT."
        ),
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually write the updates. Default is dry-run.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the breakdown without writing (default).",
    )
    args = parser.parse_args()

    if args.experiment_id in KNOWN_IN_FLIGHT:
        print(
            f"REFUSE: experiment_id={args.experiment_id} is in KNOWN_IN_FLIGHT. "
            "Wait for it to finish before backfilling.",
            file=sys.stderr,
        )
        return 2

    dsn = get_settings().pg_dsn
    print(f"connecting to {dsn}")
    print(f"target experiment_id: {args.experiment_id}")
    print(f"known in-flight (excluded): {sorted(KNOWN_IN_FLIGHT)}")
    print()

    with psycopg.connect(dsn) as read_conn, read_conn.cursor() as read_cur:
        read_cur.execute(
            _SELECT_SQL,
            (args.experiment_id, list(KNOWN_IN_FLIGHT)),
        )
        candidates = read_cur.fetchall()

    print(f"fetched {len(candidates)} candidate rows (parent tokens NULL, status=done)")

    updates: list[tuple[int, int, Decimal | None, str]] = []
    absent_tokens = 0
    total_cost = Decimal("0")
    total_tokens_in = 0
    total_tokens_out = 0

    for run_id, litellm_id, stage_outputs in candidates:
        tin, tout = _aggregate_stage_tokens(stage_outputs)
        if tin is None or tout is None:
            absent_tokens += 1
            continue
        cost = compute_cost_usd(litellm_id, tin, tout)
        updates.append((tin, tout, cost, run_id))
        total_tokens_in += tin
        total_tokens_out += tout
        if cost is not None:
            total_cost += cost

    applied = 0
    if args.apply and updates:
        with psycopg.connect(dsn) as write_conn, write_conn.cursor() as write_cur:
            write_cur.executemany(_UPDATE_SQL, updates)
            write_conn.commit()
            applied = len(updates)
            print(f"  ... wrote {applied} rows")
    else:
        applied = len(updates) if updates else 0

    print()
    print("=" * 60)
    print(f"  total candidates       : {len(candidates)}")
    print(f"  rows with stage tokens : {len(updates)}")
    print(f"  rows without tokens    : {absent_tokens}  <- pre-fix runs, structurally absent")
    print(f"  rows {'updated' if args.apply else 'would update'}: {applied}")
    print(f"  total tokens_in        : {total_tokens_in}")
    print(f"  total tokens_out       : {total_tokens_out}")
    print(f"  total cost (USD)       : {total_cost}")
    print("=" * 60)
    if absent_tokens and not args.apply:
        print()
        print(
            "NOTE: rows without per-stage tokens were captured BEFORE the "
            "composition_cell H5 fix shipped (F-032 followup). Their stage_outputs "
            "carry no usage field, so they cannot be backfilled from existing "
            "data. They remain NULL. Future composition runs will land with "
            "tokens in stage_outputs and aggregate cleanly."
        )

    if not args.apply:
        print()
        print("DRY-RUN — re-run with --apply to write.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
