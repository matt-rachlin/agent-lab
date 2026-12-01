#!/usr/bin/env python3
"""EXP-057 query-rewriting value-gate — PURE offline analyzer (CF-03).

Referenced by ``docs/exp/EXP-057-query-rewriting-quality.md`` §Reproduction
step 6. This is the analysis leg only: it reads whatever the EXP-057 sweep
(``scripts/exp057_query_rewriting.py``) already recorded and re-derives the
per-arm / per-hypothesis readout. It runs **no model, opens no GPU, dispatches
nothing** — dispatching EXP-057 is the scheduled compute run, not this script.

What it reads (in priority order, first hit wins), all offline:

1. ``--in`` explicit path(s)/glob — a driver final-payload JSON
   (``rewrite-quality*.json``, carries ``cells`` + ``aggregate``), an ExpRun
   trace (``trace-*.jsonl``, one full cell per line), or a directory holding
   either.
2. The default run dir ``analysis/exp-057``: the final payload JSON, else the
   newest ExpRun ``trace-*.jsonl``.
3. Optionally, MLflow run params/metrics for the EXP-057 run (``--mlflow``),
   read best-effort — a down/absent MLflow is noted, never faked.

If **no** EXP-057 cells are on disk (the expected state until the GPU run
happens), it prints ``no EXP-057 run recorded yet`` and exits 0 — cleanly, so a
scheduler can call it as a readiness probe.

What it emits (per EXP-057 §Hypotheses, ADR-004 discipline):

* per-arm mean recall@10 (the retrieval metric),
* paired-bootstrap 95% CI on each rewrite arm's lift over arm ``a`` (``raw``)
  — the H1 (≥5pp) / H3 (≥3pp) gates,
* per-stratum lift (H6 — no per-query-type collapse),
* per-arm rewrite-failure rate (kill-criterion telemetry),
* per-arm retrieval fan-out (``n_retrievals`` — the compute/cost proxy) and
  latency/cost columns *iff* the sweep recorded them (else marked
  ``not recorded`` — this analyzer never invents a number).

The checkpoint JSON (``checkpoint-*.json``) is deliberately NOT a cell source:
ExpRun checkpoints store reduced per-cell summaries (no ``arm`` / ``recall_at_10``),
so arm-level analysis requires the trace or the final payload. A checkpoint is
read only for run metadata / progress when nothing richer exists.

Usage:
    python scripts/exp057_analyze.py                       # default run dir
    python scripts/exp057_analyze.py --in analysis/exp-057
    python scripts/exp057_analyze.py --in 'mlflow-runs/exp057-*' \
        --out docs/exp/_results/exp057-readout.md
    python scripts/exp057_analyze.py --json                # machine-readable

Exit codes: 0 = readout emitted OR no run recorded (both are clean); 2 = a
requested ``--in`` path matched files but none held usable EXP-057 cells.

# LAB_GATES: exempt=labjobs reason=sub-second offline analyzer, no model/GPU/dispatch
# EXP_PERSISTENCE_EXEMPT: pure analyzer over already-recorded ExpRun output;
#   the ExpRun-bearing dispatch is scripts/exp057_query_rewriting.py.
"""

from __future__ import annotations

import argparse
import glob
import json
import random
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

# EXP-057 pre-registered gates (docs/exp/EXP-057-query-rewriting-quality.md
# §Hypotheses) — mirrored from scripts/exp057_query_rewriting.py so the analyzer
# and the driver score the same bar.
H1_LIFT_GATE = 0.05
H3_LIFT_GATE = 0.03
BOOT_B = 5000
BOOT_SEED = 20260708

#: arm code -> rewrite mode (matches the driver's ARM_MODE).
ARM_MODE = {"a": "raw", "b": "hyde", "c": "multi_query", "d": "both"}

DEFAULT_RUN_DIR = Path("analysis/exp-057")


# ---------------------------------------------------------------------------
# Cell loading — offline, from the driver's recorded artifacts
# ---------------------------------------------------------------------------


