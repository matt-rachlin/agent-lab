"""Pass@k / pass^k / bootstrap CIs."""

from __future__ import annotations

import logging
import math
import os
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

_log = logging.getLogger(__name__)


def pass_at_1(passes: Sequence[bool]) -> float:
    """Mean pass rate over the seeds."""
    if not passes:
        return 0.0
    return float(sum(1 for p in passes if p)) / len(passes)


def pass_caret_k(passes: Sequence[bool], k: int) -> float | None:
    """pass^k — empirical probability that ALL of k random draws (without replacement) pass.

    For a (model, task) cell with N seeds where M pass:
        pass^k = C(M, k) / C(N, k)   when k <= N.

    Returns ``None`` when ``k > n`` (INSUFFICIENT DATA — the cell has fewer than
    ``k`` seeds, so pass^k is not estimable). This is deliberately distinct from
    ``0.0`` (which means *unreliable*: enough seeds, but not all k drawn pass).
    Audit correctness #5: conflating the two made a cell that simply lacked
    seeds look identical to a cell that reliably failed. ``k <= 0`` is invalid
    input and still returns ``0.0`` (defensive).
    """
    n = len(passes)
    if k <= 0:
        return 0.0
    if k > n:
        return None
    m = sum(1 for p in passes if p)
    if m < k:
        return 0.0
    return math.comb(m, k) / math.comb(n, k)


def bootstrap_ci(
    passes: Sequence[bool],
    *,
    confidence: float = 0.95,
    n_resamples: int = 2000,
    seed: int | None = None,
) -> tuple[float, float, float, int]:
    """(mean, lo, hi, seed_used) percentile-bootstrap CI of the pass rate.

    Audit P7.12 (A2 §F10): previously ``seed=0`` was the hard default, which
    made every caller silently reuse the same RNG stream. The new default is
    ``seed=None``: derive a fresh seed from ``os.urandom(8)`` and RETURN it
    so the caller can record what was used. Pass an explicit integer for
    reproducible behavior.
    """
    if seed is None:
        seed_used = int.from_bytes(os.urandom(8), "little", signed=False) & 0x7FFFFFFFFFFFFFFF
    else:
        seed_used = int(seed)
    if not passes:
        return 0.0, 0.0, 0.0, seed_used
    arr = np.array([1 if p else 0 for p in passes], dtype=np.int8)
    rng = np.random.default_rng(seed_used)
    means = []
    n = len(arr)
    for _ in range(n_resamples):
        idx = rng.integers(0, n, size=n)
        means.append(arr[idx].mean())
    alpha = (1.0 - confidence) / 2.0
    lo = float(np.quantile(means, alpha))
    hi = float(np.quantile(means, 1.0 - alpha))
    return float(arr.mean()), lo, hi, seed_used


# ---------------------------------------------------------------------------
# Multiple-comparison correction (ADR-004 amendment 2026-06-17)
# ---------------------------------------------------------------------------
#: When a campaign runs more than this many comparisons, ADR-004 requires the
#: analyze pipeline to report BH-adjusted p-values alongside the raw ones so a
#: reader is never handed an uncorrected significance count for a K x T sweep.
MULTIPLICITY_THRESHOLD = 10


