#!/usr/bin/env python3
"""Recompute a resumed experiment's summary over its COMPLETE trace history.

A driver's ``analyze()`` summarizes only the cells the final invocation held in memory,
so after a resume the on-disk ``summary.json`` covers just that last tail (e.g. EXP-082's
summary covered 829 of 1600 cells). The per-cell data all survives across the run dir's
``trace-*.jsonl`` files. This tool feeds the full, deduped record set
(:func:`lab.platform.exp_persistence.merged_cells`) back through the driver's OWN
aggregator, so the summary reflects the whole design.

Usage:
    remerge_summary.py --exp exp-082 [--out analysis/exp-082] [--write]

Without ``--write`` it prints the coverage delta (cells in the merged set vs the cells
behind ``summary.json``) and a couple of headline stats, and writes nothing. With
``--write`` it writes ``summary-merged.json`` next to ``summary.json`` (never overwrites
the original). Read-only otherwise; no GPU, no model load — it only re-runs the pure
aggregation over records already on disk.

# LAB_GATES: exempt=labjobs reason=post-hoc analyzer over existing trace, no sweep cells
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from lab.platform.exp_persistence import merged_cells  # noqa: E402

#: exp slug -> how to re-aggregate it. ``fn`` is the driver's pure aggregator over a
#: ``records`` list; ``keys`` identifies a cell for dedup; ``kwargs`` mirrors the driver's
#: analysis defaults (bootstrap params affect CI width only, not the point estimates the
#: coverage fix is about); ``models`` passes the distinct model ids where the aggregator
#: needs them (EXP-082's ``analyze`` signature).
REGISTRY: dict[str, dict[str, Any]] = {
    "exp-080": {
        "module": "exp080_t2i_baseline",
        "fn": "_aggregate",
        "keys": ("model", "task_slug", "seed"),
        "kwargs": {"n_boot": 1000, "seed": 42},
    },
    "exp-081": {
        "module": "exp081_refine_loop",
        "fn": "_aggregate",
        "keys": ("arm", "task_slug", "seed"),
        "kwargs": {"n_boot": 1000, "seed": 42},
    },
    "exp-082": {
        "module": "exp082_metric_reliability",
        "fn": "analyze",
        "keys": ("model", "task_slug", "seed"),
        "kwargs": {"n_boot": 1000, "seed": 42, "cmmd": None},
        "wants_models": True,
    },
    "exp-084": {
        "module": "exp084_dllm_infill",
        "fn": "_aggregate",
        "keys": ("model", "config", "task_slug", "seed"),
        "kwargs": {"n_resamples": 8, "seed": 42},
    },
}


def _summary_cell_count(out: Path) -> int | None:
    """How many cells the existing summary.json was computed over, if discoverable."""
    p = out / "summary.json"
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text())
    except (OSError, ValueError):
        return None
    for k in ("n_cells", "n_scored", "n", "cells"):
        v = doc.get(k)
        if isinstance(v, int):
            return v
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--exp", required=True, choices=sorted(REGISTRY), help="experiment slug")
    ap.add_argument("--out", type=Path, default=None, help="run dir (default: analysis/<exp>)")
    ap.add_argument(
        "--config",
        type=Path,
        default=None,
        help="sweep config that defines the CURRENT design (default: "
        "conf/sweep/<exp>-*.yaml). Its seed list scopes the merge so cells from "
        "an abandoned different-design run (e.g. EXP-082's dropped 16-seed "
        "attempts) are excluded. Pass --no-config-filter to merge everything.",
    )
    ap.add_argument(
        "--no-config-filter",
        action="store_true",
        help="merge ALL trace cells regardless of design (rarely what you want)",
    )
    ap.add_argument("--write", action="store_true", help="write summary-merged.json")
    args = ap.parse_args(argv)

    spec = REGISTRY[args.exp]
    out = args.out or (REPO_ROOT / "analysis" / args.exp)
    if not out.is_dir():
        print(f"no run dir at {out}", file=sys.stderr)
        return 2

    records = merged_cells(out, spec["keys"])
    if not records:
        print(f"no completed cells found under {out}", file=sys.stderr)
        return 1

    # Scope to the current design's seeds. A run dir accumulates traces from EVERY run,
    # including abandoned attempts under a different config (EXP-082's 16-seed runs left
    # seed-8..15 cells that the current 8-seed design must NOT fold in — that is why a raw
    # merge over-counts). The seed list is the discriminator; models/prompts are stable.
    if not args.no_config_filter:
        cfg_path = args.config or next(
            iter(sorted((REPO_ROOT / "conf" / "sweep").glob(f"{args.exp}-*.yaml"))), None
        )
        if cfg_path and cfg_path.is_file():
            import yaml  # local: only needed here

            cfg = yaml.safe_load(cfg_path.read_text()) or {}
            design_seeds = {str(s) for s in (cfg.get("seeds") or [])}
            if design_seeds:
                before = len(records)
                records = [r for r in records if str(r.get("seed")) in design_seeds]
                dropped = before - len(records)
                if dropped:
                    print(
                        f"  config-scope ({cfg_path.name}, seeds={sorted(design_seeds, key=int)}): "
                        f"dropped {dropped} cells from other-design runs"
                    )
        else:
            print(
                f"  [warn] no config found to scope the merge ({args.exp}-*.yaml); "
                "merging all designs — pass --config or --no-config-filter to silence"
            )

    mod = importlib.import_module(spec["module"])
    agg: Callable[..., dict[str, Any]] = getattr(mod, spec["fn"])
    kwargs = dict(spec["kwargs"])
    call_args: list[Any] = [records]
    if spec.get("wants_models"):
        call_args.append(sorted({str(r["model"]) for r in records if "model" in r}))
    summary = agg(*call_args, **kwargs)

    prior = _summary_cell_count(out)
    print(
        f"{args.exp}: merged {len(records)} completed cells "
        f"(existing summary.json covered {prior if prior is not None else '?'})"
    )
    delta = (len(records) - prior) if prior is not None else None
    if delta:
        print(f"  => the re-merge adds {delta} cells the resumed summary missed")

    if args.write:
        merged = out / "summary-merged.json"
        merged.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
        print(f"  wrote {merged}")
    else:
        print("  (dry-run — pass --write to persist summary-merged.json)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
