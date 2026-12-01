# EXP_PERSISTENCE_EXEMPT  # TODO 2026-06-24: one-shot analyzer; migrate to ExpRun if it grows a cell loop.
# LABJOBS_EXEMPT: post-sweep aggregator (<2s on the cell-level JSON;
# the underlying EXP-059 runner already labjob-tracked its own progress).
"""Post-run analyzer for EXP-059 (iterated_debate vs theorem_prover).

Reads ``analysis/exp-059/probe-result.json`` (the output of
``scripts/exp059_iterated_debate.py``) and produces:

- **H1 verdict** (PRIMARY GATE per the EXP-059 pre-reg
  ``## Hypotheses §H1``): paired bootstrap on pass^k(A) - pass^k(B)
  on the ``orig`` arm, paired-by-row_id, B=5000 resamples.

    * **PASS**: Δ >= 0.10 AND CI_lower(Δ) > 0.0. iterated_debate
      promotes raw -> validity_passed (ADR-008); ADR-009 gains a
      multi_agent_theorem_proving row; finding lands at importance 7.
    * **FAIL**: Δ < 0.10 OR CI_lower <= 0.0.
    * **INCONCLUSIVE**: 0 < Δ < 0.10 with CI_lower > 0 (multi-agent
      helps but not enough for deployable).

- **H2 verdict** (CONTAMINATION GATE): the multi-agent lift is
  benchmark-invariant -- |Δ_orig - Δ_paraphrase| < 0.05.

    * **PASS**: lift on orig and paraphrase arms agree within 0.05;
      H1 verdict is admissible without contamination caveat.
    * **FAIL**: lift is partially benchmark-specific; H1 PASS would
      cap importance at 5 with a permanent caveat.

- **Secondary**: pass^k(A) - pass^k(C) on orig (debate vs equal-
  compute control). If A doesn't beat C, debate is just expensive
  multi-attempt; this is the burden-of-proof framing.

- **Observational reports** (per pre-reg §H3, H4, H5; NOT gates):
    * H3: amplification-warning trip rate, family_overlap mean, per-
      round disagreement_score trajectory.
    * H4: only computable from a second run with red_team_seat=True;
      this analyzer surfaces what the single-pass data shows.
    * H5: per-system mean lm_calls, ratio A/B (expected 6-9x), C/B
      (expected 7x by construction), out-of-range flag.

- **Per-stratum breakdown**: pass^k per system per arm per category;
  per-stratum Δ A-B on both arms.

- **Error breakdown**: per-system status frequencies (model_error,
  debate_error, rejected:*).

Outputs:
- ``analysis/exp-059/probe-result-analysis.json`` -- full computation.
- ``analysis/exp-059/probe-result-analysis.md`` -- human-readable.

This script is the second half of the EXP-059 trust-ladder discipline:
the runner produces the data; this analyzer produces the verdict.
Lifts the structure from ``scripts/exp046c_analyze.py``; new is the
3-system axis + the H1/H2/H3/H5 multi-hypothesis verdict matrix.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import random
import statistics
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RESULT = REPO_ROOT / "analysis" / "exp-059" / "probe-result.json"
DEFAULT_OUT_JSON = REPO_ROOT / "analysis" / "exp-059" / "probe-result-analysis.json"
DEFAULT_OUT_MD = REPO_ROOT / "analysis" / "exp-059" / "probe-result-analysis.md"
DEFAULT_CORPUS = REPO_ROOT / "analysis" / "exp-046" / "probe-corpus.jsonl"
DEFAULT_BOOTSTRAP_B = 5000

H1_DELTA_FLOOR = 0.10
H2_LIFT_DIFF_CEILING = 0.05
H5_COST_RATIO_MIN = 6.0
H5_COST_RATIO_MAX = 9.0

SYSTEM_DEBATE = "iterated_debate"
SYSTEM_BASELINE = "theorem_prover"
SYSTEM_EQUAL_COMPUTE = "theorem_prover_x7"
ARM_ORIG = "orig"
ARM_PARAPHRASE = "paraphrase_informal"

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


# ---------------------------------------------------------------------------
# Aggregation primitives
# ---------------------------------------------------------------------------


def _cell_row_key(c: dict[str, Any]) -> str:
    """Identity of a paired observation: ``row_id`` (assigned at corpus
    load by the runner). Falls back to ``task_slug`` for legacy traces
    that pre-date the EXP-046c row-level rework, but in EXP-059 every
    record should carry row_id."""
    row_id = c.get("row_id")
    if isinstance(row_id, str) and row_id:
        return row_id
    return str(c.get("task_slug", "_"))


def _pass_at_k_per_row(cells: list[dict[str, Any]], *, system: str, arm: str) -> dict[str, float]:
    """OR-over-seeds per row, restricted to one (system, arm)."""
    by_row: dict[str, list[bool]] = {}
    for c in cells:
        if c.get("system") != system or c.get("arm") != arm:
            continue
        by_row.setdefault(_cell_row_key(c), []).append(bool(c.get("verified", False)))
    return {row: (1.0 if any(v) else 0.0) for row, v in by_row.items()}


def _paired_delta_bootstrap(
    pass_a: dict[str, float],
    pass_b: dict[str, float],
    *,
    b: int,
    seed: int = 20260624,
) -> dict[str, float]:
    """Paired bootstrap of signed Δ = pass_a - pass_b restricted to the
    shared rows. Returns mean + CI on Δ.

    EXP-059 H1 uses **signed** Δ (we care whether iterated_debate is
    *better* than baseline, not just *different*), unlike EXP-046c
    which used |Δ| (caring only about magnitude).
    """
    shared = sorted(set(pass_a) & set(pass_b))
    if not shared:
        nan = float("nan")
        return {
            "n_paired": 0,
            "delta_mean": nan,
            "delta_ci_lo": nan,
            "delta_ci_hi": nan,
        }
    deltas = [pass_a[s] - pass_b[s] for s in shared]
    n = len(deltas)
    mean = statistics.mean(deltas)
    rng = random.Random(seed)
    boots: list[float] = []
    for _ in range(b):
        sample = [deltas[rng.randrange(n)] for _ in range(n)]
        boots.append(statistics.mean(sample))
    boots.sort()
    lo_idx = int(0.025 * b)
    hi_idx = int(0.975 * b) - 1
    return {
        "n_paired": n,
        "delta_mean": mean,
        "delta_ci_lo": boots[lo_idx],
        "delta_ci_hi": boots[hi_idx],
    }


def _h1_verdict(delta_mean: float, ci_lo: float, *, floor: float = H1_DELTA_FLOOR) -> str:
    """H1 verdict per pre-reg §Hypotheses §H1.

    * PASS: Δ >= floor AND CI_lower > 0.
    * INCONCLUSIVE: 0 < Δ < floor with CI_lower > 0 (helps but not
      enough for deployable).
    * FAIL: otherwise.
    """
    if math.isnan(delta_mean) or math.isnan(ci_lo):
        return "INCONCLUSIVE"
    if delta_mean >= floor and ci_lo > 0.0:
        return "PASS"
    if delta_mean > 0.0 and ci_lo > 0.0 and delta_mean < floor:
        return "INCONCLUSIVE"
    return "FAIL"


def _h2_verdict(lift_diff_mean: float, *, ceiling: float = H2_LIFT_DIFF_CEILING) -> str:
    """H2 verdict per pre-reg §Hypotheses §H2.

    * PASS: |Δ_orig - Δ_paraphrase| < ceiling.
    * FAIL: otherwise.
    """
    if math.isnan(lift_diff_mean):
        return "INCONCLUSIVE"
    return "PASS" if lift_diff_mean < ceiling else "FAIL"


# ---------------------------------------------------------------------------
# Per-stratum + dispersion reports
# ---------------------------------------------------------------------------


def _per_stratum_delta(
    cells: list[dict[str, Any]], *, system_a: str, system_b: str, arm: str
) -> dict[str, dict[str, float]]:
    """Per-category pass^k breakdown + Δ A-B for one arm."""
    pa = _pass_at_k_per_row(cells, system=system_a, arm=arm)
    pb = _pass_at_k_per_row(cells, system=system_b, arm=arm)
    cat_by_row: dict[str, str] = {}
    for c in cells:
        cat_by_row.setdefault(_cell_row_key(c), str(c.get("category", "?")))
    by_cat: dict[str, dict[str, list[float]]] = {}
    for row in set(pa) & set(pb):
        cat = cat_by_row.get(row, "?")
        slot = by_cat.setdefault(cat, {"a": [], "b": []})
        slot["a"].append(pa[row])
        slot["b"].append(pb[row])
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
        }
    return out


def _amplification_report(cells: list[dict[str, Any]]) -> dict[str, Any]:
    """H3 (observational): debate body's anti-amplification signal."""
    debate_cells = [c for c in cells if c.get("system") == SYSTEM_DEBATE]
    if not debate_cells:
        return {"n_debate_cells": 0}
    n = len(debate_cells)
    warnings = sum(1 for c in debate_cells if c.get("debate_amplification_warning"))
    overlaps: list[float] = [
        float(c["debate_family_overlap"])
        for c in debate_cells
        if c.get("debate_family_overlap") is not None
    ]
    # Per-round disagreement trajectory: mean across cells at each round.
    by_round: dict[int, list[float]] = defaultdict(list)
    for c in debate_cells:
        traj = c.get("debate_rounds_disagreement") or []
        for r_idx, score in enumerate(traj):
            if isinstance(score, int | float):
                by_round[r_idx].append(float(score))
    mean_per_round = {r: statistics.mean(scores) for r, scores in by_round.items() if scores}
    decayed_cells = sum(
        1 for c in debate_cells if _is_decay_trajectory(c.get("debate_rounds_disagreement") or [])
    )
    return {
        "n_debate_cells": n,
        "n_amplification_warnings": warnings,
        "fraction_warnings": warnings / n,
        "mean_family_overlap": statistics.mean(overlaps) if overlaps else float("nan"),
        "mean_disagreement_per_round": {str(k): v for k, v in sorted(mean_per_round.items())},
        "n_decayed_trajectories": decayed_cells,
        "fraction_decayed_trajectories": decayed_cells / n,
    }


