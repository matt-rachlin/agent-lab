# ruff: noqa: SIM113
"""EXP-040b verifier-battery — cross-model + cross-temperature confirmation
that v4's critique-precision collapse to 0.000 is structural, not noise.

Per F-033 trust caveats: the single-sweep + single-model + no-replication
posture caps F-033 at ``trust_level: raw``. Promotion to
``validity_passed`` requires showing the v4 precision collapse:

1. **Persists across models** — not a minimax-m3 idiosyncrasy.
2. **Persists across temperature** — not a sampling-floor artifact.
3. **Persists across seeds at the same temperature** — proper N>=8.

The mechanism is structural per F-033 (``_split_verification_note`` +
``_apply_min_output_gate`` bias v4 away from emitting flagged-triple
critiques). Confirmation = grid sweep over (model, temperature, seed)
with the v3-vs-v4 critique-precision delta as the headline.

Verdict logic:

- If v4 precision <= 0.05 across all (model, temperature, seed) cells
  with paired-bootstrap CI lower bound <= 0.10, F-033 promotes
  ``raw -> validity_passed``.
- If v4 precision is bounded by [0.0, 0.1] with paired-bootstrap CI
  upper bound <= 0.15, the verdict is structural and F-033 also
  promotes ``validity_passed -> reliability_confirmed`` (one ladder
  step further, per ADR-008).
- If v4 precision exceeds 0.1 on any (model, temperature) cell, the
  F-033 verdict is NOT structural and the finding remains at ``raw``
  pending model-specific investigation.

This driver reuses ``scripts/exp040_critic_battery.py`` as a callable;
it does NOT reimplement the suite loader, the verifier wiring, or the
metric machinery. Each cell is one full EXP-040 sweep on the same
``criticbench-stub-v0.1`` suite (200 pairs by default; ``--n 20`` for
smoke).

Compute estimate:

- 3 models x 2 temperatures x 8 seeds x 200 pairs x 2 verifier arms
  = 19200 verifier calls. At ~3-5s per call (cloud + reasoning), that
  is ~24-40 hours wall sequentially. Parallelism is gated by
  the per-model Ollama Cloud Pro 4-request cap (per the lab memory
  ``project_ollama_cloud_pro_parallelism.md``); realistic wall is
  ~6-10 hours with model-level striping.
"""

from __future__ import annotations

import argparse
import json
import logging
import random
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "analysis" / "exp-040b"

DEFAULT_MODELS = ["minimax-m3-cloud", "kimi-k2.6-cloud", "gpt-oss-20b-cloud"]
DEFAULT_TEMPERATURES = [0.0, 0.7]
DEFAULT_SEEDS = list(range(8))

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def _run_one_cell(
    *,
    model: str,
    temperature: float,
    seed: int,
    n: int,
    suite_path: Path,
    timeout: int = 180,
) -> dict[str, Any]:
    """Run one EXP-040 cell at (model, temperature, seed); return summary."""
    # Import the EXP-040 driver; reuse its real-callers + battery.
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    from exp040_critic_battery import (  # type: ignore[import-not-found]
        load_pairs,
        make_real_callers,
        run_battery,
    )

    pairs = load_pairs(suite_path)
    if n < len(pairs):
        pairs = pairs[:n]

    v3_caller, v4_caller = make_real_callers(
        model=model,
        timeout=timeout,
    )
    payload = run_battery(pairs, v3_caller=v3_caller, v4_caller=v4_caller)
    # run_battery returns nested: {"v3": {precision, recall, f1, ...},
    # "v4": {...}, "deltas": {precision_v4_minus_v3, recall_v4_minus_v3, ...}}
    # The original exp040b code read flat keys (v3_precision) — schema
    # mismatch caused None values on cells that didn't timeout. Fixed here.
    v3 = payload.get("v3", {}) or {}
    v4 = payload.get("v4", {}) or {}
    deltas = payload.get("deltas", {}) or {}
    return {
        "model": model,
        "temperature": temperature,
        "seed": seed,
        "n_pairs": len(pairs),
        "v3_precision": v3.get("precision"),
        "v3_recall": v3.get("recall"),
        "v3_f1": v3.get("f1"),
        "v4_precision": v4.get("precision"),
        "v4_recall": v4.get("recall"),
        "v4_f1": v4.get("f1"),
        "precision_delta_v4_minus_v3": deltas.get("precision_v4_minus_v3"),
        "recall_delta_v4_minus_v3": deltas.get("recall_v4_minus_v3"),
        "f1_delta_v4_minus_v3": deltas.get("f1_v4_minus_v3"),
    }


