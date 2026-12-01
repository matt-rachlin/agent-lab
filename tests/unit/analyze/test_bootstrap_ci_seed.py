"""Pins bootstrap_ci seed-None behavior per 2026-06-15 audit P7.12 (A2 §F10)."""

from __future__ import annotations

from lab.analyze.stats import bootstrap_ci


def test_seed_none_produces_different_intervals_on_consecutive_calls() -> None:
    """seed=None must derive a fresh seed each call (different rng streams).

    The invariant is a *fresh seed per call* (audit P7.12): the returned
    ``seed_used`` differs across calls. Distinct streams then follow by
    construction — ``np.random.default_rng(seed)`` is seeded solely by the
    seed. We do NOT compare the CI bounds themselves: for a small boolean
    sample the percentile bounds are quantised onto a coarse grid and coincide
    across seeds an appreciable fraction of the time (~40% for n=10), which
    would make the assertion flaky. Seed distinctness is the exact, non-flaky
    invariant.
    """
    sample = [True] * 3 + [False] * 7
    seeds = [bootstrap_ci(sample, seed=None, n_resamples=500)[3] for _ in range(8)]
    # 64-bit os.urandom-derived seeds: collision probability is ~1e-18.
    assert len(set(seeds)) == len(seeds), "seed=None should yield a distinct seed each call"


def test_seed_int_is_reproducible() -> None:
    sample = [True] * 3 + [False] * 7
    a = bootstrap_ci(sample, seed=123, n_resamples=500)
    b = bootstrap_ci(sample, seed=123, n_resamples=500)
    assert a == b, "explicit seed must be reproducible"
    assert a[3] == 123


def test_seed_returned_for_audit() -> None:
    sample = [True, False, True]
    _mean, _lo, _hi, seed_used = bootstrap_ci(sample, seed=None, n_resamples=200)
    # 64-bit positive
    assert isinstance(seed_used, int)
    assert seed_used >= 0
    assert seed_used.bit_length() <= 63
