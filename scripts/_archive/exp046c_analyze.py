# EXP_PERSISTENCE_EXEMPT  # TODO 2026-06-22: one-shot analyzer; migrate to lab.platform.exp_persistence.ExpRun if it grows a cell loop.
# LABJOBS_EXEMPT: post-sweep aggregator (<1s on the cell-level JSON;
# the underlying EXP-046c probe already labjob-tracked its own progress).
"""Post-run analyzer for EXP-046c (L1 contamination probe for F-038).

Reads ``analysis/exp-046c/probe-result.json`` (the output of
``scripts/exp046c_contam_probe.py``) and produces:

- **H1 verdict** (the only pre-registered gate per the EXP-046c pre-reg
  ``## Verdict`` table): paired |Δ pass^k| between ``orig`` and
  ``paraphrase_informal`` arms, with B=5000 paired bootstrap over the
  (task_slug, seed) paired grid.

    * **PASS**: point estimate ``|Δ| < 0.10`` AND ``CI_upper(|Δ|) < 0.10``.
      F-038 promotes raw → validity_passed (ADR-008), importance 5 → 7;
      contamination caveat lifts.
    * **FAIL**: point estimate ``|Δ| ≥ 0.10`` OR ``CI_upper(|Δ|) ≥ 0.10``
      with point ≥ 0.10. F-038 contamination caveat made permanent;
      importance stays 5.
    * **INCONCLUSIVE**: point ``< 0.10`` but ``CI_upper ≥ 0.10``. n
      insufficient; re-dispatch at n=600+ OR accept the cap.

- **Secondary observational reports** (NOT gates, per pre-reg §Secondary):
    * Per-stratum Δ pass^k breakdown (algebra / competition /
      numbertheory / induction / other).
    * Per-perturbation-type Δ (paraphrase_informal vs variable_rename
      separately).
    * Per-seed dispersion of the per-arm pass rate.
    * Error-class breakdown for ``status=rejected`` cells.
    * If a corpus path is reachable, per-cell carve-out for pairs whose
      paraphrase was emitted with ``is_meaningfully_different=False``,
      with a re-run of the H1 verdict excluding those cells (purely
      diagnostic — does NOT replace the headline verdict).

Writes:

- ``analysis/exp-046c/probe-result-analysis.json`` — full computation.
- ``analysis/exp-046c/probe-result-analysis.md`` — human-readable
  summary suitable for use as the body of the F-038 amendment.

Importance metadata stamped into both outputs:

- ``pre_reg`` path (lifted from the probe result).
- ``pre_reg_commit`` — sha of the most recent commit touching the
  pre-reg doc (resolved via ``git log`` at analyzer runtime).
- ``run_id`` — ExpRun id (lifted from the probe result).
- ``analyzer_run_at`` — UTC timestamp the analyzer ran.

Exit code is 0 on any verdict; the script just reports + writes outputs.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import math
import random
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RESULT = REPO_ROOT / "analysis" / "exp-046c" / "probe-result.json"
DEFAULT_OUT_JSON = REPO_ROOT / "analysis" / "exp-046c" / "probe-result-analysis.json"
DEFAULT_OUT_MD = REPO_ROOT / "analysis" / "exp-046c" / "probe-result-analysis.md"
DEFAULT_BOOTSTRAP_B = 5000
H1_CEILING = 0.10
ARM_ORIG = "orig"
ARM_PARAPHRASE = "paraphrase_informal"
ARM_RENAME = "variable_rename"

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


# ---------------------------------------------------------------------------
# Stats helpers (kept local — bootstrap is small enough that re-importing
# from the probe script would couple the analyzer to an internal name).
# ---------------------------------------------------------------------------


def _cell_row_key(c: dict[str, Any]) -> str:
    """Identity of a paired observation: prefer ``row_id`` (row-level
    cell-id assigned at corpus load), fall back to ``task_slug`` for
    legacy traces that pre-date the row-level rework."""
    row_id = c.get("row_id")
    if isinstance(row_id, str) and row_id:
        return row_id
    return str(c.get("task_slug", "_"))


def _pass_at_k_per_row(cells: list[dict[str, Any]], arm: str) -> dict[str, float]:
    """Collapse per-seed cells into per-row pass^k = OR-over-seeds, per arm.

    Keyed by ``row_id`` (each corpus row is a distinct paired
    observation). Falls back to ``task_slug`` for legacy traces; that
    fallback gives slug-level aggregation, which understates n when the
    corpus pads small strata via re-perturbation."""
    by_row: dict[str, list[bool]] = {}
    for c in cells:
        if c.get("arm") != arm:
            continue
        by_row.setdefault(_cell_row_key(c), []).append(bool(c.get("verified", False)))
    return {row: (1.0 if any(v) else 0.0) for row, v in by_row.items()}


def _paired_delta_bootstrap(
    pass_a: dict[str, float],
    pass_b: dict[str, float],
    *,
    b: int,
    seed: int = 20260622,
) -> dict[str, float]:
    """Paired bootstrap on the per-task delta (a - b) restricted to shared slugs.

    Returns signed-Δ mean+CI and |Δ| mean+CI. The H1 gate uses |Δ|.
    """
    shared = sorted(set(pass_a) & set(pass_b))
    if not shared:
        nan = float("nan")
        return {
            "n_paired": 0,
            "delta_mean": nan,
            "delta_ci_lo": nan,
            "delta_ci_hi": nan,
            "abs_delta_mean": nan,
            "abs_delta_ci_lo": nan,
            "abs_delta_ci_hi": nan,
        }
    deltas = [pass_a[s] - pass_b[s] for s in shared]
    n = len(deltas)
    rng = random.Random(seed)
    mean = statistics.mean(deltas)
    abs_mean = abs(mean)
    signed_boots: list[float] = []
    abs_boots: list[float] = []
    for _ in range(b):
        sample = [deltas[rng.randrange(n)] for _ in range(n)]
        m = statistics.mean(sample)
        signed_boots.append(m)
        abs_boots.append(abs(m))
    signed_boots.sort()
    abs_boots.sort()
    lo_idx = int(0.025 * b)
    hi_idx = int(0.975 * b) - 1
    return {
        "n_paired": n,
        "delta_mean": mean,
        "delta_ci_lo": signed_boots[lo_idx],
        "delta_ci_hi": signed_boots[hi_idx],
        "abs_delta_mean": abs_mean,
        "abs_delta_ci_lo": abs_boots[lo_idx],
        "abs_delta_ci_hi": abs_boots[hi_idx],
    }


def _verdict(abs_delta_mean: float, abs_delta_ci_hi: float, ceiling: float = H1_CEILING) -> str:
    """H1 verdict per the EXP-046c pre-reg ``## Verdict`` table."""
    if math.isnan(abs_delta_mean) or math.isnan(abs_delta_ci_hi):
        return "INCONCLUSIVE"
    if abs_delta_mean < ceiling and abs_delta_ci_hi < ceiling:
        return "PASS"
    if abs_delta_mean < ceiling and abs_delta_ci_hi >= ceiling:
        return "INCONCLUSIVE"
    return "FAIL"


