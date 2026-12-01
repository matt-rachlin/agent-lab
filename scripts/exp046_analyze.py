# EXP_PERSISTENCE_EXEMPT  # TODO 2026-06-20: migrate to lab.platform.exp_persistence.ExpRun
# LABJOBS_EXEMPT: post-sweep aggregator (<1s on the cell-level JSON;
# the underlying sweep already labjob-tracked its own progress).
"""Post-sweep analyzer for EXP-046 (theorem_prover / lean_check).

Reads ``analysis/exp-046/sweep-v1.json`` (the output of
``scripts/exp046_theorem_prover.py``) and produces:

- Per-stratum (algebra / competition / numbertheory / induction / other)
  pass^k aggregates with paired-bootstrap CI.
- Per-seed pass^k vector for the H1 gate (pass^8 >= 0.45, CI lower >= 0.35).
- Error-class breakdown: model_error / rejected / verified / timeout.
- A markdown summary at ``analysis/exp-046/sweep-v1.md``.

Verdict logic per the EXP-046 pre-reg + the ADR-035 amendment (single-arm
``arm-direct-lean-check`` dispatch shape, 2026-06-19):

- **H1 PASS**: mean pass^k >= 0.45 with CI lower bound >= 0.35.
  Promotes EXP-046 toward the F-NNN draft + the `math_correctness`
  scoreboard tier via the Lean alt-path (ADR-009 §"Amendment 2026-06-19").
- **H1 BELOW GATE BUT POSITIVE**: 0.10 <= pass^k < 0.45. Ships as
  importance 3 with "below deployable gate" annotation; promotes
  EXP-046b (cloud Tier-1 model) per ADR-035 §scarcity.
- **H1 NEAR-ZERO**: pass^k < 0.10. Confirms 7B local ceiling on
  miniF2F-valid; EXP-046b dispatches at L2 with the recorded measurement
  as the L1-failure citation.

Exit code is 0 on any verdict; the script just reports + writes outputs.
"""

from __future__ import annotations

import argparse
import json
import logging
import random
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_IN = REPO_ROOT / "analysis" / "exp-046" / "sweep-v1.json"
DEFAULT_OUT_JSON = REPO_ROOT / "analysis" / "exp-046" / "sweep-v1-analysis.json"
DEFAULT_OUT_MD = REPO_ROOT / "analysis" / "exp-046" / "sweep-v1.md"

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def _bootstrap_paired_ci(
    values: list[float], *, b: int = 5000, seed: int = 20260619
) -> tuple[float, float, float]:
    rng = random.Random(seed)
    n = len(values)
    if n == 0:
        return float("nan"), float("nan"), float("nan")
    mean = statistics.mean(values)
    boots = []
    for _ in range(b):
        sample = [values[rng.randrange(n)] for _ in range(n)]
        boots.append(statistics.mean(sample))
    boots.sort()
    return mean, boots[int(0.025 * b)], boots[int(0.975 * b) - 1]


def _verdict(mean: float, ci_lo: float) -> tuple[str, int]:
    """Return (verdict_str, importance) per ADR-035 §scarcity discipline."""
    if mean >= 0.45 and ci_lo >= 0.35:
        return ("H1_PASS (deployable via Lean alt-path)", 7)
    if mean >= 0.10:
        return ("H1_BELOW_GATE_POSITIVE (ships importance 3; promote EXP-046b at L2)", 3)
    return ("H1_NEAR_ZERO (confirms L1 ceiling; EXP-046b L2 dispatch warranted)", 3)


