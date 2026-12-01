# EXP_PERSISTENCE_EXEMPT  # one-shot finalizer; reads traces, writes probe-result.json
# LABJOBS_EXEMPT: < 5s aggregation; underlying runs already labjob-tracked
"""Merge EXP-046c traces into a canonical probe-result.json.

The EXP-046c runner is supposed to write probe-result.json on natural
completion, but every relay hit the 12h container timeout (pueue 290 +
294 + 297) and was killed mid-loop. The runs produced clean per-cell
trace.jsonl records but no final aggregate JSON. This script does the
aggregation post-hoc so ``scripts/exp046c_analyze.py`` has its
canonical input.

Reads every ``trace-*.jsonl`` under ``analysis/exp-046c/``, dedupes by
``(row_id, arm, seed)`` first-write-wins (per the EXP-046c row-level
identity rework), aggregates per-row pass^k per arm, runs the same
paired bootstrap the runner would have run, and writes the same JSON
schema. ``scripts/exp046c_analyze.py`` then reads the output as if the
runner had completed.

Usage::

    python scripts/exp046c_finalize.py
    python scripts/exp046c_analyze.py
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
TRACE_DIR = REPO_ROOT / "analysis" / "exp-046c"
OUT_PATH = TRACE_DIR / "probe-result.json"
CORPUS_PATH = REPO_ROOT / "analysis" / "exp-046" / "probe-corpus.jsonl"
DEFAULT_BOOTSTRAP_B = 5000

sys.path.insert(0, str(Path(__file__).resolve().parent))
from exp046c_contam_probe import (  # type: ignore[import-not-found]  # noqa: E402
    ARM_ORIG,
    ARM_PARAPHRASE,
    ARM_RENAME,
    CellResult,
    _bootstrap_paired_ci,
    _paired_delta_bootstrap,
    _pass_at_k_per_row,
    _per_stratum_delta,
    _verdict,
)


def _load_all_traces(trace_dir: Path) -> list[CellResult]:
    """Read every trace-*.jsonl under ``trace_dir`` and dedup by
    ``(row_id, arm, seed)`` first-write-wins. Returns the merged
    CellResult list."""
    paths = sorted(trace_dir.glob("trace-*.jsonl"))
    if not paths:
        raise SystemExit(f"no trace-*.jsonl found under {trace_dir}")
    print(f"[finalize] reading {len(paths)} trace files", file=sys.stderr)
    seen: set[tuple[str, str, int]] = set()
    cells: list[CellResult] = []
    legacy_skipped = 0
    for path in paths:
        with path.open(encoding="utf-8") as f:
            for raw in f:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    obj = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if obj.get("_event"):
                    continue
                row_id = obj.get("row_id")
                arm = obj.get("arm")
                seed = obj.get("seed")
                if not isinstance(row_id, str):
                    legacy_skipped += 1
                    continue
                if not isinstance(seed, int) or arm not in {
                    ARM_ORIG,
                    ARM_PARAPHRASE,
                    ARM_RENAME,
                }:
                    continue
                key = (row_id, arm, seed)
                if key in seen:
                    continue
                seen.add(key)
                cells.append(
                    CellResult(
                        row_id=row_id,
                        task_slug=str(obj.get("task_slug", "?")),
                        seed=seed,
                        category=str(obj.get("category", "?")),
                        arm=arm,
                        verified=bool(obj.get("verified", False)),
                        status=str(obj.get("status", "unknown")),
                        elapsed_ms=int(obj.get("elapsed_ms", 0)),
                        proof=str(obj.get("proof", "")),
                        error=obj.get("error"),
                    )
                )
    if legacy_skipped:
        print(
            f"[finalize] WARNING: skipped {legacy_skipped} legacy slug-only records",
            file=sys.stderr,
        )
    print(f"[finalize] merged {len(cells)} unique cells", file=sys.stderr)
    return cells


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--trace-dir", type=Path, default=TRACE_DIR)
    p.add_argument("--out", type=Path, default=OUT_PATH)
    p.add_argument("--corpus", type=Path, default=CORPUS_PATH)
    p.add_argument("--bootstrap-B", type=int, default=DEFAULT_BOOTSTRAP_B)
    p.add_argument(
        "--include-rename",
        action="store_true",
        default=True,
        help="include variable_rename arm if present",
    )
    args = p.parse_args(argv)

    cells = _load_all_traces(args.trace_dir)
    arms = [ARM_ORIG, ARM_PARAPHRASE]
    if args.include_rename and any(c.arm == ARM_RENAME for c in cells):
        arms.append(ARM_RENAME)

    # Per-arm pass^k per row + marginal CI.
    pk_orig = _pass_at_k_per_row(cells, ARM_ORIG)
    pk_para = _pass_at_k_per_row(cells, ARM_PARAPHRASE)
    pk_rename = _pass_at_k_per_row(cells, ARM_RENAME) if ARM_RENAME in arms else {}

    def _arm_summary(pk_map: dict[str, float]) -> dict[str, float]:
        vals = list(pk_map.values())
        if not vals:
            nan = float("nan")
            return {"n_rows": 0.0, "pass_at_k": nan, "ci_lo": nan, "ci_hi": nan}
        m, lo, hi = _bootstrap_paired_ci(vals, b=args.bootstrap_B)
        return {"n_rows": float(len(vals)), "pass_at_k": m, "ci_lo": lo, "ci_hi": hi}

    arm_summary: dict[str, dict[str, float]] = {
        ARM_ORIG: _arm_summary(pk_orig),
        ARM_PARAPHRASE: _arm_summary(pk_para),
    }
    if ARM_RENAME in arms:
        arm_summary[ARM_RENAME] = _arm_summary(pk_rename)

    # H1 paired-bootstrap on |Δ orig - paraphrase|.
    primary = _paired_delta_bootstrap(pk_orig, pk_para, b=args.bootstrap_B)
    primary_verdict = _verdict(primary["abs_delta_mean"], primary["abs_delta_ci_hi"])

    secondary: dict[str, Any] | None = None
    if ARM_RENAME in arms and pk_rename:
        sec = _paired_delta_bootstrap(pk_orig, pk_rename, b=args.bootstrap_B)
        secondary = dict(sec)
        secondary["verdict_observational"] = _verdict(sec["abs_delta_mean"], sec["abs_delta_ci_hi"])

    per_stratum_para = _per_stratum_delta(cells, ARM_ORIG, ARM_PARAPHRASE)
    per_stratum_rename = (
        _per_stratum_delta(cells, ARM_ORIG, ARM_RENAME) if ARM_RENAME in arms else {}
    )

    # Build the same payload shape the runner would have written.
    payload: dict[str, Any] = {
        "pre_reg": "docs/exp/EXP-046c-l1-contamination-probe.md",
        "model": "deepseek-r1-7b",
        "n_pairs": len({c.row_id for c in cells}),
        "n_seeds": 8,
        "k_implied": 8,
        "arms": arms,
        "bootstrap_B": args.bootstrap_B,
        "wall_seconds": 0.0,  # not meaningful for a post-hoc merge
        "run_id": "merged-traces",
        "trace_path": str(args.trace_dir.relative_to(REPO_ROOT)) + "/trace-*.jsonl",
        "corpus_path": str(args.corpus.relative_to(REPO_ROOT)),
        "arm_pass_at_k": arm_summary,
        "h1_primary_orig_vs_paraphrase": {
            **primary,
            "h1_ceiling": 0.10,
            "verdict": primary_verdict,
        },
        "h2_secondary_orig_vs_rename": secondary,
        "per_stratum_orig_vs_paraphrase": per_stratum_para,
        "per_stratum_orig_vs_rename": per_stratum_rename,
        "finalized_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "finalized_from_traces": [
            str(p.relative_to(REPO_ROOT)) for p in sorted(args.trace_dir.glob("trace-*.jsonl"))
        ],
        "cells": [
            {
                "row_id": c.row_id,
                "task_slug": c.task_slug,
                "seed": c.seed,
                "arm": c.arm,
                "category": c.category,
                "verified": c.verified,
                "status": c.status,
                "elapsed_ms": c.elapsed_ms,
                "error": c.error,
            }
            for c in cells
        ],
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2, sort_keys=False, default=str))
    print(
        f"[finalize] wrote {args.out} "
        f"(n_pairs={payload['n_pairs']}, "
        f"|Δ|={primary['abs_delta_mean']:.4f}, "
        f"CI_upper={primary['abs_delta_ci_hi']:.4f}, "
        f"verdict={primary_verdict})",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