def _is_decay_trajectory(scores: list[float]) -> bool:
    """A disagreement-decay trajectory is one where each round's
    disagreement_score is strictly less than the previous round's.
    Single-round runs (no decay possible) return False."""
    if len(scores) < 2:
        return False
    return all(scores[i] < scores[i - 1] for i in range(1, len(scores)))


def _cost_report(cells: list[dict[str, Any]], *, systems: list[str]) -> dict[str, Any]:
    """H5 cost ratio (sanity)."""
    per_system: dict[str, dict[str, float]] = {}
    for sys_name in systems:
        sys_cells = [c for c in cells if c.get("system") == sys_name]
        if not sys_cells:
            continue
        calls = [int(c.get("lm_calls", 0)) for c in sys_cells]
        per_system[sys_name] = {
            "n_cells": float(len(sys_cells)),
            "total_lm_calls": float(sum(calls)),
            "mean_calls_per_cell": statistics.mean(calls) if calls else 0.0,
        }
    ratios: dict[str, dict[str, Any]] = {}
    if SYSTEM_BASELINE in per_system and SYSTEM_DEBATE in per_system:
        base = per_system[SYSTEM_BASELINE]["mean_calls_per_cell"] or 0.001
        deb = per_system[SYSTEM_DEBATE]["mean_calls_per_cell"]
        ratio = deb / base
        ratios["debate_over_baseline"] = {
            "ratio": ratio,
            "expected_min": H5_COST_RATIO_MIN,
            "expected_max": H5_COST_RATIO_MAX,
            "sanity": ("ok" if H5_COST_RATIO_MIN <= ratio <= H5_COST_RATIO_MAX else "out-of-range"),
        }
    if SYSTEM_BASELINE in per_system and SYSTEM_EQUAL_COMPUTE in per_system:
        base = per_system[SYSTEM_BASELINE]["mean_calls_per_cell"] or 0.001
        eq = per_system[SYSTEM_EQUAL_COMPUTE]["mean_calls_per_cell"]
        ratios["equal_compute_over_baseline"] = {
            "ratio": eq / base,
            "expected": 7.0,
        }
    return {"per_system": per_system, "ratios": ratios}


