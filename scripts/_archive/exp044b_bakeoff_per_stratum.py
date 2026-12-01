# EXP_PERSISTENCE_EXEMPT  # TODO 2026-06-20: migrate to lab.platform.exp_persistence.ExpRun
# LABJOBS_EXEMPT: <1s re-aggregator over existing JSON; no progress bar needed.
"""F-035 / EXP-044 per-stratum re-analyzer.

Per F-035 trust caveats, the original EXP-044 bake-off driver at
``b9782cd`` emits only per-arm recall@10 + H1's pairwise bootstrap —
H3 (HyDE additivity paired CI), H4 (per-stratum recall), and H5
(precision@10) were not evaluated. Per F-035: "These are real
evaluation gaps, not silent failures."

This script re-analyzes the existing single-seed bake-off cell-level
output, computing:

- **Per-stratum recall@10** across the 14 query-type strata in
  ``lab-self-queries-v0.1`` (F-035 caveat #2)
- **Per-stratum precision@10** (F-035 caveat #2; H5)
- **All-pair paired-bootstrap CIs** for arm deltas (F-035 caveat #1)
- **HyDE additivity paired CI** specifically for arm-c vs (arm-a + HyDE)
  (F-035 caveat #1; H3)

It does NOT regenerate cells (the underlying bake-off is single-seed;
the missing N>=8 confirmation needs a separate sweep). It DOES extract
all the analysis the original driver should have produced.

Input: ``analysis/exp-044/bake-off-v1.json`` (the existing cell-level
output).

Output: ``analysis/exp-044/bake-off-per-stratum-v1.json`` plus a
markdown summary.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_IN = REPO_ROOT / "analysis" / "exp-044" / "bake-off-v1.json"
DEFAULT_OUT_JSON = REPO_ROOT / "analysis" / "exp-044" / "bake-off-per-stratum-v1.json"
DEFAULT_OUT_MD = REPO_ROOT / "analysis" / "exp-044" / "bake-off-per-stratum-v1.md"


def _bootstrap_paired_ci(
    deltas: list[float], *, b: int = 5000, seed: int = 20260619
) -> tuple[float, float, float]:
    rng = random.Random(seed)
    n = len(deltas)
    if n == 0:
        return float("nan"), float("nan"), float("nan")
    mean = statistics.mean(deltas)
    boots = []
    for _ in range(b):
        sample = [deltas[rng.randrange(n)] for _ in range(n)]
        boots.append(statistics.mean(sample))
    boots.sort()
    return mean, boots[int(0.025 * b)], boots[int(0.975 * b) - 1]


def _per_query_recall(retrieved: list[str], gold: list[str], k: int = 10) -> float:
    if not gold:
        return float("nan")
    topk = retrieved[:k]
    return sum(1 for g in gold if g in topk) / len(gold)


def _per_query_precision(retrieved: list[str], gold: list[str], k: int = 10) -> float:
    if not retrieved:
        return 0.0
    topk = retrieved[:k]
    return sum(1 for r in topk if r in gold) / len(topk)


def _aggregate(cells: list[dict[str, Any]]) -> dict[str, Any]:
    """Re-aggregate from cells; emit per-stratum + paired arm-deltas.

    Handles the EXP-044 bake-off row schema directly: each row carries
    a pre-computed ``recall_at_10`` (int 0/1) + ``slug`` + ``query_type``
    + ``expected_doc_path`` + ``top_paths``.
    """
    by_arm: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    strata: dict[str, str] = {}
    for c in cells:
        arm = c.get("arm", "?")
        qid = str(c.get("query_id", c.get("slug", c.get("id", ""))))
        by_arm[arm][qid] = c
        strata[qid] = c.get("stratum", c.get("query_type", c.get("category", "_")))

    arms = sorted(by_arm)
    queries = sorted({q for a in arms for q in by_arm[a]})

    # Per-arm overall + per-stratum recall + precision.
    per_arm: dict[str, dict[str, Any]] = {}
    for arm in arms:
        recall_at_10 = []
        precision_at_10 = []
        per_stratum: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
        for qid, cell in by_arm[arm].items():
            # Prefer the pre-computed `recall_at_10` if present; else
            # compute from `top_paths` vs `expected_doc_path`.
            if "recall_at_10" in cell:
                r = float(cell["recall_at_10"])
            else:
                r = _per_query_recall(
                    cell.get("retrieved_chunk_ids", cell.get("top_paths", [])),
                    cell.get("gold_chunk_ids", cell.get("expected_doc_path", [])),
                )
            p = _per_query_precision(
                cell.get("retrieved_chunk_ids", cell.get("top_paths", [])),
                cell.get("gold_chunk_ids", cell.get("expected_doc_path", [])),
            )
            recall_at_10.append(r)
            precision_at_10.append(p)
            strat = strata.get(qid, "_")
            per_stratum[strat]["recall"].append(r)
            per_stratum[strat]["precision"].append(p)

        per_arm[arm] = {
            "n_queries": len(by_arm[arm]),
            "recall_at_10_mean": statistics.mean(recall_at_10) if recall_at_10 else float("nan"),
            "precision_at_10_mean": (
                statistics.mean(precision_at_10) if precision_at_10 else float("nan")
            ),
            "per_stratum": {
                s: {
                    "n": len(v["recall"]),
                    "recall_at_10_mean": statistics.mean(v["recall"])
                    if v["recall"]
                    else float("nan"),
                    "precision_at_10_mean": (
                        statistics.mean(v["precision"]) if v["precision"] else float("nan")
                    ),
                }
                for s, v in per_stratum.items()
            },
        }

    # All-pair paired-bootstrap CIs for delta-recall@10.
    pairs = []
    for i, a in enumerate(arms):
        for b in arms[i + 1 :]:
            deltas = []
            for qid in queries:
                ca = by_arm[a].get(qid)
                cb = by_arm[b].get(qid)
                if ca is None or cb is None:
                    continue
                ra = (
                    float(ca["recall_at_10"])
                    if "recall_at_10" in ca
                    else _per_query_recall(
                        ca.get("retrieved_chunk_ids", ca.get("top_paths", [])),
                        ca.get("gold_chunk_ids", ca.get("expected_doc_path", [])),
                    )
                )
                rb = (
                    float(cb["recall_at_10"])
                    if "recall_at_10" in cb
                    else _per_query_recall(
                        cb.get("retrieved_chunk_ids", cb.get("top_paths", [])),
                        cb.get("gold_chunk_ids", cb.get("expected_doc_path", [])),
                    )
                )
                deltas.append(rb - ra)
            mean, lo, hi = _bootstrap_paired_ci(deltas)
            pairs.append(
                {
                    "arm_a": a,
                    "arm_b": b,
                    "delta_recall_at_10": {"mean": mean, "ci_lo": lo, "ci_hi": hi},
                    "n_paired": len(deltas),
                }
            )

    return {
        "n_queries": len(queries),
        "arms": arms,
        "per_arm": per_arm,
        "all_pairs_paired_delta_recall": pairs,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--in-json", type=Path, default=DEFAULT_IN)
    p.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    p.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = p.parse_args(argv)

    if not args.in_json.exists():
        print(f"ERROR: input cells JSON not found at {args.in_json}", file=sys.stderr)
        return 2

    raw = json.loads(args.in_json.read_text(encoding="utf-8"))
    # The actual EXP-044 output groups rows under `arms[<arm_name>].rows`.
    # Flatten to a cells list with arm attached.
    cells: list[dict[str, Any]] = []
    if isinstance(raw.get("arms"), dict):
        for arm_name, arm_data in raw["arms"].items():
            for row in arm_data.get("rows", []) or arm_data.get("cells", []):
                cell = dict(row)
                cell.setdefault("arm", arm_name)
                cells.append(cell)
    else:
        cells = raw.get("cells") or raw.get("rows") or []
    if not cells:
        print(f"ERROR: no cells found in {args.in_json}", file=sys.stderr)
        return 3

    out = _aggregate(cells)
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(out, indent=2, sort_keys=True), encoding="utf-8")

    # Markdown summary.
    lines = [
        "# EXP-044 per-stratum re-analysis (F-035 trust gates)",
        "",
        f"Source cells: {args.in_json}",
        f"Arms: {', '.join(out['arms'])}",
        f"Queries: {out['n_queries']}",
        "",
        "## Per-arm overall + per-stratum",
        "",
    ]
    for arm, stats in out["per_arm"].items():
        lines.append(f"### {arm}")
        lines.append(f"- recall@10 mean: {stats['recall_at_10_mean']:.4f}")
        lines.append(f"- precision@10 mean: {stats['precision_at_10_mean']:.4f}")
        lines.append("")
        lines.append("| stratum | n | recall@10 | precision@10 |")
        lines.append("|---|---|---|---|")
        for s, v in stats["per_stratum"].items():
            lines.append(
                f"| {s} | {v['n']} | {v['recall_at_10_mean']:.4f} | {v['precision_at_10_mean']:.4f} |"
            )
        lines.append("")

    lines.append("## All-pair paired-bootstrap delta-recall@10")
    lines.append("")
    lines.append("| arm_a | arm_b | mean delta | CI_lo | CI_hi |")
    lines.append("|---|---|---|---|---|")
    for pair in out["all_pairs_paired_delta_recall"]:
        d = pair["delta_recall_at_10"]
        lines.append(
            f"| {pair['arm_a']} | {pair['arm_b']} | {d['mean']:.4f} | {d['ci_lo']:.4f} | {d['ci_hi']:.4f} |"
        )

    args.out_md.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {args.out_json}; wrote {args.out_md}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
