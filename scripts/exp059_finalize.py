# EXP_PERSISTENCE_EXEMPT  # one-shot finalizer; reads traces, writes probe-result.json
# LABJOBS_EXEMPT: < 5s aggregation; underlying runs already labjob-tracked
"""Merge EXP-059 traces into a canonical probe-result.json.

Mirrors ``scripts/exp046c_finalize.py``. The EXP-059 runs hit the 12h
container cap repeatedly and the chmod-broken trace
``trace-32bf87ae7182.jsonl`` (1296 future_error cells from pueue 303
before the perms drift was caught) is explicitly EXCLUDED. The kill
criterion in the pre-reg fired at n=35 paired rows so n=80 was never
reached; this finalizer produces the partial-data canonical artifact
for F-040 to cite.

Usage::

    python scripts/exp059_finalize.py
    python scripts/exp059_analyze.py
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
TRACE_DIR = REPO_ROOT / "analysis" / "exp-059"
OUT_PATH = TRACE_DIR / "probe-result.json"
CORPUS_PATH = REPO_ROOT / "analysis" / "exp-046" / "probe-corpus.jsonl"

# trace-32bf87ae7182.jsonl is the chmod-broken pueue 303 trace (1296
# future_error cells). NEVER merge it — the dedup would treat those
# (row,system,arm,seed) tuples as "done" and a resume would skip them.
EXCLUDE_TRACES: frozenset[str] = frozenset({"trace-32bf87ae7182.jsonl"})

sys.path.insert(0, str(Path(__file__).resolve().parent))
from exp059_iterated_debate import (  # type: ignore[import-not-found]  # noqa: E402
    ALL_ARMS,
    ALL_SYSTEMS,
    ARM_ORIG,
    ARM_PARAPHRASE,
    SYSTEM_BASELINE,
    SYSTEM_DEBATE,
    SYSTEM_EQUAL_COMPUTE,
    CellResult,
    _pass_at_k_per_row_per_system,
    _verdict,
)


def _load_all_traces(trace_dir: Path) -> list[CellResult]:
    """Read every trace-*.jsonl except the excluded ones; dedup by
    ``(row_id, system, arm, seed)`` first-write-wins. future_error
    cells are dropped at load time (they reflect prior-run infra
    failures, not real verdicts on the cell)."""
    paths = sorted(p for p in trace_dir.glob("trace-*.jsonl") if p.name not in EXCLUDE_TRACES)
    if not paths:
        raise SystemExit(f"no trace-*.jsonl found under {trace_dir} (after exclusions)")
    print(
        f"[finalize] reading {len(paths)} trace files (excluded {sorted(EXCLUDE_TRACES)})",
        file=sys.stderr,
    )
    seen: set[tuple[str, str, str, int]] = set()
    cells: list[CellResult] = []
    dropped_future_error = 0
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
                if obj.get("status") == "future_error":
                    dropped_future_error += 1
                    continue
                row_id = obj.get("row_id")
                system = obj.get("system")
                arm = obj.get("arm")
                seed = obj.get("seed")
                if not isinstance(row_id, str) or not isinstance(system, str):
                    continue
                if system not in ALL_SYSTEMS or arm not in ALL_ARMS or not isinstance(seed, int):
                    continue
                key = (row_id, system, arm, seed)
                if key in seen:
                    continue
                seen.add(key)
                cells.append(
                    CellResult(
                        row_id=row_id,
                        task_slug=str(obj.get("task_slug", "?")),
                        seed=seed,
                        category=str(obj.get("category", "?")),
                        system=system,
                        arm=arm,
                        verified=bool(obj.get("verified", False)),
                        status=str(obj.get("status", "unknown")),
                        elapsed_ms=int(obj.get("elapsed_ms", 0)),
                        proof=str(obj.get("proof", "")),
                        error=obj.get("error"),
                        debate_winner_idx=obj.get("debate_winner_idx"),
                        debate_amplification_warning=obj.get("debate_amplification_warning"),
                        debate_family_overlap=obj.get("debate_family_overlap"),
                        debate_rounds_disagreement=obj.get("debate_rounds_disagreement"),
                        attempts_verified=obj.get("attempts_verified"),
                        lm_calls=int(obj.get("lm_calls", 0)),
                    )
                )
    if dropped_future_error:
        print(
            f"[finalize] dropped {dropped_future_error} future_error cells from valid traces",
            file=sys.stderr,
        )
    print(f"[finalize] merged {len(cells)} unique valid cells", file=sys.stderr)
    return cells


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--trace-dir", type=Path, default=TRACE_DIR)
    p.add_argument("--out", type=Path, default=OUT_PATH)
    p.add_argument("--corpus", type=Path, default=CORPUS_PATH)
    p.add_argument("--bootstrap-B", type=int, default=5000)
    args = p.parse_args(argv)

    cells = _load_all_traces(args.trace_dir)
    systems = list(ALL_SYSTEMS)
    arms = list(ALL_ARMS)

    # Build the same payload shape the runner would have written; the
    # exp059 analyzer reads probe-result.json["cells"] and recomputes
    # everything, so a minimal envelope is enough.
    payload: dict[str, Any] = {
        "pre_reg": "docs/exp/EXP-059-iterated-debate-vs-theorem-prover.md",
        "baseline_model": "deepseek-r1-7b",
        "debater_models": ["deepseek-r1-7b", "qwen2.5-7b-instruct", "llama3.1-8b"],
        "n_rows": len({c.row_id for c in cells}),
        "n_seeds": 4,
        "arms": arms,
        "systems": systems,
        "bootstrap_B": args.bootstrap_B,
        "wall_seconds": 0.0,
        "run_id": "merged-traces",
        "trace_path": str(args.trace_dir.relative_to(REPO_ROOT)) + "/trace-*.jsonl",
        "corpus_path": str(args.corpus.relative_to(REPO_ROOT)),
        "finalized_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "finalized_from_traces": [
            str(p.relative_to(REPO_ROOT))
            for p in sorted(args.trace_dir.glob("trace-*.jsonl"))
            if p.name not in EXCLUDE_TRACES
        ],
        "excluded_traces": sorted(EXCLUDE_TRACES),
        "cells": [
            {
                "row_id": c.row_id,
                "task_slug": c.task_slug,
                "seed": c.seed,
                "system": c.system,
                "arm": c.arm,
                "category": c.category,
                "verified": c.verified,
                "status": c.status,
                "elapsed_ms": c.elapsed_ms,
                "error": c.error,
                "debate_winner_idx": c.debate_winner_idx,
                "debate_amplification_warning": c.debate_amplification_warning,
                "debate_family_overlap": c.debate_family_overlap,
                "debate_rounds_disagreement": c.debate_rounds_disagreement,
                "attempts_verified": c.attempts_verified,
                "lm_calls": c.lm_calls,
            }
            for c in cells
        ],
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2, sort_keys=False, default=str))

    # Compact summary
    po_a = _pass_at_k_per_row_per_system(cells, system=SYSTEM_DEBATE, arm=ARM_ORIG)
    po_b = _pass_at_k_per_row_per_system(cells, system=SYSTEM_BASELINE, arm=ARM_ORIG)
    po_c = _pass_at_k_per_row_per_system(cells, system=SYSTEM_EQUAL_COMPUTE, arm=ARM_ORIG)
    print(
        f"[finalize] wrote {args.out} (n_pairs={payload['n_rows']}, "
        f"per-system orig pass^k: "
        f"debate={sum(po_a.values()) / max(1, len(po_a)):.4f}, "
        f"baseline={sum(po_b.values()) / max(1, len(po_b)):.4f}, "
        f"x7={sum(po_c.values()) / max(1, len(po_c)):.4f})",
        file=sys.stderr,
    )
    _ = (po_a, po_b, po_c, ARM_PARAPHRASE, _verdict)  # quiet unused-import warnings
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