def benjamini_hochberg(pvals: Sequence[float]) -> list[float]:
    """Benjamini-Hochberg FDR-adjusted p-values (q-values), original order.

    Standard step-up procedure: sort p-values ascending, scale each by
    ``n / rank``, then enforce monotonicity from the largest rank down and
    clamp to ``[0, 1]``. The returned list is aligned to the *input* order so
    a caller can zip it back against comparison labels.

    An empty input returns ``[]``. A single p-value is returned unchanged
    (clamped) — with one comparison there is nothing to correct.

    ADR-004 (2026-06-17 amendment): "report both raw and BH-adjusted p-values
    when more than 10 comparisons are in play." This is the correction that
    ``report_with_multiplicity`` applies; it is exposed separately so callers
    that already know they are in the multi-comparison regime can adjust
    directly.
    """
    n = len(pvals)
    if n == 0:
        return []
    for p in pvals:
        if not (0.0 <= p <= 1.0):
            raise ValueError(f"p-value out of range [0, 1]: {p!r}")
    # Rank ascending; ties keep a stable order (index) so the result is
    # deterministic regardless of the platform sort.
    order = sorted(range(n), key=lambda i: (pvals[i], i))
    adjusted_sorted: list[float] = [0.0] * n
    prev = 1.0
    # Walk from the largest p-value (rank n) down to the smallest (rank 1),
    # carrying the running minimum so the adjusted sequence is monotone.
    for pos in range(n - 1, -1, -1):
        rank = pos + 1
        scaled = pvals[order[pos]] * n / rank
        prev = min(prev, scaled)
        adjusted_sorted[pos] = min(prev, 1.0)
    result = [0.0] * n
    for pos, orig_idx in enumerate(order):
        result[orig_idx] = adjusted_sorted[pos]
    return result


@dataclass(frozen=True)
class MultiplicityReport:
    """Raw vs FDR-adjusted significance for a family of comparisons.

    ``corrected`` is True only when ``n_comparisons > MULTIPLICITY_THRESHOLD``;
    below the threshold BH correction is skipped (``adjusted_p`` is ``None``)
    and only the raw counts are reported, per the ADR-004 rule that the
    correction is required "when more than 10 comparisons are in play." The
    report always carries the raw p-values so nothing is hidden.
    """

    n_comparisons: int
    corrected: bool
    method: str  # 'benjamini-hochberg' | 'none'
    alpha: float
    raw_p: list[float]
    adjusted_p: list[float] | None
    n_significant_raw: int
    n_significant_adjusted: int | None
    labels: list[str] | None


def report_with_multiplicity(
    pvals: Sequence[float],
    *,
    labels: Sequence[str] | None = None,
    alpha: float = 0.05,
    threshold: int = MULTIPLICITY_THRESHOLD,
) -> MultiplicityReport:
    """Report raw and (above the threshold) BH-adjusted p-values.

    ADR-004 amendment: for K models x T tasks campaigns, a significance claim
    over many pairs must not be read off the raw p-values. This helper is the
    shared implementation of that rule — hand it the family of per-comparison
    p-values and it returns both the raw significant count and, once more than
    ``threshold`` comparisons are in play, the BH-adjusted p-values and the
    FDR-controlled significant count.

    ``labels`` (optional) must align 1:1 with ``pvals`` and is echoed back so
    the caller can render a table without re-zipping.
    """
    raw = [float(p) for p in pvals]
    n = len(raw)
    if labels is not None and len(labels) != n:
        raise ValueError(f"labels length {len(labels)} != pvals length {n}")
    n_sig_raw = sum(1 for p in raw if p < alpha)
    if n > threshold:
        adjusted = benjamini_hochberg(raw)
        n_sig_adj: int | None = sum(1 for q in adjusted if q < alpha)
        return MultiplicityReport(
            n_comparisons=n,
            corrected=True,
            method="benjamini-hochberg",
            alpha=alpha,
            raw_p=raw,
            adjusted_p=adjusted,
            n_significant_raw=n_sig_raw,
            n_significant_adjusted=n_sig_adj,
            labels=list(labels) if labels is not None else None,
        )
    return MultiplicityReport(
        n_comparisons=n,
        corrected=False,
        method="none",
        alpha=alpha,
        raw_p=raw,
        adjusted_p=None,
        n_significant_raw=n_sig_raw,
        n_significant_adjusted=None,
        labels=list(labels) if labels is not None else None,
    )


# ---------------------------------------------------------------------------
# Cluster (block) bootstrap — resample at the cluster level, not i.i.d.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ClusterBootstrapResult:
    """Cluster-bootstrap CI of a mean, resampling whole clusters.

    ``effective_n`` is the number of *distinct clusters* — the independent
    unit — not the number of underlying observations. A low-temperature body
    that produces 8 near-identical seeds per task contributes 1 to
    ``effective_n`` per task, which is the honest precision (EXP-025's "N=8
    added zero independent signal; effective N = 5 tasks").
    """

    mean: float
    ci_lo: float
    ci_hi: float
    effective_n: int
    n_obs: int
    seed_used: int