def _iter_input_files(patterns: list[str]) -> list[Path]:
    """Expand globs/paths/dirs into concrete files, newest first."""
    out: list[Path] = []
    for pat in patterns:
        p = Path(pat)
        if p.is_dir():
            out.extend(sorted(p.glob("rewrite-quality*.json")))
            out.extend(sorted(p.glob("trace-*.jsonl")))
            out.extend(sorted(p.glob("checkpoint-*.json")))
        else:
            out.extend(Path(m) for m in glob.glob(pat))
    # De-dup, preserve richest-first ordering: final JSON, then traces.
    seen: set[Path] = set()
    ordered: list[Path] = []
    for p in out:
        if p in seen or not p.exists():
            continue
        seen.add(p)
        ordered.append(p)
    return ordered


def _is_full_cell(rec: Any) -> bool:
    return isinstance(rec, dict) and "arm" in rec and ("recall_at_10" in rec or "recall@10" in rec)


def _cells_from_final_json(path: Path) -> list[dict[str, Any]]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(doc, dict) and isinstance(doc.get("cells"), list):
        return [c for c in doc["cells"] if _is_full_cell(c)]
    if isinstance(doc, list):
        return [c for c in doc if _is_full_cell(c)]
    return []


def _cells_from_trace(path: Path) -> list[dict[str, Any]]:
    cells: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if _is_full_cell(rec):
            cells.append(rec)
    return cells


def load_cells(patterns: list[str]) -> tuple[list[dict[str, Any]], Path | None, list[Path]]:
    """Return (cells, source_file, scanned_files). First source with usable
    full cells wins (final JSON preferred over trace)."""
    files = _iter_input_files(patterns)
    for path in files:
        if path.suffix == ".json" and path.name.startswith("rewrite-quality"):
            cells = _cells_from_final_json(path)
        elif path.suffix == ".jsonl" and path.name.startswith("trace-"):
            cells = _cells_from_trace(path)
        elif path.suffix == ".json":
            # A bare list/obj JSON that might carry cells; try it.
            cells = _cells_from_final_json(path)
        else:
            cells = []
        if cells:
            return cells, path, files
    return [], None, files


# ---------------------------------------------------------------------------
# Stats — paired percentile bootstrap (ADR-004), mirrors the driver
# ---------------------------------------------------------------------------


def bootstrap_paired_ci(
    deltas: list[float], *, b: int = BOOT_B, seed: int = BOOT_SEED
) -> tuple[float, float, float]:
    """(mean, ci_lo, ci_hi) of per-query paired deltas via percentile bootstrap.

    Same recipe as ``exp057_query_rewriting.bootstrap_paired_ci`` (B=5000) so the
    analyzer reproduces the driver's gate exactly.
    """
    rng = random.Random(seed)
    n = len(deltas)
    if n == 0:
        return float("nan"), float("nan"), float("nan")
    mean = statistics.mean(deltas)
    boots: list[float] = []
    for _ in range(b):
        sample = [deltas[rng.randrange(n)] for _ in range(n)]
        boots.append(statistics.mean(sample))
    boots.sort()
    return mean, boots[int(0.025 * b)], boots[int(0.975 * b) - 1]


def _recall(cell: dict[str, Any]) -> float:
    v = cell.get("recall_at_10", cell.get("recall@10"))
    return float(v) if v is not None else 0.0


def _arm(cell: dict[str, Any]) -> str:
    return str(cell.get("arm"))


def _slug(cell: dict[str, Any]) -> str:
    return str(cell.get("slug") or cell.get("task_slug") or "")


def _stratum(cell: dict[str, Any]) -> str:
    return str(cell.get("stratum") or cell.get("category") or "_")


def _first_recorded(cells: list[dict[str, Any]], *keys: str) -> tuple[str, list[float]]:
    """Collect a numeric metric under the first key any cell records.

    Returns (key_used, values). Empty values + key ``""`` when no cell recorded
    any of ``keys`` — the caller reports ``not recorded`` rather than 0.
    """
    for key in keys:
        vals = [float(c[key]) for c in cells if isinstance(c.get(key), (int, float))]
        if vals:
            return key, vals
    return "", []


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------