# ---------------------------------------------------------------------------
# Secondary report builders.
# ---------------------------------------------------------------------------


def _per_stratum_delta(
    cells: list[dict[str, Any]], arm_a: str, arm_b: str
) -> dict[str, dict[str, float]]:
    """Per-category Δ pass^k breakdown. Observational only."""
    pa = _pass_at_k_per_row(cells, arm_a)
    pb = _pass_at_k_per_row(cells, arm_b)
    cat_by_row: dict[str, str] = {}
    for c in cells:
        cat_by_row.setdefault(_cell_row_key(c), str(c.get("category", "?")))
    by_cat: dict[str, dict[str, list[float]]] = {}
    for row_key in set(pa) & set(pb):
        cat = cat_by_row.get(row_key, "?")
        slot = by_cat.setdefault(cat, {"a": [], "b": []})
        slot["a"].append(pa[row_key])
        slot["b"].append(pb[row_key])
    out: dict[str, dict[str, float]] = {}
    for cat, vals in by_cat.items():
        n = len(vals["a"])
        rate_a = statistics.mean(vals["a"]) if n else 0.0
        rate_b = statistics.mean(vals["b"]) if n else 0.0
        out[cat] = {
            "n_rows": float(n),
            "rate_a": rate_a,
            "rate_b": rate_b,
            "delta": rate_a - rate_b,
            "abs_delta": abs(rate_a - rate_b),
        }
    return out


