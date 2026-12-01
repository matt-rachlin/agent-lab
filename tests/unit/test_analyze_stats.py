"""pass^k + bootstrap CI tests."""

from __future__ import annotations

import math

import pytest

from lab.analyze.stats import (
    MULTIPLICITY_THRESHOLD,
    benjamini_hochberg,
    bootstrap_ci,
    cluster_bootstrap_ci,
    pass_at_1,
    pass_caret_k,
    per_cell_stats,
    per_model_reliability,
    report_with_multiplicity,
)


def test_pass_at_1() -> None:
    assert pass_at_1([True, True, True, True]) == 1.0
    assert pass_at_1([False, False, False, False]) == 0.0
    assert pass_at_1([True, False, True, False]) == 0.5
    assert pass_at_1([]) == 0.0


def test_pass_caret_k_all_pass() -> None:
    # 8/8 → pass^8 = 1
    assert pass_caret_k([True] * 8, 8) == 1.0
    # 7/8 → pass^8 = 0
    assert pass_caret_k([True] * 7 + [False], 8) == 0.0


def test_pass_caret_k_partial() -> None:
    # 6/8 → pass^4 = C(6,4)/C(8,4) = 15/70 ≈ 0.214
    assert abs(pass_caret_k([True] * 6 + [False, False], 4) - 15 / 70) < 1e-9


def test_pass_caret_k_invalid() -> None:
    # k <= 0 is invalid input → defensive 0.0.
    assert pass_caret_k([True], 0) == 0.0
    # k > n is INSUFFICIENT DATA → None (distinct from 0.0 = unreliable).
    assert pass_caret_k([True], 5) is None


def test_pass_caret_k_insufficient_vs_unreliable() -> None:
    # 3 seeds, all pass, but k=8 > n → None (can't estimate pass^8).
    assert pass_caret_k([True] * 3, 8) is None
    # 8 seeds, only 7 pass → 0.0 (estimable, and it's unreliable).
    assert pass_caret_k([True] * 7 + [False], 8) == 0.0


def test_bootstrap_ci_all_pass() -> None:
    mean, lo, hi, seed_used = bootstrap_ci([True] * 10, seed=42)
    assert mean == 1.0
    assert lo == 1.0
    assert hi == 1.0
    assert seed_used == 42


def test_bootstrap_ci_split() -> None:
    mean, lo, hi, seed_used = bootstrap_ci([True] * 5 + [False] * 5, seed=42, n_resamples=5000)
    assert abs(mean - 0.5) < 0.01
    assert lo < hi
    assert lo > 0.0
    assert hi < 1.0
    assert seed_used == 42


def test_per_cell_stats() -> None:
    rows = [
        {"model": "A", "task": "t1", "passed": True},
        {"model": "A", "task": "t1", "passed": True},
        {"model": "A", "task": "t1", "passed": False},
        {"model": "A", "task": "t1", "passed": True},
    ]
    stats = per_cell_stats(rows)
    assert len(stats) == 1
    s = stats[0]
    assert s.model == "A"
    assert s.task == "t1"
    assert s.n == 4
    assert s.pass_at_1 == 0.75


def test_per_model_reliability() -> None:
    # Model A: pass@1=1.0, pass^8 N/A (only 4 seeds → 0); two tasks averaged
    rows = [{"model": "A", "task": "t1", "passed": True}] * 4 + [
        {"model": "A", "task": "t2", "passed": True}
    ] * 4
    summary = per_model_reliability(rows)
    assert summary[0]["model"] == "A"
    assert summary[0]["pass_at_1_mean"] == 1.0


def test_per_model_reliability_excludes_low_seed_cells() -> None:
    """Cells with < RELIABILITY_K seeds are EXCLUDED from pass^8, not zeroed;
    the count is reported and reliability_ratio is computed on eligible cells."""
    # t1 has 8 seeds (all pass → pass^8=1, eligible); t2 has 3 seeds (excluded).
    rows = [{"model": "M", "task": "t1", "passed": True}] * 8 + [
        {"model": "M", "task": "t2", "passed": True}
    ] * 3
    summary = per_model_reliability(rows)
    row = summary[0]
    assert row["n_tasks"] == 2
    assert row["n_cells_excluded"] == 1, "the 3-seed cell must be excluded, not zeroed"
    # pass^8 mean is over the ONE eligible cell (=1.0), NOT dragged to 0.5 by t2.
    assert row["pass_caret_8_mean"] == 1.0
    assert row["reliability_ratio"] == 1.0


def test_per_model_reliability_all_cells_excluded() -> None:
    """No cell has enough seeds → pass^8 mean and ratio are None (n/a)."""
    rows = [{"model": "M", "task": "t1", "passed": True}] * 4
    row = per_model_reliability(rows)[0]
    assert row["n_cells_excluded"] == 1
    assert row["pass_caret_8_mean"] is None
    assert row["reliability_ratio"] is None
    assert row["pass_at_1_mean"] == 1.0  # capability still reported over all cells


# ---------------------------------------------------------------------------
# Benjamini-Hochberg FDR (ADR-004 amendment)
# ---------------------------------------------------------------------------


def test_benjamini_hochberg_empty_and_single() -> None:
    assert benjamini_hochberg([]) == []
    # One comparison: nothing to correct, value passes through (clamped).
    assert benjamini_hochberg([0.03]) == [0.03]