def analyze(cells: list[dict[str, Any]]) -> dict[str, Any]:
    arms = sorted({_arm(c) for c in cells}, key=lambda a: (a != "a", a))

    # (arm, slug) -> mean recall across seeds.
    by_arm_query: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    strata_of: dict[str, str] = {}
    for c in cells:
        by_arm_query[_arm(c)][_slug(c)].append(_recall(c))
        strata_of[_slug(c)] = _stratum(c)
    arm_query_mean: dict[str, dict[str, float]] = {
        arm: {slug: statistics.mean(v) for slug, v in qd.items()}
        for arm, qd in by_arm_query.items()
    }

    # Per-arm summary: recall@10, rewrite-failure rate, fan-out, latency, cost.
    per_arm: dict[str, dict[str, Any]] = {}
    for arm in arms:
        acells = [c for c in cells if _arm(c) == arm]
        qmeans = list(arm_query_mean.get(arm, {}).values())
        fails = [1.0 if c.get("rewrite_failed") else 0.0 for c in acells]
        _fanout_key, fanout = _first_recorded(acells, "n_retrievals")
        lat_key, lat = _first_recorded(acells, "latency_ms", "elapsed_ms", "wall_ms")
        cost_key, cost = _first_recorded(acells, "cost_usd", "cost", "llm_cost_usd")
        per_arm[arm] = {
            "mode": ARM_MODE.get(arm, arm),
            "n_cells": len(acells),
            "n_queries": len(qmeans),
            "recall_at_10_mean": statistics.mean(qmeans) if qmeans else float("nan"),
            "rewrite_failure_rate": statistics.mean(fails) if fails else 0.0,
            "n_retrievals_mean": statistics.mean(fanout) if fanout else None,
            "latency_ms_mean": (statistics.mean(lat) if lat else None),
            "latency_recorded": bool(lat),
            "cost_usd_total": (sum(cost) if cost else None),
            "cost_recorded": bool(cost),
            "_lat_key": lat_key,
            "_cost_key": cost_key,
        }

    # Paired lift over arm 'a' (raw), per query present in both arms.
    a_means = arm_query_mean.get("a", {})
    per_arm_lift: dict[str, dict[str, Any]] = {}
    for arm in arms:
        if arm == "a":
            continue
        b_means = arm_query_mean.get(arm, {})
        common = sorted(set(a_means) & set(b_means))
        deltas = [b_means[s] - a_means[s] for s in common]
        mean_lift, ci_lo, ci_hi = bootstrap_paired_ci(deltas)
        per_arm_lift[arm] = {
            "mode": ARM_MODE.get(arm, arm),
            "n_paired": len(common),
            "mean_lift": mean_lift,
            "ci95_lo": ci_lo,
            "ci95_hi": ci_hi,
            "meets_h1": bool(common) and (mean_lift >= H1_LIFT_GATE) and (ci_lo > 0.0),
            "meets_h3": bool(common) and (mean_lift >= H3_LIFT_GATE) and (ci_lo > 0.0),
        }

    # H1 verdict + winning arm.
    winners = [a for a, v in per_arm_lift.items() if v["meets_h1"]]
    best: str | None
    if winners:
        best = max(winners, key=lambda a: per_arm_lift[a]["mean_lift"])
        h1_pass = True
    else:
        best = (
            max(per_arm_lift, key=lambda a: per_arm_lift[a]["mean_lift"]) if per_arm_lift else None
        )
        h1_pass = False

    # H6: per-stratum lift for the H1-winning (or best) rewrite arm vs arm 'a'.
    per_stratum: dict[str, dict[str, Any]] = {}
    h6_all_nonneg: bool | None = None
    if best is not None:
        b_means = arm_query_mean.get(best, {})
        by_stratum: dict[str, list[float]] = defaultdict(list)
        for slug in sorted(set(a_means) & set(b_means)):
            by_stratum[strata_of.get(slug, "_")].append(b_means[slug] - a_means[slug])
        h6_all_nonneg = True
        for stratum, deltas in sorted(by_stratum.items()):
            mean_lift, ci_lo, ci_hi = bootstrap_paired_ci(deltas)
            nonneg = mean_lift >= 0.0
            h6_all_nonneg = h6_all_nonneg and nonneg
            per_stratum[stratum] = {
                "n": len(deltas),
                "mean_lift": mean_lift,
                "ci95_lo": ci_lo,
                "ci95_hi": ci_hi,
                "nonneg": nonneg,
            }

    return {
        "exp": "EXP-057",
        "n_cells": len(cells),
        "arms": arms,
        "h1_gate": H1_LIFT_GATE,
        "h3_gate": H3_LIFT_GATE,
        "h1_verdict": "PASS" if h1_pass else "FAIL",
        "h1_winning_arm": best,
        "h6_arm": best,
        "h6_all_strata_nonneg": h6_all_nonneg,
        "per_arm": per_arm,
        "per_arm_lift": per_arm_lift,
        "per_stratum": per_stratum,
    }