def _per_seed_dispersion(cells: list[dict[str, Any]], arms: list[str]) -> dict[str, dict[str, Any]]:
    """For each arm, per-seed pass-rate, then variance across seeds."""
    out: dict[str, dict[str, Any]] = {}
    for arm in arms:
        by_seed: dict[int, list[bool]] = defaultdict(list)
        for c in cells:
            if c.get("arm") != arm:
                continue
            by_seed[int(c.get("seed", 0))].append(bool(c.get("verified", False)))
        per_seed = {
            seed: {
                "n_cells": len(vs),
                "pass_rate": statistics.mean(1.0 if v else 0.0 for v in vs) if vs else float("nan"),
            }
            for seed, vs in sorted(by_seed.items())
        }
        rates = [s["pass_rate"] for s in per_seed.values() if not math.isnan(s["pass_rate"])]
        out[arm] = {
            "per_seed": per_seed,
            "stdev": statistics.stdev(rates) if len(rates) >= 2 else 0.0,
            "min": min(rates) if rates else float("nan"),
            "max": max(rates) if rates else float("nan"),
        }
    return out


def _error_class_breakdown(cells: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """For each arm, classify status + (best-effort) error class on rejected cells.

    Error classification mirrors exp046_theorem_prover's vocabulary:
    timeout / model_error / lean_unavailable / mathlib_unavailable / other.
    """
    out: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for c in cells:
        arm = str(c.get("arm", "?"))
        status = str(c.get("status", "unknown"))
        out[arm][f"status:{status}"] += 1
        if status == "rejected":
            err = (c.get("error") or "").lower()
            if not err:
                cls = "rejected:no_error_field"
            elif "timeout" in err or "timed out" in err:
                cls = "rejected:timeout"
            elif "lean_unavailable" in err or "lean not" in err:
                cls = "rejected:lean_unavailable"
            elif "mathlib_unavailable" in err or "mathlib" in err:
                cls = "rejected:mathlib_unavailable"
            elif "extract" in err or "parse" in err or "no proof" in err:
                cls = "rejected:unparseable"
            elif "model" in err or "litellm" in err or "http" in err:
                cls = "rejected:model_error"
            else:
                cls = "rejected:other"
            out[arm][cls] += 1
    return {arm: dict(d) for arm, d in out.items()}


def _meaningfully_different_carveout(
    cells: list[dict[str, Any]], corpus_path: Path | None, *, b: int
) -> dict[str, Any] | None:
    """If a corpus is reachable, report H1 with low-quality paraphrases excluded.

    The corpus generator (``scripts/minif2f_perturbed_twin.py``) marks pairs
    where the paraphrase came back semantically identical to the source as
    ``is_meaningfully_different=False``; the pre-reg pre-mortem flags this
    as a confound worth breaking out separately.

    Returns None if the corpus isn't readable. Returns a dict with the
    set of low-quality row_ids + the H1 verdict re-run on the carved-out
    paired set. Filtering is by ``row_id`` (matching ``row<NNNN>`` by
    corpus position) since ``is_meaningfully_different`` is set per
    corpus row — the same slug may appear in multiple rows with
    different paraphrase texts and different quality flags.
    """
    if corpus_path is None or not corpus_path.exists():
        return None
    try:
        low_quality_rows: set[str] = set()
        low_quality_slugs: set[str] = set()
        with corpus_path.open(encoding="utf-8") as f:
            for line_idx, line in enumerate(f):
                line = line.strip()
                if not line:
                    continue
                entry = json.loads(line)
                slug = str(entry.get("task_slug", ""))
                para = entry.get("perturbed", {}).get("paraphrase_informal", {})
                if isinstance(para, dict) and para.get("is_meaningfully_different") is False:
                    low_quality_rows.add(f"row{line_idx:04d}")
                    low_quality_slugs.add(slug)
    except (OSError, json.JSONDecodeError) as e:
        logger.warning("could not parse corpus at %s: %s", corpus_path, e)
        return None

    if not low_quality_rows:
        return {
            "n_low_quality_paraphrases": 0,
            "low_quality_rows": [],
            "low_quality_slugs": [],
            "h1_excluding_low_quality": None,
            "note": "no paraphrases flagged is_meaningfully_different=False in corpus",
        }

    filtered = [c for c in cells if _cell_row_key(c) not in low_quality_rows]
    pk_orig_f = _pass_at_k_per_row(filtered, ARM_ORIG)
    pk_para_f = _pass_at_k_per_row(filtered, ARM_PARAPHRASE)
    h1_f = _paired_delta_bootstrap(pk_orig_f, pk_para_f, b=b)
    verdict_f = _verdict(h1_f["abs_delta_mean"], h1_f["abs_delta_ci_hi"])
    return {
        "n_low_quality_paraphrases": len(low_quality_rows),
        "low_quality_rows": sorted(low_quality_rows),
        "low_quality_slugs": sorted(low_quality_slugs),
        "h1_excluding_low_quality": {**h1_f, "verdict": verdict_f, "h1_ceiling": H1_CEILING},
        "note": ("diagnostic only; the headline H1 verdict above is the pre-registered one."),
    }


# ---------------------------------------------------------------------------
# Metadata helpers.
# ---------------------------------------------------------------------------


def _resolve_pre_reg_commit(pre_reg_rel: str) -> str | None:
    """Resolve the most recent commit sha touching the pre-reg doc."""
    pre_reg_path = REPO_ROOT / pre_reg_rel
    if not pre_reg_path.exists():
        return None
    try:
        result = subprocess.run(
            ["git", "log", "-1", "--format=%H", "--", pre_reg_rel],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        sha = result.stdout.strip()
        return sha or None
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return None


def _autodetect_trace(probe_result: dict[str, Any]) -> Path | None:
    """If probe_result lists trace_path, use it. Else newest trace in dir."""
    declared = probe_result.get("trace_path")
    if declared:
        p = Path(declared)
        if not p.is_absolute():
            p = REPO_ROOT / declared
        if p.exists():
            return p
    candidates = sorted(
        (REPO_ROOT / "analysis" / "exp-046c").glob("trace-*.jsonl"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return candidates[0] if candidates else None


def _trace_summary(trace_path: Path | None) -> dict[str, Any]:
    """Pull started_at / ended_at / wall_seconds / n_cells from the trace."""
    if trace_path is None or not trace_path.exists():
        return {}
    started_at: str | None = None
    ended_at: str | None = None
    n_cells = 0
    wall_seconds: float | None = None
    try:
        with trace_path.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                obj = json.loads(line)
                evt = obj.get("_event")
                if evt == "run_start":
                    started_at = obj.get("started_at")
                elif evt == "run_end":
                    ended_at = obj.get("ended_at")
                    wall_seconds = obj.get("wall_seconds")
                    n_cells = int(obj.get("n_cells", 0))
                else:
                    if not evt:  # cell event
                        n_cells += 1 if evt is None else 0
    except (OSError, json.JSONDecodeError) as e:
        logger.warning("could not parse trace %s: %s", trace_path, e)
        return {}
    return {
        "trace_path": str(trace_path.relative_to(REPO_ROOT))
        if trace_path.is_relative_to(REPO_ROOT)
        else str(trace_path),
        "started_at": started_at,
        "ended_at": ended_at,
        "wall_seconds": wall_seconds,
        "n_cell_events": n_cells,
    }


# ---------------------------------------------------------------------------
# Top-level aggregator.
# ---------------------------------------------------------------------------


def _aggregate(probe: dict[str, Any], *, b: int, corpus_path: Path | None) -> dict[str, Any]:
    cells = probe.get("cells", [])
    if not cells:
        return {"error": "no cells in probe-result.json", "cells_seen": 0}

    arms = list(probe.get("arms", [ARM_ORIG, ARM_PARAPHRASE, ARM_RENAME]))

    # --- H1 headline (paired bootstrap on |Δ|, orig vs paraphrase_informal) ---
    pk_orig = _pass_at_k_per_row(cells, ARM_ORIG)
    pk_para = _pass_at_k_per_row(cells, ARM_PARAPHRASE)
    h1 = _paired_delta_bootstrap(pk_orig, pk_para, b=b)
    h1_verdict = _verdict(h1["abs_delta_mean"], h1["abs_delta_ci_hi"])

    # --- Per-arm marginal pass^k (with single-arm bootstrap CI) ---
    def _arm_marginal(pk_map: dict[str, float]) -> dict[str, float]:
        vals = list(pk_map.values())
        if not vals:
            nan = float("nan")
            return {"n_rows": 0.0, "pass_at_k": nan, "ci_lo": nan, "ci_hi": nan}
        rng = random.Random(20260622)
        n = len(vals)
        mean = statistics.mean(vals)
        boots = []
        for _ in range(b):
            sample = [vals[rng.randrange(n)] for _ in range(n)]
            boots.append(statistics.mean(sample))
        boots.sort()
        lo_idx = int(0.025 * b)
        hi_idx = int(0.975 * b) - 1
        return {
            "n_rows": float(n),
            "pass_at_k": mean,
            "ci_lo": boots[lo_idx],
            "ci_hi": boots[hi_idx],
        }

    arm_marginals = {ARM_ORIG: _arm_marginal(pk_orig), ARM_PARAPHRASE: _arm_marginal(pk_para)}
    if ARM_RENAME in arms:
        pk_rename = _pass_at_k_per_row(cells, ARM_RENAME)
        arm_marginals[ARM_RENAME] = _arm_marginal(pk_rename)
    else:
        pk_rename = {}

    # --- Per-perturbation-type delta (paraphrase vs rename, observational) ---
    h2_rename: dict[str, Any] | None = None
    if ARM_RENAME in arms and pk_rename:
        sec = _paired_delta_bootstrap(pk_orig, pk_rename, b=b)
        h2_rename = {
            **sec,
            "verdict_observational": _verdict(sec["abs_delta_mean"], sec["abs_delta_ci_hi"]),
            "h1_ceiling": H1_CEILING,
            "note": "Observational only — NOT a gate per EXP-046c pre-reg §Secondary.",
        }

    # --- Per-stratum delta breakdowns ---
    per_stratum_para = _per_stratum_delta(cells, ARM_ORIG, ARM_PARAPHRASE)
    per_stratum_rename = (
        _per_stratum_delta(cells, ARM_ORIG, ARM_RENAME) if ARM_RENAME in arms else {}
    )

    # --- Per-seed dispersion ---
    per_seed = _per_seed_dispersion(cells, arms)

    # --- Error-class breakdown ---
    error_breakdown = _error_class_breakdown(cells)

    # --- is_meaningfully_different carve-out ---
    md_carveout = _meaningfully_different_carveout(cells, corpus_path, b=b)

    # --- Status counter (across all arms) ---
    status_counter: Counter[str] = Counter(str(c.get("status", "unknown")) for c in cells)

    return {
        "model": probe.get("model"),
        "arms": arms,
        "n_pairs": probe.get("n_pairs"),
        "n_seeds": probe.get("n_seeds"),
        "k_implied": probe.get("k_implied"),
        "wall_seconds": probe.get("wall_seconds"),
        "total_cells": len(cells),
        "bootstrap_B": b,
        "h1_ceiling": H1_CEILING,
        "h1_primary_orig_vs_paraphrase": {
            **h1,
            "verdict": h1_verdict,
            "h1_ceiling": H1_CEILING,
            "rule": (
                "PASS iff |Δ| < 0.10 AND CI_upper(|Δ|) < 0.10; "
                "INCONCLUSIVE iff |Δ| < 0.10 but CI_upper(|Δ|) >= 0.10; "
                "FAIL otherwise."
            ),
        },
        "arm_pass_at_k": arm_marginals,
        "h2_observational_orig_vs_rename": h2_rename,
        "per_stratum_orig_vs_paraphrase": per_stratum_para,
        "per_stratum_orig_vs_rename": per_stratum_rename,
        "per_seed_dispersion": per_seed,
        "error_class_breakdown": error_breakdown,
        "status_breakdown": dict(status_counter),
        "is_meaningfully_different_carveout": md_carveout,
    }


# ---------------------------------------------------------------------------
# Markdown rendering.
# ---------------------------------------------------------------------------


def _fmt(v: float, *, p: int = 4) -> str:
    """Format a float, tolerating NaN."""
    if math.isnan(v):
        return "nan"
    return f"{v:.{p}f}"


def _render_markdown(agg: dict[str, Any], meta: dict[str, Any]) -> str:
    h1 = agg["h1_primary_orig_vs_paraphrase"]
    arms = agg["arm_pass_at_k"]
    lines: list[str] = [
        "# EXP-046c contamination probe — analysis",
        "",
        f"Pre-reg: `{meta.get('pre_reg', '?')}` (commit `{meta.get('pre_reg_commit') or 'unresolved'}`)",
        f"Probe run_id: `{meta.get('run_id') or '?'}`",
        f"Analyzer ran at: {meta.get('analyzer_run_at')}",
        f"Model: `{agg.get('model')}` | "
        f"n_pairs={agg.get('n_pairs')} | n_seeds={agg.get('n_seeds')} | "
        f"k={agg.get('k_implied')} | total_cells={agg.get('total_cells')} | "
        f"wall={agg.get('wall_seconds', 0):.0f}s | B={agg.get('bootstrap_B')}",
        "",
        "## H1 verdict (the only pre-registered gate)",
        "",
        "Paired bootstrap on the per-task delta of pass^k, "
        f"orig vs paraphrase_informal. Ceiling = {agg['h1_ceiling']}.",
        "",
        f"**|Δ| = {_fmt(h1['abs_delta_mean'])}  "
        f"CI=[{_fmt(h1['abs_delta_ci_lo'])}, {_fmt(h1['abs_delta_ci_hi'])}]**  "
        f"(signed Δ mean = {_fmt(h1['delta_mean'])}, "
        f"n_paired={int(h1['n_paired']) if h1['n_paired'] == h1['n_paired'] else 0})",
        "",
        f"## Verdict: **{h1['verdict']}**",
        "",
        f"Rule: {h1['rule']}",
        "",
        "F-038 consequence:",
        "",
        "- **PASS** → raw → validity_passed (ADR-008); importance 5 → 7; "
        "contamination caveat lifts.",
        "- **FAIL** → contamination caveat made permanent; importance stays 5.",
        "- **INCONCLUSIVE** → re-dispatch at n=600+ OR accept the cap at importance 5.",
        "",
        "## Arm × pass^k × CI",
        "",
        "| arm | n_rows | pass^k | CI |",
        "|---|---|---|---|",
    ]
    for arm_name, m in arms.items():
        lines.append(
            f"| `{arm_name}` | {int(m['n_rows'])} | {_fmt(m['pass_at_k'])} | "
            f"[{_fmt(m['ci_lo'])}, {_fmt(m['ci_hi'])}] |"
        )
    lines.append("")

    h2 = agg.get("h2_observational_orig_vs_rename")
    if h2:
        lines += [
            "## Secondary (observational, NOT a gate) — orig vs variable_rename",
            "",
            f"|Δ| = {_fmt(h2['abs_delta_mean'])}  "
            f"CI=[{_fmt(h2['abs_delta_ci_lo'])}, {_fmt(h2['abs_delta_ci_hi'])}]  "
            f"verdict_observational={h2['verdict_observational']}",
            "",
            "Per the pre-mortem, variable_rename is expected to show ~0 Δ (Lean is "
            "indifferent to bound-variable names); a small rename Δ here is consistent "
            "with the model pattern-matching deeper than surface tokens.",
            "",
        ]

    lines += [
        "## Per-stratum Δ (orig − paraphrase_informal)",
        "",
        "| stratum | n_rows | rate_orig | rate_para | |Δ| |",
        "|---|---|---|---|---|",
    ]
    for cat, st in sorted(agg["per_stratum_orig_vs_paraphrase"].items()):
        lines.append(
            f"| {cat} | {int(st['n_rows'])} | {_fmt(st['rate_a'])} | "
            f"{_fmt(st['rate_b'])} | {_fmt(st['abs_delta'])} |"
        )
    lines.append("")

    if agg.get("per_stratum_orig_vs_rename"):
        lines += [
            "## Per-stratum Δ (orig − variable_rename, observational)",
            "",
            "| stratum | n_rows | rate_orig | rate_rename | |Δ| |",
            "|---|---|---|---|---|",
        ]
        for cat, st in sorted(agg["per_stratum_orig_vs_rename"].items()):
            lines.append(
                f"| {cat} | {int(st['n_rows'])} | {_fmt(st['rate_a'])} | "
                f"{_fmt(st['rate_b'])} | {_fmt(st['abs_delta'])} |"
            )
        lines.append("")

    lines += [
        "## Per-seed dispersion (per-arm pass rate across seeds)",
        "",
        "| arm | stdev | min | max |",
        "|---|---|---|---|",
    ]
    for arm_name, st in agg["per_seed_dispersion"].items():
        lines.append(
            f"| `{arm_name}` | {_fmt(st['stdev'])} | {_fmt(st['min'])} | {_fmt(st['max'])} |"
        )
    lines.append("")

    md = agg.get("is_meaningfully_different_carveout")
    if md is not None and md.get("n_low_quality_paraphrases", 0) > 0:
        carve = md["h1_excluding_low_quality"]
        lines += [
            f"## is_meaningfully_different=False carve-out ({md['n_low_quality_paraphrases']} pairs)",
            "",
            f"H1 re-run excluding low-quality paraphrases: "
            f"|Δ| = {_fmt(carve['abs_delta_mean'])} "
            f"CI=[{_fmt(carve['abs_delta_ci_lo'])}, {_fmt(carve['abs_delta_ci_hi'])}] "
            f"verdict={carve['verdict']}",
            "",
            md["note"],
            "",
        ]
    elif md is not None:
        lines += [
            "## is_meaningfully_different=False carve-out",
            "",
            md.get("note", "no carve-out applicable"),
            "",
        ]

    lines += ["## Error-class breakdown (per arm)", "", "| arm | class | count |", "|---|---|---|"]
    for arm_name, classes in agg["error_class_breakdown"].items():
        for cls, n in sorted(classes.items(), key=lambda x: (-x[1], x[0])):
            lines.append(f"| `{arm_name}` | {cls} | {n} |")
    lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI.
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--result", type=Path, default=DEFAULT_RESULT, help="probe result JSON path")
    p.add_argument(
        "--trace",
        type=Path,
        default=None,
        help="trace jsonl path (autodetected from probe result if omitted)",
    )
    p.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    p.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    p.add_argument(
        "--bootstrap-B",
        type=int,
        default=DEFAULT_BOOTSTRAP_B,
        help="must match the probe's B for consistency",
    )
    args = p.parse_args(argv)

    if not args.result.exists():
        print(f"ERROR: probe result not found at {args.result}", file=sys.stderr)
        print("Run scripts/exp046c_contam_probe.py first.", file=sys.stderr)
        return 2

    probe = json.loads(args.result.read_text(encoding="utf-8"))

    # Metadata
    pre_reg_rel = str(probe.get("pre_reg", "docs/exp/EXP-046c-l1-contamination-probe.md"))
    pre_reg_commit = _resolve_pre_reg_commit(pre_reg_rel)
    trace_path = args.trace if args.trace else _autodetect_trace(probe)
    if trace_path is not None and not trace_path.is_absolute():
        trace_path = REPO_ROOT / trace_path
    trace_summary = _trace_summary(trace_path)

    # Corpus (for is_meaningfully_different carve-out)
    corpus_rel = probe.get("corpus_path")
    corpus_path: Path | None = None
    if corpus_rel:
        cp = Path(corpus_rel)
        corpus_path = cp if cp.is_absolute() else REPO_ROOT / cp

    agg = _aggregate(probe, b=args.bootstrap_B, corpus_path=corpus_path)

    meta = {
        "pre_reg": pre_reg_rel,
        "pre_reg_commit": pre_reg_commit,
        "run_id": probe.get("run_id"),
        "analyzer_run_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "trace": trace_summary,
        "result_path": str(args.result.relative_to(REPO_ROOT))
        if args.result.is_relative_to(REPO_ROOT)
        else str(args.result),
    }
    payload = {"meta": meta, **agg}

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    args.out_md.write_text(_render_markdown(agg, meta), encoding="utf-8")

    h1 = agg.get("h1_primary_orig_vs_paraphrase", {})
    print(f"wrote {args.out_json}", file=sys.stderr)
    print(f"wrote {args.out_md}", file=sys.stderr)
    print(
        f"[exp046c-analyze] |Δ|={_fmt(h1.get('abs_delta_mean', float('nan')))} "
        f"CI=[{_fmt(h1.get('abs_delta_ci_lo', float('nan')))},"
        f"{_fmt(h1.get('abs_delta_ci_hi', float('nan')))}] "
        f"verdict={h1.get('verdict', '?')}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