def _error_breakdown(
    cells: list[dict[str, Any]], *, systems: list[str]
) -> dict[str, dict[str, int]]:
    """Per-system status-frequency counter. Surfaces debate_error rate,
    model_error rate, rejected:* class rates."""
    out: dict[str, Counter[str]] = {sys_name: Counter() for sys_name in systems}
    for c in cells:
        sys_name = c.get("system")
        if sys_name not in out:
            continue
        status = str(c.get("status", "unknown"))
        out[sys_name][status] += 1
    return {sys_name: dict(c) for sys_name, c in out.items()}


def _meaningfully_different_carveout(
    cells: list[dict[str, Any]],
    corpus_path: Path | None,
    *,
    b: int,
) -> dict[str, Any] | None:
    """Lift from EXP-046c: re-run H1 excluding rows whose paraphrase
    came back semantically identical (``is_meaningfully_different``
    False). Diagnostic only -- the headline H1 uses the full row set."""
    if corpus_path is None or not corpus_path.exists():
        return None
    try:
        low_quality_rows: set[str] = set()
        with corpus_path.open(encoding="utf-8") as f:
            for line_idx, line in enumerate(f):
                line = line.strip()
                if not line:
                    continue
                entry = json.loads(line)
                para = entry.get("perturbed", {}).get("paraphrase_informal", {})
                if isinstance(para, dict) and para.get("is_meaningfully_different") is False:
                    low_quality_rows.add(f"row{line_idx:04d}")
    except (OSError, json.JSONDecodeError) as e:
        logger.warning("could not parse corpus at %s: %s", corpus_path, e)
        return None

    if not low_quality_rows:
        return {
            "n_low_quality_paraphrases": 0,
            "low_quality_rows": [],
            "h1_excluding_low_quality": None,
            "note": "no paraphrases flagged is_meaningfully_different=False in corpus",
        }

    filtered = [c for c in cells if _cell_row_key(c) not in low_quality_rows]
    pk_a = _pass_at_k_per_row(filtered, system=SYSTEM_DEBATE, arm=ARM_ORIG)
    pk_b = _pass_at_k_per_row(filtered, system=SYSTEM_BASELINE, arm=ARM_ORIG)
    h1 = _paired_delta_bootstrap(pk_a, pk_b, b=b)
    return {
        "n_low_quality_paraphrases": len(low_quality_rows),
        "low_quality_rows": sorted(low_quality_rows),
        "h1_excluding_low_quality": {
            **h1,
            "verdict": _h1_verdict(h1["delta_mean"], h1["delta_ci_lo"]),
        },
        "note": "diagnostic only; the headline H1 verdict above is the pre-registered one.",
    }


