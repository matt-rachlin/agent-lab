# EXP_PERSISTENCE_EXEMPT  post-sweep analyzer, no cell loop
# LABJOBS_EXEMPT           sub-second bootstrap on cell-level JSON
"""EXP-046d cross-eval analyzer.

Reads ``analysis/exp-046d/sweep-v1.json`` (test split, this EXP's sweep
output) AND ``analysis/exp-046/sweep-v1.json`` (valid split, F-038's
existing sweep). Produces:

* **H1** — independent gate on test: pass^k(test) and its 95% paired
  bootstrap CI on the test-side (task, seed) grid. PASS if mean ≥ 0.45
  AND CI_lower ≥ 0.35.
* **H2** — cross-suite delta gate: ``|pass^k(test) - pass^k(valid)|``
  with 95% **2-sample** bootstrap CI on |Δ|. Each side is resampled
  independently (task-level resample with replacement); the resampled
  delta is collected per iteration and the 97.5th percentile of |Δ|
  is the CI_upper. PASS if |Δ| < 0.10 AND CI_upper < 0.10.
* **Combined verdict** per the EXP-046d pre-reg §"Verdict mechanics"
  table.
* Per-stratum cross-suite delta breakdown (secondary, not a gate).
* Per-seed dispersion on the test side.
* Per-error-class share on the test side.

Outputs ``analysis/exp-046d/sweep-v1-analysis.json`` (machine-readable
verdict) and ``analysis/exp-046d/sweep-v1.md`` (human-readable).

Exit 0 on any verdict; the script reports + writes outputs.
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
DEFAULT_TEST_SWEEP = REPO_ROOT / "analysis" / "exp-046d" / "sweep-v1.json"
DEFAULT_VALID_SWEEP = REPO_ROOT / "analysis" / "exp-046" / "sweep-v1.json"
DEFAULT_OUT_JSON = REPO_ROOT / "analysis" / "exp-046d" / "sweep-v1-analysis.json"
DEFAULT_OUT_MD = REPO_ROOT / "analysis" / "exp-046d" / "sweep-v1.md"

H1_PASS_K_FLOOR = 0.45
H1_CI_LOWER_FLOOR = 0.35
H2_DELTA_CEILING = 0.10
DEFAULT_BOOTSTRAP_B = 5000
DEFAULT_BOOTSTRAP_SEED = 20260628

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def _bootstrap_paired_ci(
    values: list[float], *, b: int = DEFAULT_BOOTSTRAP_B, seed: int = DEFAULT_BOOTSTRAP_SEED
) -> tuple[float, float, float]:
    """Paired (per-task) bootstrap CI for a single-arm pass^k vector."""
    rng = random.Random(seed)
    n = len(values)
    if n == 0:
        return float("nan"), float("nan"), float("nan")
    mean = statistics.mean(values)
    boots: list[float] = []
    for _ in range(b):
        sample = [values[rng.randrange(n)] for _ in range(n)]
        boots.append(statistics.mean(sample))
    boots.sort()
    return mean, boots[int(0.025 * b)], boots[int(0.975 * b) - 1]


def _bootstrap_twosample_ci_delta(
    test_values: list[float],
    valid_values: list[float],
    *,
    b: int = DEFAULT_BOOTSTRAP_B,
    seed: int = DEFAULT_BOOTSTRAP_SEED,
) -> tuple[float, float, float]:
    """2-sample bootstrap CI on |delta| of two per-task pass^k vectors.

    Resamples each suite's per-task vector independently with replacement,
    recomputes |mean_test_resample - mean_valid_resample| per iteration,
    sorts the resulting |delta| vector, returns (point_abs_delta,
    ci_lower, ci_upper). NOT a paired bootstrap — the test and valid
    splits have different tasks, so pairing isn't defined.
    """
    rng = random.Random(seed)
    n_t = len(test_values)
    n_v = len(valid_values)
    if n_t == 0 or n_v == 0:
        return float("nan"), float("nan"), float("nan")
    mean_t = statistics.mean(test_values)
    mean_v = statistics.mean(valid_values)
    point = abs(mean_t - mean_v)
    boots: list[float] = []
    for _ in range(b):
        s_t = [test_values[rng.randrange(n_t)] for _ in range(n_t)]
        s_v = [valid_values[rng.randrange(n_v)] for _ in range(n_v)]
        boots.append(abs(statistics.mean(s_t) - statistics.mean(s_v)))
    boots.sort()
    return point, boots[int(0.025 * b)], boots[int(0.975 * b) - 1]


def _per_task_pass(cells: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Reduce cell list to per-task {pass_bool, category}.

    pass_bool = any seed verified for that task (pass^k OR-over-seeds).
    """
    by_task: dict[str, dict[str, Any]] = {}
    for c in cells:
        slug = c["task_slug"]
        rec = by_task.setdefault(
            slug, {"pass": False, "category": c.get("category", "?"), "seeds": 0}
        )
        if c.get("verified"):
            rec["pass"] = True
        rec["seeds"] += 1
    return by_task