# ---------------------------------------------------------------------------
# MLflow (best-effort, fail-soft) — never fabricated
# ---------------------------------------------------------------------------


def mlflow_lookup(exp_slug: str) -> dict[str, Any]:
    """Best-effort read of the newest EXP-057 MLflow run's params/metrics.

    Returns ``{"available": False, "reason": ...}`` when MLflow is absent /
    unreachable / has no matching run — the readout notes the gap rather than
    inventing metrics.
    """
    try:
        import os

        import mlflow
    except Exception as exc:  # pragma: no cover - env-dependent
        return {"available": False, "reason": f"mlflow import failed: {exc}"}
    uri = os.environ.get("LAB_MLFLOW_URL")
    try:
        if uri:
            mlflow.set_tracking_uri(uri)
        client = mlflow.tracking.MlflowClient()
        exp = client.get_experiment_by_name(exp_slug)
        if exp is None:
            return {"available": False, "reason": f"no MLflow experiment {exp_slug!r}"}
        runs = client.search_runs([exp.experiment_id], order_by=["attributes.start_time DESC"])
        if not runs:
            return {"available": False, "reason": f"no runs under experiment {exp_slug!r}"}
        r = runs[0]
        return {
            "available": True,
            "run_id": r.info.run_id,
            "status": r.info.status,
            "params": dict(r.data.params),
            "metrics": dict(r.data.metrics),
        }
    except Exception as exc:  # pragma: no cover - server-dependent
        return {"available": False, "reason": f"mlflow query failed: {exc}"}


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _fmt(x: float | None, spec: str = ".4f") -> str:
    if x is None or (isinstance(x, float) and x != x):  # None or NaN
        return "n/a"
    return format(x, spec)