# ---------------------------------------------------------------------------
# Metadata helpers
# ---------------------------------------------------------------------------


def _resolve_pre_reg_commit(pre_reg_rel: str) -> str | None:
    """Last commit touching the pre-reg path. Surfaces in the analysis
    so an outside reader can locate the locked-in question text."""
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
    except (OSError, subprocess.SubprocessError):
        return None


def _trace_summary(trace_path: Path | None) -> dict[str, Any]:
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
                elif not evt:
                    n_cells += 1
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
# Top-level aggregator
# ---------------------------------------------------------------------------


def _aggregate(probe: dict[str, Any], *, b: int, corpus_path: Path | None) -> dict[str, Any]:
    cells = probe.get("cells", [])
    if not cells:
        return {"error": "no cells in probe-result.json", "cells_seen": 0}

    systems = list(probe.get("systems", [SYSTEM_DEBATE, SYSTEM_BASELINE, SYSTEM_EQUAL_COMPUTE]))
    arms = list(probe.get("arms", [ARM_ORIG, ARM_PARAPHRASE]))

    # --- Per-(system, arm) pass^k tables ----------------------------------
    pk: dict[tuple[str, str], dict[str, float]] = {}
    for sys_name in systems:
        for arm_name in arms:
            pk[(sys_name, arm_name)] = _pass_at_k_per_row(cells, system=sys_name, arm=arm_name)

    def _arm_marginal(pk_map: dict[str, float]) -> dict[str, float]:
        vals = list(pk_map.values())
        if not vals:
            nan = float("nan")
            return {"n_rows": 0.0, "pass_at_k": nan, "ci_lo": nan, "ci_hi": nan}
        n = len(vals)
        mean = statistics.mean(vals)
        rng = random.Random(20260624)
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

    arm_marginals: dict[str, dict[str, dict[str, float]]] = {}
    for sys_name in systems:
        arm_marginals[sys_name] = {arm: _arm_marginal(pk[(sys_name, arm)]) for arm in arms}

    # --- H1 (PRIMARY): debate vs baseline on orig -------------------------
    h1 = _paired_delta_bootstrap(
        pk[(SYSTEM_DEBATE, ARM_ORIG)], pk[(SYSTEM_BASELINE, ARM_ORIG)], b=b
    )
    h1_verdict = _h1_verdict(h1["delta_mean"], h1["delta_ci_lo"])
    h1_full = {**h1, "h1_floor": H1_DELTA_FLOOR, "verdict": h1_verdict}

    # --- H1 secondary: debate vs equal-compute on orig ---------------------
    h1_sec: dict[str, Any] | None = None
    if SYSTEM_EQUAL_COMPUTE in systems:
        h1_sec_raw = _paired_delta_bootstrap(
            pk[(SYSTEM_DEBATE, ARM_ORIG)],
            pk[(SYSTEM_EQUAL_COMPUTE, ARM_ORIG)],
            b=b,
        )
        h1_sec = {
            **h1_sec_raw,
            "verdict_observational": _h1_verdict(
                h1_sec_raw["delta_mean"], h1_sec_raw["delta_ci_lo"]
            ),
            "note": (
                "if debate doesn't beat equal-compute control by >0, debate "
                "is just expensive multi-attempt; this is the burden-of-proof framing"
            ),
        }

    # --- H1 baseline-of-baselines: equal-compute vs single attempt -------
    h1_bos: dict[str, Any] | None = None
    if SYSTEM_EQUAL_COMPUTE in systems:
        h1_bos_raw = _paired_delta_bootstrap(
            pk[(SYSTEM_EQUAL_COMPUTE, ARM_ORIG)],
            pk[(SYSTEM_BASELINE, ARM_ORIG)],
            b=b,
        )
        h1_bos = {
            **h1_bos_raw,
            "note": (
                "sanity: 7 OR'd attempts should beat 1 attempt; if not, the cell "
                "shape is broken (e.g. all attempts share the same trivial failure mode)"
            ),
        }

    # --- H2 (CONTAMINATION): |Δ_orig - Δ_para| < 0.05 --------------------
    h2_full: dict[str, Any] = {}
    common_both = sorted(
        set(pk[(SYSTEM_DEBATE, ARM_ORIG)])
        & set(pk[(SYSTEM_BASELINE, ARM_ORIG)])
        & set(pk[(SYSTEM_DEBATE, ARM_PARAPHRASE)])
        & set(pk[(SYSTEM_BASELINE, ARM_PARAPHRASE)])
    )
    if common_both:
        lift_diffs = [
            abs(
                (pk[(SYSTEM_DEBATE, ARM_ORIG)][r] - pk[(SYSTEM_BASELINE, ARM_ORIG)][r])
                - (
                    pk[(SYSTEM_DEBATE, ARM_PARAPHRASE)][r]
                    - pk[(SYSTEM_BASELINE, ARM_PARAPHRASE)][r]
                )
            )
            for r in common_both
        ]
        n = len(lift_diffs)
        mean = statistics.mean(lift_diffs)
        rng = random.Random(20260625)
        boots: list[float] = []
        for _ in range(b):
            sample = [lift_diffs[rng.randrange(n)] for _ in range(n)]
            boots.append(statistics.mean(sample))
        boots.sort()
        lo_idx = int(0.025 * b)
        hi_idx = int(0.975 * b) - 1
        h2_full = {
            "n_paired": n,
            "lift_diff_mean": mean,
            "lift_diff_ci_lo": boots[lo_idx],
            "lift_diff_ci_hi": boots[hi_idx],
            "h2_ceiling": H2_LIFT_DIFF_CEILING,
            "verdict": _h2_verdict(mean),
        }

    # --- Per-stratum tables on orig --------------------------------------
    per_stratum_debate_vs_baseline = _per_stratum_delta(
        cells, system_a=SYSTEM_DEBATE, system_b=SYSTEM_BASELINE, arm=ARM_ORIG
    )
    per_stratum_debate_vs_baseline_para = _per_stratum_delta(
        cells, system_a=SYSTEM_DEBATE, system_b=SYSTEM_BASELINE, arm=ARM_PARAPHRASE
    )
    per_stratum_debate_vs_equal: dict[str, dict[str, float]] = {}
    if SYSTEM_EQUAL_COMPUTE in systems:
        per_stratum_debate_vs_equal = _per_stratum_delta(
            cells, system_a=SYSTEM_DEBATE, system_b=SYSTEM_EQUAL_COMPUTE, arm=ARM_ORIG
        )

    # --- H3 / H5 / errors / carve-out ------------------------------------
    amplification = _amplification_report(cells)
    cost = _cost_report(cells, systems=systems)
    errors = _error_breakdown(cells, systems=systems)
    carveout = _meaningfully_different_carveout(cells, corpus_path, b=b)

    # --- Overall outcome (matches pre-reg §Verdict table) ----------------
    if h1_verdict == "PASS" and h2_full.get("verdict") == "PASS":
        outcome = (
            "PASS_PASS - first deployable multi-agent body; iterated_debate "
            "raw -> validity_passed; ADR-009 gains multi_agent_theorem_proving row; "
            "F-NNN-iterated-debate-deployable lands at importance 7"
        )
    elif h1_verdict == "PASS" and h2_full.get("verdict") == "FAIL":
        outcome = (
            "PASS_FAIL - lift real on orig only; iterated_debate stays raw; "
            "finding lands at importance 5 with permanent contamination caveat"
        )
    elif h1_verdict == "FAIL" and h2_full.get("verdict") == "PASS":
        outcome = (
            "FAIL_PASS - debate doesn't help theorem proving here; negative finding "
            "at importance 5; equal-compute control C distinguishes 'debate doesn't help' "
            "from 'more attempts don't help either'"
        )
    else:
        outcome = (
            "INCONCLUSIVE - revisit when message-bus delivery semantics land "
            "(multi-container debate may behave differently)"
        )

    return {
        "outcome": outcome,
        "h1_primary_debate_vs_baseline_orig": h1_full,
        "h1_secondary_debate_vs_equal_compute_orig": h1_sec,
        "h1_sanity_equal_compute_vs_baseline_orig": h1_bos,
        "h2_contamination_lift_invariance": h2_full,
        "arm_pass_at_k_by_system": arm_marginals,
        "per_stratum_debate_vs_baseline_orig": per_stratum_debate_vs_baseline,
        "per_stratum_debate_vs_baseline_paraphrase": per_stratum_debate_vs_baseline_para,
        "per_stratum_debate_vs_equal_compute_orig": per_stratum_debate_vs_equal,
        "h3_amplification_signal": amplification,
        "h5_cost_ratio": cost,
        "error_breakdown_by_system": errors,
        "meaningfully_different_carveout": carveout,
        "cells_seen": len(cells),
        "systems": systems,
        "arms": arms,
    }


