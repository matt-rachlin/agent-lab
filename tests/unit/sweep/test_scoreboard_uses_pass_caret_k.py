"""Asserts the scoreboard's reliability axis uses pass^k, not min-pass-rate.

Added by 2026-06-15 audit P1.1 — see _audit/20260615T164700Z/REPORT.md §1.
"""

from __future__ import annotations

import random

from lab.analyze.scoreboard import (
    CAPABILITY_SUITES,
    RELIABILITY_K_DEFAULT,
    _reliability_pass_caret_k,
    build_entries,
)
from lab.analyze.stats import pass_caret_k


def _row(
    suite: str, passed: bool, *, evaluator: str = "bfcl_ast_match", tokens_out: int = 1
) -> dict:
    return {
        "model": "m",
        "config_hash": "h",
        "suite": suite,
        "evaluator": evaluator,
        "passed": passed,
        "score": 1.0 if passed else 0.0,
        "tokens_out": tokens_out,
    }


def test_uniform_passes_yield_reliability_one():
    """All seeds pass every suite → pass^k == 1.0 → reliability == 1.0."""
    # 8 passing rows on bfcl + 8 passing rows on harbor.
    suite_a = CAPABILITY_SUITES[0]
    suite_b = CAPABILITY_SUITES[1]
    rows = [_row(suite_a, True) for _ in range(8)] + [_row(suite_b, True) for _ in range(8)]
    entry = build_entries(rows)[0]
    assert entry.reliability == 1.0


def test_one_seed_failure_drops_reliability_below_mean():
    """Mean 0.9 with one tail-fail → pass^k strictly < 0.9.

    Under the old `min(capability.values())` semantics this would have been
    0.9 (mean pass rate of the single suite). Under pass^k with k>=2 the tail
    risk is correctly priced in.
    """
    suite_a = CAPABILITY_SUITES[0]
    # 9 of 10 seeds pass → mean is 0.9.
    rows = [_row(suite_a, True) for _ in range(9)] + [_row(suite_a, False)]
    entry = build_entries(rows)[0]
    assert entry.reliability is not None
    # Mean is 0.9 (what the old min-based reliability would have returned).
    assert entry.capability[suite_a] == 0.9
    # The new pass^k axis must be strictly less than the mean.
    assert entry.reliability < 0.9


def test_property_pass_caret_k_le_min_pass_rate():
    """For any seed vector in [0,1], reliability <= min(seed_passes).

    Uses bool vectors (the only thing build_entries actually consumes); the
    invariant `pass^k(v) <= mean(v) == min` holds trivially for booleans but
    the test exists so a future refactor that mistakenly returns mean (the
    audited bug) is caught.
    """
    random.seed(7)
    suite_a = CAPABILITY_SUITES[0]
    for _ in range(50):
        # RM-5: suites with < RELIABILITY_K_DEFAULT seeds are excluded from the
        # reliability axis, so sample above the k floor to keep the property
        # meaningful.
        n = random.randint(RELIABILITY_K_DEFAULT, RELIABILITY_K_DEFAULT + 8)
        passes = [random.random() < 0.7 for _ in range(n)]
        if not any(passes):
            # all-fail vector — pass^k is 0 and min is 0; skip to avoid the
            # trivial case dominating the loop.
            continue
        rows = [_row(suite_a, p) for p in passes]
        entry = build_entries(rows)[0]
        # The "min seed pass" for a bool vector is the mean (since the only
        # values are 0/1 — the invariant we care about is pass^k <= mean,
        # which is the property the old min-based code violated).
        assert entry.reliability is not None
        assert entry.reliability <= entry.capability[suite_a] + 1e-9


def test_worst_suite_dominates_reliability():
    """Two suites: one perfect, one tail-fail → reliability == the bad suite's pass^k."""
    suite_a = CAPABILITY_SUITES[0]  # perfect
    suite_b = CAPABILITY_SUITES[1]  # tail-fail
    rows = [_row(suite_a, True) for _ in range(8)]
    rows += [_row(suite_b, True) for _ in range(7)] + [_row(suite_b, False)]
    entry = build_entries(rows)[0]
    # The bad suite has 7/8 pass; with k = min(RELIABILITY_K_DEFAULT, 8) = 8,
    # pass^8(7-of-8) = C(7,8)/C(8,8) = 0.
    expected = pass_caret_k([True] * 7 + [False], min(RELIABILITY_K_DEFAULT, 8))
    assert entry.reliability == expected
    assert entry.reliability < entry.capability[suite_a]


def test_helper_returns_none_when_no_suite_has_enough_seeds():
    """If every suite has < FLOOR seeds the reliability axis is None (incomplete)."""
    # Only 1 seed each → below the k=2 floor for pass^k.
    cap_passes: dict[str, list[bool]] = {
        CAPABILITY_SUITES[0]: [True],
        CAPABILITY_SUITES[1]: [True],
    }
    assert _reliability_pass_caret_k(cap_passes) is None
