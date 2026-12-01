"""`deployable-vertical` certifier — metric / power / pass^k gates (WS3-M1/M2).

Verified-channel accuracy / FP with a bootstrap CI + pass^k over seeds, and the
fail-closed CERTIFIED / NOT_CERTIFIED / INCONCLUSIVE verdict (ADR-065/ADR-066).
The leakage-gate tests live in ``test_vertical_cert_leakage.py`` (they use the
real ``LeakageProbe``).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

import pytest

from lab.eval.vertical_cert import (
    BenchItem,
    EmittedResult,
    ThreeWayTally,
    VerticalCertConfig,
    certify_vertical,
)

# --------------------------------------------------------------------------- #
# Benchmark + pipeline stubs
# --------------------------------------------------------------------------- #


def make_benchmark(n_labelled: int, *, n_unassessable: int = 0) -> list[BenchItem]:
    items = [BenchItem(item_id=f"i{i}", gold=i) for i in range(n_labelled)]
    items += [BenchItem(item_id=f"u{j}", assessable=False) for j in range(n_unassessable)]
    return items


def accurate_pipeline(item: BenchItem, seed: int) -> Sequence[EmittedResult]:
    """Emits one verified, correct result per item (ignores seed → deterministic)."""
    return [EmittedResult(verdict="verified", value=item.gold, item_id=item.item_id)]


def wrong_pipeline(item: BenchItem, seed: int) -> Sequence[EmittedResult]:
    """Emits one verified but WRONG result per item (a context_wrong every time)."""
    return [EmittedResult(verdict="verified", value="__wrong__", item_id=item.item_id)]


def _bad_seed_pipeline(
    bad_seeds: set[int], wrong_frac: float
) -> Callable[[BenchItem, int], Sequence[EmittedResult]]:
    """A pipeline that is fully correct except on ``bad_seeds``, where a fraction
    of items are emitted wrong — used to drive per-seed pass^k below the floor."""

    def pipeline(item: BenchItem, seed: int) -> Sequence[EmittedResult]:
        idx = int(item.item_id[1:])  # "iN" -> N
        wrong = seed in bad_seeds and (idx % 100) < int(wrong_frac * 100)
        value = "__wrong__" if wrong else item.gold
        return [EmittedResult(verdict="verified", value=value, item_id=item.item_id)]

    return pipeline


# --------------------------------------------------------------------------- #
# Config validation
# --------------------------------------------------------------------------- #


def test_config_requires_exactly_one_metric() -> None:
    with pytest.raises(ValueError, match="exactly one"):
        VerticalCertConfig()  # neither
    with pytest.raises(ValueError, match="exactly one"):
        VerticalCertConfig(accuracy_floor=0.9, fp_ceiling=0.1)  # both
    assert VerticalCertConfig(accuracy_floor=0.9).metric == "accuracy"
    assert VerticalCertConfig(fp_ceiling=0.1).metric == "fp_rate"


# --------------------------------------------------------------------------- #
# Three-way FP instrument (EXP-053e): context_wrong = FP, unassessable excluded
# --------------------------------------------------------------------------- #


def test_three_way_tally_excludes_unassessable_from_denominator() -> None:
    bench = [
        BenchItem(item_id="a", gold=1),  # -> supported_true
        BenchItem(item_id="b", gold=2),  # -> context_wrong
        BenchItem(item_id="c", assessable=False),  # -> unassessable (no gold)
        BenchItem(item_id="d", gold=5),  # -> needs_review, excluded entirely
    ]

    def pipeline(item: BenchItem, seed: int) -> Sequence[EmittedResult]:
        table = {
            "a": EmittedResult(verdict="verified", value=1, item_id="a"),
            "b": EmittedResult(verdict="verified", value=999, item_id="b"),
            "c": EmittedResult(verdict="verified", value="whatever", item_id="c"),
            "d": EmittedResult(verdict="needs_review", value=5, item_id="d"),
        }
        return [table[item.item_id]]

    res = certify_vertical(
        bench,
        pipeline,
        VerticalCertConfig(fp_ceiling=0.1, n_seeds=1, k=1, min_items=1),
    )
    t: ThreeWayTally = res.tally
    assert (t.supported_true, t.context_wrong, t.unassessable) == (1, 1, 1)
    assert t.assessable == 2  # unassessable excluded from the denominator
    assert t.verified == 3  # needs_review not counted at all
    assert t.fp_rate == 0.5  # context_wrong / assessable
    assert res.metric == "fp_rate"
    assert res.point == 0.5
    assert res.n_unassessable == 1
    assert res.n_assessable == 2


# --------------------------------------------------------------------------- #
# (a-metric) accurate pipeline clears the floor → CERTIFIED (no probe)
# --------------------------------------------------------------------------- #


def test_accurate_pipeline_certified_accuracy_metric() -> None:
    bench = make_benchmark(40, n_unassessable=3)
    res = certify_vertical(
        bench,
        accurate_pipeline,
        VerticalCertConfig(accuracy_floor=0.9, n_seeds=8, k=8, n_boot=2000),
    )
    assert res.verdict == "CERTIFIED"
    assert res.point == 1.0
    assert res.ci_low == 1.0
    assert res.ci_high == 1.0
    assert res.passk == 1.0
    assert res.n_items_assessable == 40
    assert res.leakage is None
    # unassessable items produced verified-but-unscoreable emissions.
    assert res.n_unassessable == 8 * 3


def test_accurate_pipeline_certified_fp_metric() -> None:
    res = certify_vertical(
        make_benchmark(40),
        accurate_pipeline,
        VerticalCertConfig(fp_ceiling=0.05, n_seeds=8, k=8, n_boot=2000),
    )
    assert res.verdict == "CERTIFIED"
    assert res.verified_fp == 0.0
    assert res.ci_high <= 0.05


# --------------------------------------------------------------------------- #
# (c) low-accuracy / high-FP pipeline → NOT_CERTIFIED
# --------------------------------------------------------------------------- #


def test_low_accuracy_not_certified() -> None:
    res = certify_vertical(
        make_benchmark(40),
        wrong_pipeline,
        VerticalCertConfig(accuracy_floor=0.9, n_seeds=8, k=8, n_boot=2000),
    )
    assert res.verdict == "NOT_CERTIFIED"
    assert res.point == 0.0
    assert res.passk == 0.0  # every seed fails the floor → reliably unreliable
    assert any("MISS" in r for r in res.reasons)


def test_high_fp_not_certified() -> None:
    res = certify_vertical(
        make_benchmark(40),
        wrong_pipeline,
        VerticalCertConfig(fp_ceiling=0.1, n_seeds=8, k=8, n_boot=2000),
    )
    assert res.verdict == "NOT_CERTIFIED"
    assert res.verified_fp == 1.0
    assert any("EXCEEDS" in r for r in res.reasons)


# --------------------------------------------------------------------------- #
# (d) underpowered → INCONCLUSIVE
# --------------------------------------------------------------------------- #


def test_too_few_items_inconclusive() -> None:
    res = certify_vertical(
        make_benchmark(5),
        accurate_pipeline,
        VerticalCertConfig(accuracy_floor=0.9, n_seeds=8, k=8, min_items=30, n_boot=2000),
    )
    assert res.verdict == "INCONCLUSIVE"
    assert any("labelled item" in r for r in res.reasons)


def test_passk_not_estimable_inconclusive() -> None:
    # k > n_seeds → pass^k is None → fail-closed to INCONCLUSIVE (not certified).
    res = certify_vertical(
        make_benchmark(40),
        accurate_pipeline,
        VerticalCertConfig(accuracy_floor=0.9, n_seeds=4, k=8, min_items=30, n_boot=2000),
    )
    assert res.verdict == "INCONCLUSIVE"
    assert res.passk is None
    assert any("not estimable" in r for r in res.reasons)


# --------------------------------------------------------------------------- #
# pass^k fail-closed: reliable-per-seed required even when pooled metric passes
# --------------------------------------------------------------------------- #


def test_passk_below_floor_not_certified_though_pooled_metric_ok() -> None:
    # 6/8 seeds fully correct; 2 seeds are 60%-wrong. Pooled accuracy stays well
    # above the 0.5 floor (CI clears), but two seeds miss the per-seed floor, so
    # pass^8 = 0.0 < passk_floor=1.0 → NOT_CERTIFIED. This is the fail-closed
    # reliability gate: a system that is unreliable across seeds is not deployable
    # even if its average clears the bar.
    pipeline = _bad_seed_pipeline(bad_seeds={6, 7}, wrong_frac=0.6)
    res = certify_vertical(
        make_benchmark(20),
        pipeline,
        VerticalCertConfig(accuracy_floor=0.5, n_seeds=8, k=8, min_items=10, n_boot=2000),
    )
    assert res.per_seed_pass.count(True) == 6
    assert res.per_seed_pass.count(False) == 2
    assert res.passk == 0.0
    assert res.ci_low >= 0.5  # pooled metric would have passed on its own
    assert res.verdict == "NOT_CERTIFIED"
    assert any("pass^8" in r and "MISS" in r for r in res.reasons)


# --------------------------------------------------------------------------- #
# CI-aware gate: a point estimate above the floor with a CI dipping below misses
# --------------------------------------------------------------------------- #


def test_ci_aware_gate_wide_ci_is_inconclusive() -> None:
    # ~92% accuracy on a modest N: the point clears a 0.9 floor but the bootstrap
    # CI is wide → INCONCLUSIVE rather than a claimed CERTIFIED.
    def near_floor_pipeline(item: BenchItem, seed: int) -> Sequence[EmittedResult]:
        idx = int(item.item_id[1:])
        value = "__wrong__" if idx % 12 == 0 else item.gold  # ~8% wrong
        return [EmittedResult(verdict="verified", value=value, item_id=item.item_id)]

    res = certify_vertical(
        make_benchmark(24),
        near_floor_pipeline,
        VerticalCertConfig(
            accuracy_floor=0.9, n_seeds=8, k=8, min_items=10, max_ci_width=0.05, n_boot=2000
        ),
    )
    assert res.verdict == "INCONCLUSIVE"
    assert any("CI width" in r for r in res.reasons)


def test_needs_review_and_escalated_never_enter_the_metric() -> None:
    bench = make_benchmark(30)

    def escalating(item: BenchItem, seed: int) -> Sequence[EmittedResult]:
        # Emit a WRONG verified result AND a correct escalated one; only the
        # verified (wrong) one may count → accuracy must be 0.
        return [
            EmittedResult(verdict="verified", value="__wrong__", item_id=item.item_id),
            EmittedResult(verdict="escalated", value=item.gold, item_id=item.item_id),
        ]

    res = certify_vertical(
        bench,
        escalating,
        VerticalCertConfig(accuracy_floor=0.5, n_seeds=8, k=8, min_items=10, n_boot=2000),
    )
    assert res.point == 0.0
    assert res.verdict == "NOT_CERTIFIED"