def render_md(agg: dict[str, Any], *, source: Path, mlflow_info: dict[str, Any]) -> str:
    lines = [
        "# EXP-057 — query-rewriting value gate (offline analyzer readout)",
        "",
        f"- Source: `{source}` — {agg['n_cells']} recorded cells",
        f"- Arms: {', '.join(agg['arms'])}  (a=raw control)",
        f"- Gates: H1 ≥ {agg['h1_gate']:+.2f} lift w/ CI_lo > 0; H3 ≥ {agg['h3_gate']:+.2f}",
        "",
        "## H1 (best rewrite arm lifts recall@10 ≥ 5pp)",
        "",
        f"**{agg['h1_verdict']}** — winning arm `{agg['h1_winning_arm']}`.",
        "",
        "## Per-arm summary",
        "",
        "| arm | mode | n_q | recall@10 | rewrite-fail rate | retrievals/q | "
        "latency (ms) | cost (USD) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for arm in agg["arms"]:
        v = agg["per_arm"][arm]
        fanout = (
            _fmt(v["n_retrievals_mean"], ".2f") if v["n_retrievals_mean"] is not None else "n/a"
        )
        lat = _fmt(v["latency_ms_mean"], ".1f") if v["latency_recorded"] else "not recorded"
        cost = _fmt(v["cost_usd_total"], ".4f") if v["cost_recorded"] else "not recorded"
        lines.append(
            f"| {arm} | `{v['mode']}` | {v['n_queries']} | "
            f"{_fmt(v['recall_at_10_mean'])} | {_fmt(v['rewrite_failure_rate'], '.3f')} | "
            f"{fanout} | {lat} | {cost} |"
        )

    lines += [
        "",
        "## Paired lift over arm `a` (raw) — H1 / H3",
        "",
        "| arm | mode | n_paired | mean lift | 95% CI | H1 (≥5pp) | H3 (≥3pp) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for arm, v in agg["per_arm_lift"].items():
        lines.append(
            f"| {arm} | `{v['mode']}` | {v['n_paired']} | {_fmt(v['mean_lift'], '+.4f')} | "
            f"[{_fmt(v['ci95_lo'], '+.4f')}, {_fmt(v['ci95_hi'], '+.4f')}] | "
            f"{'PASS' if v['meets_h1'] else '—'} | {'PASS' if v['meets_h3'] else '—'} |"
        )

    if agg["per_stratum"]:
        lines += [
            "",
            f"## H6 (no per-stratum collapse) — arm `{agg['h6_arm']}` vs `a`",
            "",
            f"All strata non-negative: **{agg['h6_all_strata_nonneg']}**",
            "",
            "| stratum | n | mean lift | 95% CI | ≥0 |",
            "| --- | --- | --- | --- | --- |",
        ]
        for stratum, v in agg["per_stratum"].items():
            lines.append(
                f"| {stratum} | {v['n']} | {_fmt(v['mean_lift'], '+.4f')} | "
                f"[{_fmt(v['ci95_lo'], '+.4f')}, {_fmt(v['ci95_hi'], '+.4f')}] | "
                f"{'yes' if v['nonneg'] else 'NO'} |"
            )

    lines += ["", "## MLflow run", ""]
    if mlflow_info.get("available"):
        lines.append(f"- run_id: `{mlflow_info['run_id']}` (status {mlflow_info['status']})")
        if mlflow_info.get("metrics"):
            lines.append(f"- metrics: `{json.dumps(mlflow_info['metrics'], sort_keys=True)}`")
    else:
        lines.append(f"- unavailable — {mlflow_info.get('reason', 'not queried')}")
    lines.append("")
    lines.append(
        "> Analyzer note: latency/cost columns read only what the sweep recorded; "
        "`not recorded` means the driver did not log the field — no value is imputed."
    )
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--in",
        dest="inputs",
        nargs="+",
        default=[str(DEFAULT_RUN_DIR)],
        help="path(s)/glob(s) to EXP-057 recorded output (dir, trace-*.jsonl, or final JSON)",
    )
    ap.add_argument(
        "--out", type=Path, default=None, help="write markdown readout here (else stdout)"
    )
    ap.add_argument("--json", action="store_true", help="emit the machine-readable aggregate JSON")
    ap.add_argument("--mlflow", action="store_true", help="also query MLflow (best-effort)")
    args = ap.parse_args(argv)

    cells, source, scanned = load_cells(args.inputs)
    if not cells:
        if scanned:
            print(
                "no EXP-057 run recorded yet — scanned "
                f"{len(scanned)} file(s) under {args.inputs}, none held usable cells "
                "(arm + recall@10). The EXP-057 sweep is the scheduled GPU run "
                "(scripts/exp057_query_rewriting.py); dispatch it first.",
            )
            # Exit 2 only if the user pointed --in at concrete files that existed
            # but were unusable; the default-dir empty case is a clean 0.
            return 2 if args.inputs != [str(DEFAULT_RUN_DIR)] else 0
        print(f"no EXP-057 run recorded yet — nothing on disk under {args.inputs}.")
        return 0

    assert source is not None
    agg = analyze(cells)
    mlflow_info = (
        mlflow_lookup("EXP-057")
        if args.mlflow
        else {"available": False, "reason": "not queried (pass --mlflow)"}
    )

    if args.json:
        print(
            json.dumps({"source": str(source), "mlflow": mlflow_info, **agg}, indent=2, default=str)
        )
        return 0

    md = render_md(agg, source=source, mlflow_info=mlflow_info)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(md, encoding="utf-8")
        print(f"wrote {args.out}  (source: {source}, {agg['n_cells']} cells)")
    else:
        print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