# ---------------------------------------------------------------------------
# Markdown rendering
# ---------------------------------------------------------------------------


def _fmt(v: float, *, p: int = 4) -> str:
    if isinstance(v, float) and math.isnan(v):
        return "NaN"
    if isinstance(v, int | float):
        return f"{v:.{p}f}"
    return str(v)


def _render_markdown(agg: dict[str, Any], meta: dict[str, Any]) -> str:
    lines: list[str] = []
    h1 = agg.get("h1_primary_debate_vs_baseline_orig", {})
    h2 = agg.get("h2_contamination_lift_invariance", {})

    lines += [
        f"# EXP-059 analysis - {meta.get('run_label', '?')}",
        "",
        f"**Pre-reg**: `{meta.get('pre_reg', '?')}` @ commit `{meta.get('pre_reg_commit', '?')}`",
        f"**Run**: `{meta.get('run_id', '?')}`, wall "
        f"{_fmt(meta.get('wall_seconds') or 0.0, p=0)}s, "
        f"trace `{meta.get('trace_path', '?')}`",
        f"**Cells seen**: {agg.get('cells_seen', '?')}",
        "",
        "## Outcome",
        "",
        f"> {agg.get('outcome', '?')}",
        "",
        "## H1 (PRIMARY GATE) - debate vs baseline on orig",
        "",
        f"Δ = pass^k(iterated_debate) - pass^k(theorem_prover) "
        f"on the orig arm, paired-by-row_id, B={meta.get('bootstrap_B', '?')}.",
        "",
        f"- Δ_mean = **{_fmt(h1.get('delta_mean', float('nan')))}**",
        f"- 95% paired-bootstrap CI = "
        f"[{_fmt(h1.get('delta_ci_lo', float('nan')))}, "
        f"{_fmt(h1.get('delta_ci_hi', float('nan')))}]",
        f"- n_paired = {h1.get('n_paired', 0)}",
        f"- floor = {_fmt(h1.get('h1_floor', H1_DELTA_FLOOR), p=2)}",
        f"- **verdict = {h1.get('verdict', '?')}**",
        "",
        "## H2 (CONTAMINATION GATE) - lift invariance across arms",
        "",
        f"- |Δ_orig - Δ_paraphrase|_mean = **{_fmt(h2.get('lift_diff_mean', float('nan')))}**",
        f"- 95% paired-bootstrap CI = "
        f"[{_fmt(h2.get('lift_diff_ci_lo', float('nan')))}, "
        f"{_fmt(h2.get('lift_diff_ci_hi', float('nan')))}]",
        f"- n_paired = {h2.get('n_paired', 0)}",
        f"- ceiling = {_fmt(h2.get('h2_ceiling', H2_LIFT_DIFF_CEILING), p=2)}",
        f"- **verdict = {h2.get('verdict', '?')}**",
        "",
    ]

    h1_sec = agg.get("h1_secondary_debate_vs_equal_compute_orig")
    if h1_sec:
        lines += [
            "## H1 secondary - debate vs equal-compute on orig (burden-of-proof)",
            "",
            f"- Δ_mean = **{_fmt(h1_sec.get('delta_mean', float('nan')))}**",
            f"- 95% CI = "
            f"[{_fmt(h1_sec.get('delta_ci_lo', float('nan')))}, "
            f"{_fmt(h1_sec.get('delta_ci_hi', float('nan')))}]",
            f"- n_paired = {h1_sec.get('n_paired', 0)}",
            f"- verdict_observational = {h1_sec.get('verdict_observational', '?')}",
            "",
            f"> {h1_sec.get('note', '')}",
            "",
        ]

    lines += [
        "## Per-system marginal pass^k",
        "",
        "| system | arm | n_rows | pass^k | CI |",
        "|---|---|---|---|---|",
    ]
    for sys_name, by_arm in agg.get("arm_pass_at_k_by_system", {}).items():
        for arm_name, m in by_arm.items():
            lines.append(
                f"| `{sys_name}` | `{arm_name}` | {int(m['n_rows'])} | "
                f"{_fmt(m['pass_at_k'])} | "
                f"[{_fmt(m['ci_lo'])}, {_fmt(m['ci_hi'])}] |"
            )
    lines.append("")

    lines += [
        "## Per-stratum Δ (debate - baseline) on orig",
        "",
        "| stratum | n_rows | rate_debate | rate_baseline | Δ |",
        "|---|---|---|---|---|",
    ]
    for cat, st in sorted(agg.get("per_stratum_debate_vs_baseline_orig", {}).items()):
        lines.append(
            f"| {cat} | {int(st['n_rows'])} | {_fmt(st['rate_a'])} | "
            f"{_fmt(st['rate_b'])} | {_fmt(st['delta'])} |"
        )
    lines.append("")

    para_st = agg.get("per_stratum_debate_vs_baseline_paraphrase", {})
    if para_st:
        lines += [
            "## Per-stratum Δ (debate - baseline) on paraphrase_informal",
            "",
            "| stratum | n_rows | rate_debate | rate_baseline | Δ |",
            "|---|---|---|---|---|",
        ]
        for cat, st in sorted(para_st.items()):
            lines.append(
                f"| {cat} | {int(st['n_rows'])} | {_fmt(st['rate_a'])} | "
                f"{_fmt(st['rate_b'])} | {_fmt(st['delta'])} |"
            )
        lines.append("")

    amp = agg.get("h3_amplification_signal", {})
    if amp.get("n_debate_cells"):
        lines += [
            "## H3 (observational) - amplification signal",
            "",
            f"- n_debate_cells = {amp.get('n_debate_cells')}",
            f"- amplification_warnings = {amp.get('n_amplification_warnings')} "
            f"({_fmt(100 * amp.get('fraction_warnings', 0), p=1)}%)",
            f"- mean family_overlap = {_fmt(amp.get('mean_family_overlap', float('nan')))}",
            f"- decayed_trajectories = {amp.get('n_decayed_trajectories')} "
            f"({_fmt(100 * amp.get('fraction_decayed_trajectories', 0), p=1)}%)",
            "",
            "Mean per-round disagreement_score:",
            "",
        ]
        per_round = amp.get("mean_disagreement_per_round", {})
        for r in sorted(per_round, key=int):
            lines.append(f"- round {r}: {_fmt(per_round[r])}")
        lines.append("")

    cost = agg.get("h5_cost_ratio", {})
    if cost.get("per_system"):
        lines += [
            "## H5 (sanity) - cost-per-decision",
            "",
            "| system | n_cells | total_lm_calls | mean_calls_per_cell |",
            "|---|---|---|---|",
        ]
        for sys_name, m in cost["per_system"].items():
            lines.append(
                f"| `{sys_name}` | {int(m['n_cells'])} | "
                f"{int(m['total_lm_calls'])} | "
                f"{_fmt(m['mean_calls_per_cell'], p=2)} |"
            )
        lines.append("")
        if cost.get("ratios", {}).get("debate_over_baseline"):
            r = cost["ratios"]["debate_over_baseline"]
            lines.append(
                f"- debate/baseline ratio = **{_fmt(r['ratio'], p=2)}x** "
                f"(expected {r['expected_min']}-{r['expected_max']}x; "
                f"sanity = {r['sanity']})"
            )
        if cost.get("ratios", {}).get("equal_compute_over_baseline"):
            r = cost["ratios"]["equal_compute_over_baseline"]
            lines.append(
                f"- equal-compute/baseline ratio = **{_fmt(r['ratio'], p=2)}x** "
                f"(expected ~{r['expected']}x by construction)"
            )
        lines.append("")

    err = agg.get("error_breakdown_by_system", {})
    if err:
        lines += [
            "## Error breakdown (per system)",
            "",
            "| system | status | count |",
            "|---|---|---|",
        ]
        for sys_name, status_counts in err.items():
            for status, n in sorted(status_counts.items(), key=lambda kv: -kv[1]):
                lines.append(f"| `{sys_name}` | `{status}` | {n} |")
        lines.append("")

    carve = agg.get("meaningfully_different_carveout")
    if carve and carve.get("n_low_quality_paraphrases", 0) > 0:
        lines += [
            "## Carve-out: H1 excluding low-quality paraphrases (diagnostic)",
            "",
            f"- excluded {carve['n_low_quality_paraphrases']} rows whose paraphrase "
            "came back semantically identical (is_meaningfully_different=False)",
        ]
        if carve.get("h1_excluding_low_quality"):
            h = carve["h1_excluding_low_quality"]
            lines += [
                f"- Δ_mean = {_fmt(h.get('delta_mean', float('nan')))}",
                f"- 95% CI = "
                f"[{_fmt(h.get('delta_ci_lo', float('nan')))}, "
                f"{_fmt(h.get('delta_ci_hi', float('nan')))}]",
                f"- verdict = {h.get('verdict', '?')}",
            ]
        lines.append("")
        lines.append(f"> {carve.get('note', '')}")
        lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--result", type=Path, default=DEFAULT_RESULT)
    p.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    p.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    p.add_argument("--bootstrap-B", type=int, default=DEFAULT_BOOTSTRAP_B)
    p.add_argument(
        "--corpus",
        type=Path,
        default=DEFAULT_CORPUS,
        help="probe corpus for the is_meaningfully_different carve-out",
    )
    args = p.parse_args(argv)

    if not args.result.exists():
        print(f"ERROR: probe-result not found at {args.result}", file=sys.stderr)
        return 2

    probe = json.loads(args.result.read_text(encoding="utf-8"))

    t0 = time.monotonic()
    agg = _aggregate(probe, b=args.bootstrap_B, corpus_path=args.corpus)
    wall = time.monotonic() - t0

    meta = {
        "pre_reg": probe.get("pre_reg", "?"),
        "pre_reg_commit": _resolve_pre_reg_commit(probe.get("pre_reg", "")) or "?",
        "run_id": probe.get("run_id", "?"),
        "run_label": probe.get("run_label", "?"),
        "wall_seconds": probe.get("wall_seconds", float("nan")),
        "trace_path": probe.get("trace_path", "?"),
        "bootstrap_B": args.bootstrap_B,
        "analyzer_wall_seconds": wall,
    }

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(
        json.dumps({"meta": meta, **agg}, indent=2, sort_keys=False, default=str),
        encoding="utf-8",
    )
    args.out_md.write_text(_render_markdown(agg, meta), encoding="utf-8")

    print(
        f"[exp059_analyze] wrote {args.out_json} + {args.out_md} (wall {wall:.1f}s)",
        file=sys.stderr,
    )
    h1v = agg.get("h1_primary_debate_vs_baseline_orig", {}).get("verdict", "?")
    h2v = agg.get("h2_contamination_lift_invariance", {}).get("verdict", "?")
    print(f"[exp059_analyze] H1={h1v} H2={h2v}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