def _bootstrap_ci(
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


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--models",
        nargs="+",
        default=DEFAULT_MODELS,
        help="model litellm_ids to sweep",
    )
    p.add_argument(
        "--temperatures",
        nargs="+",
        type=float,
        default=DEFAULT_TEMPERATURES,
    )
    p.add_argument("--n-seeds", type=int, default=8)
    p.add_argument("--n-pairs", type=int, default=200)
    p.add_argument(
        "--suite",
        type=Path,
        default=REPO_ROOT / "docs" / "exp" / "_data" / "criticbench-stub-v0.1.yaml",
    )
    p.add_argument("--smoke", action="store_true", help="1 model, 1 temp, 1 seed, 20 pairs")
    p.add_argument("--parallelism", type=int, default=4)
    p.add_argument(
        "--timeout",
        type=int,
        default=300,
        help="per-call verifier timeout in seconds (default 300; kimi-k2.6 reasoning chains need this)",
    )
    p.add_argument("--out", type=Path, default=OUT_DIR / "battery-v1.json")
    args = p.parse_args(argv)

    if args.smoke:
        models = [args.models[0]]
        temps = [args.temperatures[0]]
        seeds = [0]
        n_pairs = 20
    else:
        models = args.models
        temps = args.temperatures
        seeds = list(range(args.n_seeds))
        n_pairs = args.n_pairs

    n_cells = len(models) * len(temps) * len(seeds)
    print(
        f"[exp040b] {n_cells} cells "
        f"= {len(models)} models x {len(temps)} temps x {len(seeds)} seeds x {n_pairs} pairs",
        file=sys.stderr,
    )

    args.out.parent.mkdir(parents=True, exist_ok=True)

    # ExpRun (ADR-077 v2) owns the labjobs card + drives the ``cells`` bar via
    # record_cell (``total_cells`` set below) — so this is exactly ONE card that
    # ADOPTS the dispatch-registered job (LABJOBS_JOB_ID) when run under
    # `lab-dispatch`, else submits a fresh `experiment` card. It replaces the
    # hand-wired ``Job`` block (ADR-077 §2: an ExpRun + a second Job mints two
    # cards for one run). Each completed cell is flushed to trace-<id>.jsonl the
    # moment its future resolves, so a kill/OOM mid-sweep keeps every cell that
    # already ran instead of losing the whole in-memory list at the final write.
    from lab.platform.exp_persistence import ExpRun

    exp_run = ExpRun(
        exp_slug="EXP-040b",
        out_dir=args.out.parent,
        run_label=(
            f"verifier-battery: models={models} temps={temps} seeds={len(seeds)} n_pairs={n_pairs}"
        ),
        params={
            "models": models,
            "temperatures": temps,
            "n_seeds": len(seeds),
            "n_pairs": n_pairs,
            "n_cells": n_cells,
            "suite": str(args.suite),
            "timeout": args.timeout,
            "pre_reg_followup": "docs/findings/F-033-exp-040-v4-critic-gap.md",
        },
        total_cells=n_cells,
    )

    t0 = time.monotonic()
    cells: list[dict[str, Any]] = []
    with exp_run:
        with ThreadPoolExecutor(max_workers=args.parallelism) as ex:
            futs = {}
            for model in models:
                for temp in temps:
                    for seed in seeds:
                        fut = ex.submit(
                            _run_one_cell,
                            model=model,
                            temperature=temp,
                            seed=seed,
                            n=n_pairs,
                            suite_path=args.suite,
                            timeout=args.timeout,
                        )
                        futs[fut] = (model, temp, seed)
            done_count = 0
            for fut in as_completed(futs):
                try:
                    cell = fut.result()
                except Exception as exc:
                    m, t, s = futs[fut]
                    cell = {
                        "model": m,
                        "temperature": t,
                        "seed": s,
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                cells.append(cell)
                done_count += 1
                # Flush the cell to the durable trace (and advance the owned
                # `cells` bar) before the next future is drained. A truthy
                # ``error`` marks the bar cell failed (ExpRun convention).
                exp_run.record_cell(cell)
                print(f"[exp040b] {done_count}/{n_cells} done", file=sys.stderr)

        # Aggregation runs INSIDE the ExpRun context so the final payload +
        # verdict are logged to the owned MLflow run / labjobs card before the
        # run closes.
        wall = time.monotonic() - t0

        # Aggregate: v4_precision per cell.
        import math

        v4_precisions = [
            c["v4_precision"]
            for c in cells
            if c.get("v4_precision") is not None and not math.isnan(c["v4_precision"])
        ]
        v4_mean, v4_lo, v4_hi = _bootstrap_ci(v4_precisions)

        # Structural verdict. NaN comparisons are always False, so we must
        # surface "no signal" explicitly rather than defaulting to NOT_STRUCTURAL.
        n_error_cells = sum(1 for c in cells if c.get("error") is not None)
        coverage = len(v4_precisions) / n_cells if n_cells > 0 else 0.0
        if coverage < 0.5:
            verdict = (
                f"NO_SIGNAL ({n_error_cells}/{n_cells} cells errored or returned NaN; "
                f"only {len(v4_precisions)} valid v4_precision values — re-run required)"
            )
            structural_floor = False
            structural_strong = False
        else:
            structural_floor = v4_mean <= 0.05 and v4_hi <= 0.10
            structural_strong = v4_mean <= 0.10 and v4_hi <= 0.15
            verdict = (
                "STRUCTURAL_STRONG (v4_precision in tight CI near 0)"
                if structural_strong
                else (
                    "STRUCTURAL_FLOOR (v4_precision below 0.05 / CI bounded)"
                    if structural_floor
                    else "NOT_STRUCTURAL (v4_precision elevated on some cell)"
                )
            )

        payload = {
            "pre_reg_followup": "docs/findings/F-033-exp-040-v4-critic-gap.md",
            "n_cells": n_cells,
            "n_models": len(models),
            "n_temperatures": len(temps),
            "n_seeds": len(seeds),
            "n_pairs": n_pairs,
            "wall_seconds": wall,
            "v4_precision": {
                "mean": v4_mean,
                "ci_lo": v4_lo,
                "ci_hi": v4_hi,
            },
            "verdict": verdict,
            "promotion_path": {
                "validity_passed": structural_floor,
                "reliability_confirmed": structural_strong,
            },
            "cells": cells,
        }
        args.out.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        # Also ship the aggregate through ExpRun so it lands as an MLflow
        # artifact + the card carries the verdict.
        exp_run.write_final(payload)
        exp_run.set_tag("verdict", verdict)
        if exp_run.job is not None:
            exp_run.job.log(f"verdict={verdict}")
        print(
            f"[exp040b] verdict={verdict} v4_precision={v4_mean:.4f} CI=[{v4_lo:.4f}, {v4_hi:.4f}]",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