def _aggregate(sweep: dict[str, Any]) -> dict[str, Any]:
    cells = sweep.get("cells", [])
    if not cells:
        return {"error": "no cells in sweep output"}

    # Per-task: did ANY seed verify? (pass^k = OR over seeds for the same task)
    by_task: dict[str, list[bool]] = {}
    by_seed: dict[int, dict[str, bool]] = {}
    by_category: dict[str, list[bool]] = {}
    status_counter: Counter[str] = Counter()
    for c in cells:
        slug = c.get("task_slug", "_")
        category = c.get("category", "_")
        verified = bool(c.get("verified", False))
        seed = int(c.get("seed", 0))
        status = c.get("status", "unknown")
        by_task.setdefault(slug, []).append(verified)
        by_seed.setdefault(seed, {})[slug] = verified
        by_category.setdefault(category, []).append(verified)
        status_counter[status] += 1

    pass_per_task = [1.0 if any(v) else 0.0 for v in by_task.values()]
    mean_pk, ci_lo, ci_hi = _bootstrap_paired_ci(pass_per_task)
    verdict_str, importance = _verdict(mean_pk, ci_lo)

    # Per-stratum pass^k
    per_stratum: dict[str, dict[str, Any]] = {}
    for cat, vs in by_category.items():
        # Re-group by task within category for proper pass^k aggregation
        cat_by_task: dict[str, list[bool]] = {}
        for c in cells:
            if c.get("category") == cat:
                cat_by_task.setdefault(c.get("task_slug", "_"), []).append(
                    bool(c.get("verified", False))
                )
        ppk_cat = [1.0 if any(v) else 0.0 for v in cat_by_task.values()]
        m, lo, hi = _bootstrap_paired_ci(ppk_cat)
        per_stratum[cat] = {
            "n_tasks": len(ppk_cat),
            "n_cells": len(vs),
            "pass_at_k_mean": m,
            "ci_lo": lo,
            "ci_hi": hi,
        }

    # Per-seed pass rate (over all tasks at that seed)
    per_seed: dict[int, dict[str, float]] = {}
    for seed, tasks in by_seed.items():
        vals = [1.0 if v else 0.0 for v in tasks.values()]
        per_seed[seed] = {
            "n_tasks": len(vals),
            "pass_rate": statistics.mean(vals) if vals else float("nan"),
        }

    return {
        "model": sweep.get("model"),
        "n_tasks": sweep.get("n_tasks"),
        "n_seeds": sweep.get("n_seeds"),
        "k_implied": sweep.get("k_implied"),
        "wall_seconds": sweep.get("wall_seconds"),
        "total_cells": len(cells),
        "pass_at_k_overall": {
            "mean": mean_pk,
            "ci_lo": ci_lo,
            "ci_hi": ci_hi,
            "h1_gate_threshold": 0.45,
            "h1_ci_lower_required": 0.35,
            "h1_pass": (mean_pk >= 0.45) and (ci_lo >= 0.35),
        },
        "verdict": verdict_str,
        "importance": importance,
        "per_stratum": per_stratum,
        "per_seed": per_seed,
        "status_breakdown": dict(status_counter),
    }


def _render_markdown(agg: dict[str, Any]) -> str:
    lines = [
        "# EXP-046 sweep analysis",
        "",
        f"Model: `{agg.get('model')}`",
        f"N tasks: {agg.get('n_tasks')} | N seeds: {agg.get('n_seeds')} | k: {agg.get('k_implied')}",
        f"Wall: {agg.get('wall_seconds', 0):.0f}s | Total cells: {agg.get('total_cells')}",
        "",
        "## Headline",
        "",
    ]
    pk = agg["pass_at_k_overall"]
    lines.append(f"**pass^k** = {pk['mean']:.4f}  CI=[{pk['ci_lo']:.4f}, {pk['ci_hi']:.4f}]")
    lines.append(
        f"**Gate**: pass^k >= 0.45 AND CI lower >= 0.35 -> **{'PASS' if pk['h1_pass'] else 'FAIL'}**"
    )
    lines.append("")
    lines.append(f"**Verdict**: {agg['verdict']}")
    lines.append(f"**Importance**: {agg['importance']}")
    lines.append("")

    lines += [
        "## Per-stratum pass^k",
        "",
        "| stratum | n_tasks | n_cells | pass^k | CI |",
        "|---|---|---|---|---|",
    ]
    for stratum, st in agg["per_stratum"].items():
        lines.append(
            f"| {stratum} | {st['n_tasks']} | {st['n_cells']} | {st['pass_at_k_mean']:.4f} | "
            f"[{st['ci_lo']:.4f}, {st['ci_hi']:.4f}] |"
        )
    lines.append("")

    lines += ["## Per-seed pass rate", "", "| seed | n_tasks | pass_rate |", "|---|---|---|"]
    for seed, st in sorted(agg["per_seed"].items()):
        lines.append(f"| {seed} | {st['n_tasks']} | {st['pass_rate']:.4f} |")
    lines.append("")

    lines += ["## Status breakdown", "", "| status | count |", "|---|---|"]
    for status, count in sorted(agg["status_breakdown"].items(), key=lambda x: -x[1]):
        lines.append(f"| {status} | {count} |")
    lines.append("")

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--in-json", type=Path, default=DEFAULT_IN)
    p.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    p.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = p.parse_args(argv)

    if not args.in_json.exists():
        print(f"ERROR: sweep output not found at {args.in_json}", file=sys.stderr)
        print("Run scripts/exp046_theorem_prover.py first.", file=sys.stderr)
        return 2

    sweep = json.loads(args.in_json.read_text(encoding="utf-8"))
    agg = _aggregate(sweep)
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(agg, indent=2, sort_keys=True), encoding="utf-8")
    args.out_md.write_text(_render_markdown(agg), encoding="utf-8")
    print(f"wrote {args.out_json}", file=sys.stderr)
    print(f"wrote {args.out_md}", file=sys.stderr)
    pk = agg["pass_at_k_overall"]
    print(
        f"[exp046-analyze] pass^k={pk['mean']:.4f} CI=[{pk['ci_lo']:.4f},{pk['ci_hi']:.4f}] "
        f"verdict={agg['verdict']}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