def test_benjamini_hochberg_known_fixture() -> None:
    """Fixed p-value vector vs the values R's p.adjust(method='BH') returns."""
    pvals = [0.001, 0.008, 0.039, 0.041, 0.042, 0.06, 0.074, 0.205]
    # R: p.adjust(c(0.001,0.008,0.039,0.041,0.042,0.06,0.074,0.205), "BH")
    expected = [
        0.008,
        0.032,
        0.0672,
        0.0672,
        0.0672,
        0.08,
        0.08457142857142856,
        0.205,
    ]
    got = benjamini_hochberg(pvals)
    assert len(got) == len(expected)
    for g, e in zip(got, expected, strict=True):
        assert math.isclose(g, e, rel_tol=1e-9, abs_tol=1e-12)


def test_benjamini_hochberg_monotone_and_clamped() -> None:
    # Adjusted q-values are monotone non-decreasing in the original p rank and
    # never exceed 1.0 even when n/rank scaling would blow past it.
    pvals = [0.9, 0.8, 0.95, 0.99]
    got = benjamini_hochberg(pvals)
    assert all(0.0 <= q <= 1.0 for q in got)
    # Sorting by raw p, adjusted values must be non-decreasing.
    paired = sorted(zip(pvals, got, strict=True))
    adj_in_order = [q for _, q in paired]
    assert adj_in_order == sorted(adj_in_order)


def test_benjamini_hochberg_preserves_input_order() -> None:
    # Smallest p is last in input; its adjusted value must come back last.
    pvals = [0.5, 0.2, 0.001]
    got = benjamini_hochberg(pvals)
    assert got[2] == min(got)


def test_benjamini_hochberg_rejects_out_of_range() -> None:
    with pytest.raises(ValueError, match="out of range"):
        benjamini_hochberg([0.5, 1.2])


def test_report_with_multiplicity_below_threshold_not_corrected() -> None:
    pvals = [0.001, 0.2, 0.3]  # 3 comparisons <= threshold
    rep = report_with_multiplicity(pvals)
    assert rep.corrected is False
    assert rep.method == "none"
    assert rep.adjusted_p is None
    assert rep.n_significant_raw == 1
    assert rep.n_significant_adjusted is None


def test_report_with_multiplicity_above_threshold_corrects() -> None:
    # 12 comparisons (> MULTIPLICITY_THRESHOLD): one strong signal plus five
    # borderline-significant raw p-values that FDR correction knocks out.
    pvals = [0.001, 0.03, 0.035, 0.04, 0.045, 0.048] + [0.5] * 6
    assert len(pvals) > MULTIPLICITY_THRESHOLD
    rep = report_with_multiplicity(pvals, alpha=0.05)
    assert rep.corrected is True
    assert rep.method == "benjamini-hochberg"
    assert rep.adjusted_p is not None
    # 6 look significant raw; only the strong signal survives FDR.
    assert rep.n_significant_raw == 6
    assert rep.n_significant_adjusted == 1


def test_report_with_multiplicity_labels_align() -> None:
    labels = [f"m{i}" for i in range(11)]
    pvals = [0.01] * 11
    rep = report_with_multiplicity(pvals, labels=labels)
    assert rep.labels == labels
    with pytest.raises(ValueError, match="labels length"):
        report_with_multiplicity(pvals, labels=labels[:-1])


# ---------------------------------------------------------------------------
# Cluster (block) bootstrap
# ---------------------------------------------------------------------------


def test_cluster_bootstrap_deterministic_seed() -> None:
    values = [1.0, 0.0, 1.0, 1.0, 0.0, 1.0]
    clusters = ["a", "a", "b", "b", "c", "c"]
    r1 = cluster_bootstrap_ci(values, clusters, B=1000, seed=7)
    r2 = cluster_bootstrap_ci(values, clusters, B=1000, seed=7)
    assert r1 == r2
    assert r1.seed_used == 7
    assert r1.effective_n == 3
    assert r1.n_obs == 6
    assert math.isclose(r1.mean, 4.0 / 6.0)


def test_cluster_bootstrap_wider_than_iid_when_clustered() -> None:
    """8 identical seeds per task across 5 tasks: the cluster CI must be WIDER
    than the i.i.d. CI, which is fooled into treating 40 rows as independent
    (EXP-025 'N=8 added zero independent signal; effective N = 5 tasks')."""
    # 5 tasks; 3 tasks all-pass, 2 tasks all-fail; 8 identical seeds each.
    values: list[float] = []
    clusters: list[str] = []
    for t in range(5):
        outcome = 1.0 if t < 3 else 0.0
        for _ in range(8):
            values.append(outcome)
            clusters.append(f"task{t}")
    cluster_res = cluster_bootstrap_ci(values, clusters, B=4000, seed=0)
    _iid_mean, iid_lo, iid_hi, _ = bootstrap_ci([bool(v) for v in values], seed=0, n_resamples=4000)
    assert cluster_res.effective_n == 5
    assert cluster_res.n_obs == 40
    cluster_width = cluster_res.ci_hi - cluster_res.ci_lo
    iid_width = iid_hi - iid_lo
    assert cluster_width > iid_width, "cluster CI must be wider than the i.i.d. CI"


def test_cluster_bootstrap_single_cluster_is_point_interval() -> None:
    r = cluster_bootstrap_ci([1.0, 0.0, 1.0], ["only", "only", "only"], seed=1)
    assert r.effective_n == 1
    assert r.ci_lo == r.ci_hi == r.mean


def test_cluster_bootstrap_empty() -> None:
    r = cluster_bootstrap_ci([], [], seed=1)
    assert r.effective_n == 0
    assert r.mean == 0.0


def test_cluster_bootstrap_length_mismatch() -> None:
    with pytest.raises(ValueError, match="length"):
        cluster_bootstrap_ci([1.0, 0.0], ["a"], seed=1)