def cluster_bootstrap_ci(
    values: Sequence[float],
    clusters: Sequence[object],
    *,
    B: int = 5000,
    seed: int | None = None,
    confidence: float = 0.95,
) -> ClusterBootstrapResult:
    """Percentile CI of the mean of ``values``, resampling whole clusters.

    When observations are correlated *within* a cluster (e.g. 8 seeds of the
    same task from a near-deterministic body, or multiple items from one
    prompt), the i.i.d. ``bootstrap_ci`` treats each row as an independent
    draw and understates the CI width — it over-states precision. This helper
    resamples at the CLUSTER level: each bootstrap replicate draws
    ``effective_n`` clusters with replacement and pools their observations
    before taking the mean, so within-cluster correlation is preserved and the
    CI reflects the true number of independent units.

    Use ``cluster_bootstrap_ci`` (task-level clustering is the sweep default)
    whenever rows share a correlated grouping — seed x task cells from a
    low-temperature body, items nested under a prompt, runs nested under a
    model. Use the plain ``bootstrap_ci`` only when every row is genuinely an
    independent Bernoulli draw (e.g. one seed per task).

    ``values`` and ``clusters`` must align 1:1. ``seed=None`` derives a fresh
    seed from ``os.urandom`` and returns it (matching ``bootstrap_ci``); pass
    an explicit integer for reproducible output.
    """
    if len(values) != len(clusters):
        raise ValueError(f"values length {len(values)} != clusters length {len(clusters)}")
    if seed is None:
        seed_used = int.from_bytes(os.urandom(8), "little", signed=False) & 0x7FFFFFFFFFFFFFFF
    else:
        seed_used = int(seed)

    # Group observation values by cluster id, preserving a stable cluster order.
    by_cluster: dict[object, list[float]] = defaultdict(list)
    for v, c in zip(values, clusters, strict=True):
        by_cluster[c].append(float(v))
    cluster_ids = list(by_cluster.keys())
    effective_n = len(cluster_ids)
    n_obs = len(values)

    if effective_n == 0:
        return ClusterBootstrapResult(0.0, 0.0, 0.0, 0, 0, seed_used)

    grand_mean = float(np.mean([v for vs in by_cluster.values() for v in vs]))
    if effective_n == 1:
        # One cluster: no between-cluster variation is estimable. Report the
        # point mean with a degenerate (point) interval rather than a
        # misleadingly tight resampled one.
        return ClusterBootstrapResult(grand_mean, grand_mean, grand_mean, 1, n_obs, seed_used)

    # Pre-materialize per-cluster value arrays for fast pooling.
    cluster_arrays = [np.asarray(by_cluster[cid], dtype=np.float64) for cid in cluster_ids]
    rng = np.random.default_rng(seed_used)
    means = np.empty(B, dtype=np.float64)
    idx_hi = effective_n
    for b in range(B):
        drawn = rng.integers(0, idx_hi, size=effective_n)
        pooled = np.concatenate([cluster_arrays[i] for i in drawn])
        means[b] = pooled.mean()
    alpha = (1.0 - confidence) / 2.0
    lo = float(np.quantile(means, alpha))
    hi = float(np.quantile(means, 1.0 - alpha))
    return ClusterBootstrapResult(
        mean=grand_mean,
        ci_lo=lo,
        ci_hi=hi,
        effective_n=effective_n,
        n_obs=n_obs,
        seed_used=seed_used,
    )


#: Seed count below which pass^8 is not estimable; a cell with fewer seeds is
#: EXCLUDED from the reliability aggregate rather than counted as 0.0.
RELIABILITY_K = 8


