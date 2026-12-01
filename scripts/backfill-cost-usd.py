#!/usr/bin/env python3
# usage: uv run python scripts/backfill-cost-usd.py
"""Backfill ``experiment_runs.cost_usd`` for completed rows where it's NULL.

Phase 0 #2 of plan-master-2026-06-18 / F-030 remediation. Uses the
:mod:`lab.observability.cost` tier price table to compute USD from
``(tokens_in, tokens_out)``.

The in-flight composition experiment (experiment_id=105) is EXCLUDED so
we never race the runner that's still writing its rows.

Run from the lab workspace root::

    uv run python scripts/backfill-cost-usd.py

Pass ``--dry-run`` to print the breakdown without writing.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from decimal import Decimal

import psycopg

from lab.core.settings import get_settings
from lab.observability.cost import compute_cost_usd, resolve_price

# Pueue 197, slug COMP-CLOUD-WINNERS-004 — still writing rows at the
# time this script lands. Excluded for safety.
IN_FLIGHT_EXPERIMENT_ID = 105

_SELECT_SQL = """
    SELECT r.run_id, m.litellm_id, r.tokens_in, r.tokens_out
    FROM experiment_runs r
    JOIN models m ON m.model_id = r.model_id
    WHERE r.cost_usd IS NULL
      AND r.completed_at IS NOT NULL
      AND r.experiment_id != %s
"""

_UPDATE_SQL = "UPDATE experiment_runs SET cost_usd = %s WHERE run_id = %s"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Compute but do not write. Prints the per-model breakdown.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=500,
        help="Rows per UPDATE batch (default: 500).",
    )
    args = parser.parse_args()

    dsn = get_settings().pg_dsn
    print(f"connecting to {dsn}")

    updated = 0
    skipped_unknown = 0
    skipped_zero_tokens = 0
    total = 0
    total_cost = Decimal("0")
    per_model_updated: Counter[str] = Counter()
    unknown_models: Counter[str] = Counter()

    # Fetch all candidates client-side (~41k rows is small) so the
    # write loop can commit batches without invalidating a server-side
    # cursor.
    with psycopg.connect(dsn) as read_conn, read_conn.cursor() as read_cur:
        read_cur.execute(_SELECT_SQL, (IN_FLIGHT_EXPERIMENT_ID,))
        candidates = read_cur.fetchall()

    print(f"fetched {len(candidates)} candidate rows")

    updates: list[tuple[Decimal, str]] = []
    for run_id, litellm_id, tokens_in, tokens_out in candidates:
        total += 1
        if resolve_price(litellm_id) is None:
            skipped_unknown += 1
            unknown_models[litellm_id or "<null>"] += 1
            continue
        cost = compute_cost_usd(litellm_id, tokens_in, tokens_out)
        if cost is None:  # defensive — resolve_price said it was known
            skipped_unknown += 1
            continue
        updates.append((cost, run_id))
        per_model_updated[litellm_id] += 1
        total_cost += cost

    if not args.dry_run and updates:
        with psycopg.connect(dsn) as write_conn, write_conn.cursor() as write_cur:
            for start in range(0, len(updates), args.batch_size):
                chunk = updates[start : start + args.batch_size]
                write_cur.executemany(_UPDATE_SQL, chunk)
                write_conn.commit()
                updated += len(chunk)
                print(f"  ... updated {updated:>7} / {len(updates)} rows ...", flush=True)
    else:
        updated = len(updates)

    print()
    print("=" * 60)
    print(f"  total candidates   : {total}")
    print(f"  rows updated       : {updated}{' (dry-run)' if args.dry_run else ''}")
    print(f"  skipped (unknown)  : {skipped_unknown}")
    print(f"  skipped (no tokens): {skipped_zero_tokens}")
    print(f"  total cost (USD)   : {total_cost}")
    print("=" * 60)

    if per_model_updated:
        print("\nper-model row counts (updated):")
        for model, count in per_model_updated.most_common():
            print(f"  {model:<40s} {count:>6}")

    if unknown_models:
        print("\nunknown models (skipped — add to MODEL_PRICES if needed):")
        for model, count in unknown_models.most_common():
            print(f"  {model:<40s} {count:>6}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
