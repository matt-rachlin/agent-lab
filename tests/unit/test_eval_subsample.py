"""Unit tests for the continuous-eval sampling mode added in Wave 1.

Asserts:
1. ``sample_pct=100.0`` returns the input unchanged (default behavior).
2. ``sample_pct=0.0`` returns an empty list.
3. Subsampling is deterministic for a fixed seed (same input + same
   seed = same subset).
4. Subsampling is stable: appending new runs at the tail doesn't change
   whether prior runs are in/out of the subset.
5. The kept fraction is approximately ``sample_pct/100`` on a large input.
6. Different seeds produce different subsets.
"""

from __future__ import annotations

from lab.eval.framework import RunRow, _subsample_runs


def _make_runs(n: int) -> list[RunRow]:
    return [
        RunRow(
            run_id=f"r-{i:06d}",
            experiment_id=1,
            model_id=1,
            model_litellm_id="qwen3-4b",
            task_id=1,
            seed=i,
            status="done",
            tokens_in=10,
            tokens_out=20,
            latency_ms=100,
            cost_usd=0.0,
            trace_path=None,
            response_text="x",
        )
        for i in range(n)
    ]


def test_sample_pct_100_returns_input_unchanged() -> None:
    runs = _make_runs(50)
    out = _subsample_runs(runs, sample_pct=100.0, sample_seed=42)
    # Bit-identical (same objects, same order).
    assert out is runs or out == runs


def test_sample_pct_0_returns_empty() -> None:
    runs = _make_runs(50)
    out = _subsample_runs(runs, sample_pct=0.0, sample_seed=42)
    assert out == []


def test_subsample_deterministic_same_seed_same_subset() -> None:
    runs = _make_runs(500)
    a = _subsample_runs(runs, sample_pct=10.0, sample_seed=7)
    b = _subsample_runs(runs, sample_pct=10.0, sample_seed=7)
    assert [r.run_id for r in a] == [r.run_id for r in b]
    # And the subset is reasonably sized (~10% of 500 = 50, ±20%).
    assert 30 <= len(a) <= 70


def test_subsample_stable_when_tail_appended() -> None:
    """Adding new runs at the tail must not change membership of prior runs."""
    runs0 = _make_runs(500)
    sub0 = {r.run_id for r in _subsample_runs(runs0, sample_pct=10.0, sample_seed=11)}
    runs1 = runs0 + _make_runs(50)[:50]  # append 50 fresh-id runs
    # Re-id the appended ones so they don't collide.
    extra = [
        RunRow(
            run_id=f"r-extra-{i:04d}",
            experiment_id=1,
            model_id=1,
            model_litellm_id="qwen3-4b",
            task_id=1,
            seed=i,
            status="done",
            tokens_in=10,
            tokens_out=20,
            latency_ms=100,
            cost_usd=0.0,
            trace_path=None,
            response_text="x",
        )
        for i in range(50)
    ]
    runs1 = runs0 + extra
    sub1_ids = {r.run_id for r in _subsample_runs(runs1, sample_pct=10.0, sample_seed=11)}
    # Every original run that was in the subset is still in it. The
    # converse may not hold (no extra runs were added in sub0), but
    # stability is the property under test.
    for rid in sub0:
        assert rid in sub1_ids, f"prior run {rid} dropped after tail append"


def test_different_seeds_produce_different_subsets() -> None:
    runs = _make_runs(500)
    a = {r.run_id for r in _subsample_runs(runs, sample_pct=10.0, sample_seed=1)}
    b = {r.run_id for r in _subsample_runs(runs, sample_pct=10.0, sample_seed=2)}
    # Substantial overlap is expected (both pick ~10% of the same pool),
    # but the seeds should diverge enough that they're not identical.
    assert a != b


def test_subsample_pct_approximates_target_fraction() -> None:
    """On a large sample, 1% subsample should be near 1% of the input."""
    runs = _make_runs(10_000)
    out = _subsample_runs(runs, sample_pct=1.0, sample_seed=42)
    # Expect ~100; allow ±50% slack for variance.
    assert 50 <= len(out) <= 150


def test_subsample_pct_5pct_target() -> None:
    runs = _make_runs(10_000)
    out = _subsample_runs(runs, sample_pct=5.0, sample_seed=42)
    assert 400 <= len(out) <= 600