def _per_seed_pass_rate(cells: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    by_seed: dict[int, list[bool]] = {}
    for c in cells:
        by_seed.setdefault(int(c["seed"]), []).append(bool(c.get("verified")))
    return {
        s: {
            "n_cells": len(v),
            "pass_rate": sum(v) / len(v) if v else 0.0,
        }
        for s, v in sorted(by_seed.items())
    }


def _status_breakdown(cells: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    c = Counter(cell.get("status", "?") for cell in cells)
    n = sum(c.values()) or 1
    return {k: {"count": v, "share": v / n} for k, v in c.most_common()}


def _h1_verdict(mean: float, ci_lo: float) -> str:
    if mean >= H1_PASS_K_FLOOR and ci_lo >= H1_CI_LOWER_FLOOR:
        return "H1_PASS"
    if mean >= H1_PASS_K_FLOOR and ci_lo < H1_CI_LOWER_FLOOR:
        return "H1_INCONCLUSIVE"
    return "H1_FAIL"


def _h2_verdict(point: float, ci_up: float) -> str:
    if point < H2_DELTA_CEILING and ci_up < H2_DELTA_CEILING:
        return "H2_PASS"
    return "H2_FAIL"


def _combined_verdict(h1: str, h2: str) -> str:
    if h1 == "H1_INCONCLUSIVE":
        return "INCONCLUSIVE (H1 mean clears but CI_lower fails; re-dispatch at k=16 or accept cap)"
    if h1 == "H1_FAIL":
        return "DEPLOYABLE_GATE_FAIL_ON_TEST (F-038 deployable claim stays at miniF2F-valid only)"
    if h2 == "H2_PASS":
        return (
            "CROSS_EVAL_PASS (class-spanning anchor cleared; "
            "advance to EXP-046e for verified-trust promotion)"
        )
    return (
        "REPLICATION_FAIL (test split clears H1 alone but cross-suite delta exceeds 0.10 "
        "ceiling; importance-7 claim is suite-specific)"
    )


def _analyze(
    test_sweep: dict[str, Any],
    valid_sweep: dict[str, Any],
    *,
    b: int = DEFAULT_BOOTSTRAP_B,
    seed: int = DEFAULT_BOOTSTRAP_SEED,
) -> dict[str, Any]:
    test_cells = test_sweep.get("cells", [])
    valid_cells = valid_sweep.get("cells", [])
    if not test_cells:
        return {"error": "no cells in test sweep"}
    if not valid_cells:
        return {"error": "no cells in valid sweep (F-038 reference)"}

    by_task_test = _per_task_pass(test_cells)
    by_task_valid = _per_task_pass(valid_cells)
    pp_test = [1.0 if v["pass"] else 0.0 for v in by_task_test.values()]
    pp_valid = [1.0 if v["pass"] else 0.0 for v in by_task_valid.values()]

    mean_t, lo_t, hi_t = _bootstrap_paired_ci(pp_test, b=b, seed=seed)
    mean_v, lo_v, hi_v = _bootstrap_paired_ci(pp_valid, b=b, seed=seed + 1)
    point_d, lo_d, hi_d = _bootstrap_twosample_ci_delta(pp_test, pp_valid, b=b, seed=seed + 2)

    h1 = _h1_verdict(mean_t, lo_t)
    h2 = _h2_verdict(point_d, hi_d)

    per_strat: dict[str, dict[str, Any]] = {}
    strata = sorted(
        {v["category"] for v in by_task_test.values()}
        | {v["category"] for v in by_task_valid.values()}
    )
    for cat in strata:
        t_vec = [1.0 if v["pass"] else 0.0 for v in by_task_test.values() if v["category"] == cat]
        v_vec = [1.0 if v["pass"] else 0.0 for v in by_task_valid.values() if v["category"] == cat]
        if not t_vec or not v_vec:
            per_strat[cat] = {
                "n_test": len(t_vec),
                "n_valid": len(v_vec),
                "skipped": "missing-on-one-side",
            }
            continue
        mt = statistics.mean(t_vec)
        mv = statistics.mean(v_vec)
        per_strat[cat] = {
            "n_test": len(t_vec),
            "n_valid": len(v_vec),
            "pass_at_k_test": mt,
            "pass_at_k_valid": mv,
            "abs_delta": abs(mt - mv),
        }

    return {
        "exp_slug": "EXP-046d",
        "pre_reg": "docs/exp/EXP-046d-l1-cross-eval-minif2f-test.md",
        "test_sweep_run_id": test_sweep.get("run_id"),
        "valid_sweep_run_id": valid_sweep.get("run_id"),
        "n_tasks_test": len(by_task_test),
        "n_tasks_valid": len(by_task_valid),
        "n_seeds_test": test_sweep.get("n_seeds"),
        "n_seeds_valid": valid_sweep.get("n_seeds"),
        "bootstrap_b": b,
        "bootstrap_seed": seed,
        "H1_test_independent_gate": {
            "pass_at_k": mean_t,
            "ci_lo": lo_t,
            "ci_hi": hi_t,
            "floor": H1_PASS_K_FLOOR,
            "ci_lower_floor": H1_CI_LOWER_FLOOR,
            "verdict": h1,
        },
        "valid_reference_recomputed": {
            "pass_at_k": mean_v,
            "ci_lo": lo_v,
            "ci_hi": hi_v,
            "note": "Recomputed from F-038 cell-level JSON for parity; differs from F-038 published mean by bootstrap RNG only.",
        },
        "H2_cross_suite_delta": {
            "abs_delta": point_d,
            "ci_lo": lo_d,
            "ci_hi": hi_d,
            "ceiling": H2_DELTA_CEILING,
            "verdict": h2,
        },
        "combined_verdict": _combined_verdict(h1, h2),
        "per_stratum_delta": per_strat,
        "per_seed_test": _per_seed_pass_rate(test_cells),
        "status_breakdown_test": _status_breakdown(test_cells),
    }


def _render_md(out: dict[str, Any]) -> str:
    if "error" in out:
        return f"# EXP-046d analysis — error\n\n{out['error']}\n"
    h1 = out["H1_test_independent_gate"]
    h2 = out["H2_cross_suite_delta"]
    vref = out["valid_reference_recomputed"]
    lines: list[str] = [
        "# EXP-046d analysis — cross-eval miniF2F-test vs miniF2F-valid",
        "",
        f"Pre-reg: `{out['pre_reg']}`.",
        f"Test sweep run_id: `{out['test_sweep_run_id']}` (n_tasks={out['n_tasks_test']}, n_seeds={out['n_seeds_test']}).",
        f"Valid reference (F-038) run_id: `{out['valid_sweep_run_id']}` (n_tasks={out['n_tasks_valid']}, n_seeds={out['n_seeds_valid']}).",
        f"Bootstrap: B={out['bootstrap_b']} seed={out['bootstrap_seed']}.",
        "",
        "## Combined verdict",
        "",
        f"**{out['combined_verdict']}**",
        "",
        "## H1 — test-split independent deployable gate",
        "",
        "| metric | value |",
        "|---|---|",
        f"| pass^k(test) | {h1['pass_at_k']:.4f} |",
        f"| 95% CI | [{h1['ci_lo']:.4f}, {h1['ci_hi']:.4f}] |",
        f"| floor (pass^k) | {h1['floor']} |",
        f"| floor (CI_lower) | {h1['ci_lower_floor']} |",
        f"| **H1 verdict** | **{h1['verdict']}** |",
        "",
        "## H2 — cross-suite |Δ pass^k|",
        "",
        "| metric | value |",
        "|---|---|",
        f"| pass^k(test) | {h1['pass_at_k']:.4f} |",
        f"| pass^k(valid, recomputed) | {vref['pass_at_k']:.4f} |",
        f"| \\|Δ\\| (point) | {h2['abs_delta']:.4f} |",
        f"| 95% 2-sample CI on \\|Δ\\| | [{h2['ci_lo']:.4f}, {h2['ci_hi']:.4f}] |",
        f"| ceiling | {h2['ceiling']} |",
        f"| **H2 verdict** | **{h2['verdict']}** |",
        "",
        "## Per-stratum delta (secondary, not a gate)",
        "",
        "| stratum | n_test | n_valid | pass^k_test | pass^k_valid | \\|Δ\\| |",
        "|---|---|---|---|---|---|",
    ]
    for cat in sorted(out["per_stratum_delta"].keys()):
        s = out["per_stratum_delta"][cat]
        if s.get("skipped"):
            lines.append(
                f"| {cat} | {s['n_test']} | {s['n_valid']} | — | — | (skipped: {s['skipped']}) |"
            )
            continue
        lines.append(
            f"| {cat} | {s['n_test']} | {s['n_valid']} | "
            f"{s['pass_at_k_test']:.4f} | {s['pass_at_k_valid']:.4f} | "
            f"{s['abs_delta']:.4f} |"
        )
    lines += [
        "",
        "## Per-seed dispersion (test side, secondary)",
        "",
        "| seed | n_cells | pass_rate |",
        "|---|---|---|",
    ]
    for s, v in out["per_seed_test"].items():
        lines.append(f"| {s} | {v['n_cells']} | {v['pass_rate']:.4f} |")
    lines += [
        "",
        "## Status breakdown (test side, secondary)",
        "",
        "| status | count | share |",
        "|---|---|---|",
    ]
    for status, v in out["status_breakdown_test"].items():
        lines.append(f"| {status} | {v['count']} | {v['share']:.4f} |")
    lines.append("")
    return "\n".join(lines)


def _main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--test-sweep", type=Path, default=DEFAULT_TEST_SWEEP)
    p.add_argument("--valid-sweep", type=Path, default=DEFAULT_VALID_SWEEP)
    p.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    p.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    p.add_argument("--bootstrap-b", type=int, default=DEFAULT_BOOTSTRAP_B)
    p.add_argument("--bootstrap-seed", type=int, default=DEFAULT_BOOTSTRAP_SEED)
    args = p.parse_args()

    if not args.test_sweep.exists():
        print(f"ERROR: test sweep not found: {args.test_sweep}", file=sys.stderr)
        return 2
    if not args.valid_sweep.exists():
        print(f"ERROR: valid sweep not found: {args.valid_sweep}", file=sys.stderr)
        return 2

    test_sweep = json.loads(args.test_sweep.read_text())
    valid_sweep = json.loads(args.valid_sweep.read_text())
    out = _analyze(test_sweep, valid_sweep, b=args.bootstrap_b, seed=args.bootstrap_seed)

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(out, indent=2, sort_keys=True))
    args.out_md.write_text(_render_md(out))

    print(f"wrote {args.out_json}")
    print(f"wrote {args.out_md}")
    print(f"combined_verdict: {out.get('combined_verdict', out.get('error'))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