@dataclass(frozen=True)
class CellStats:
    model: str
    task: str
    n: int
    pass_at_1: float
    # None => insufficient seeds for that k (distinct from 0.0 = unreliable).
    pass_caret_4: float | None
    pass_caret_8: float | None
    ci_lo: float
    ci_hi: float


def per_cell_stats(rows: list[dict[str, object]]) -> list[CellStats]:
    """Aggregate per-(model, task) pass^k + bootstrap CI from per-seed rows."""
    grouped: dict[tuple[str, str], list[bool]] = defaultdict(list)
    for r in rows:
        key = (str(r["model"]), str(r["task"]))
        grouped[key].append(bool(r["passed"]))

    out: list[CellStats] = []
    for (model, task), passes in sorted(grouped.items()):
        # Use a fixed seed here so per-cell tables are stable in reports;
        # callers that need fresh seeds invoke bootstrap_ci() directly.
        _mean, lo, hi, _seed = bootstrap_ci(passes, seed=0)
        out.append(
            CellStats(
                model=model,
                task=task,
                n=len(passes),
                pass_at_1=pass_at_1(passes),
                pass_caret_4=pass_caret_k(passes, 4),
                pass_caret_8=pass_caret_k(passes, 8),
                ci_lo=lo,
                ci_hi=hi,
            )
        )
    return out


def per_model_reliability(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    """Per-model aggregate: how reliable is each model across tasks?

    pass_at_1_mean  — averaged across ALL (model, task) cells (capability).
    pass_caret_8_mean — averaged across only the cells with >= RELIABILITY_K
                       seeds; cells with fewer are EXCLUDED, not counted as 0.0
                       (audit correctness #15: zero-penalizing a low-seed cell
                       understated reliability). ``None`` when no cell qualifies.
    n_cells_excluded — how many cells were dropped for having < RELIABILITY_K seeds.
    reliability_ratio — pass^8 / pass@1, in [0, 1]; closer to 1 = more reliable.
                       Both numerator and denominator are taken over the
                       reliability-eligible cells so the ratio stays in [0, 1].
                       Returns ``None`` when ``pass_at_1`` over eligible cells is
                       0 (capability floor unmet — ratio undefined, NOT 0.0) or
                       when no cell has enough seeds.
    """
    cells = per_cell_stats(rows)
    grouped: dict[str, list[CellStats]] = defaultdict(list)
    for c in cells:
        grouped[c.model].append(c)
    summary = []
    for model, cs in sorted(grouped.items()):
        if not cs:
            continue
        # Capability axis: over every cell.
        p1_all = float(np.mean([c.pass_at_1 for c in cs]))
        # Reliability axis: only cells with enough seeds for pass^8. A cell with
        # pass_caret_8 is None lacks the seeds and is EXCLUDED (not zero).
        eligible = [c for c in cs if c.pass_caret_8 is not None]
        n_excluded = len(cs) - len(eligible)
        if n_excluded:
            _log.info(
                "reliability: model=%s excluded %d/%d cell(s) with <%d seeds",
                model,
                n_excluded,
                len(cs),
                RELIABILITY_K,
            )
        p8: float | None
        ratio: float | None
        if eligible:
            p8 = float(np.mean([c.pass_caret_8 for c in eligible if c.pass_caret_8 is not None]))
            p1_eligible = float(np.mean([c.pass_at_1 for c in eligible]))
            if p1_eligible > 0:
                ratio = round(p8 / p1_eligible, 3)
            else:
                ratio = None
                _log.info("reliability_ratio: model=%s below capability floor (p1=0) — n/a", model)
        else:
            p8 = None
            ratio = None
            _log.info(
                "reliability_ratio: model=%s no cell with >=%d seeds — n/a", model, RELIABILITY_K
            )
        summary.append(
            {
                "model": model,
                "n_tasks": len(cs),
                "n_cells_excluded": n_excluded,
                "pass_at_1_mean": round(p1_all, 3),
                "pass_caret_8_mean": round(p8, 3) if p8 is not None else None,
                "reliability_ratio": ratio,
            }
        )
    return summary
