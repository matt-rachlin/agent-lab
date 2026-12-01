"""Unit tests for `lab.observability.spend.match_spend`.

Guards the 2026-07-10 review HIGH: the cost backfill used to match spend rows
by loose model prefix (`model.split("-")[0] in sm`) and take `max()`, writing
the most expensive nearby *different-model* spend into `cost_usd`. The fix is
exact model-id match + nearest-in-time, or NULL when there is no match.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from lab.observability.spend import match_spend

_T0 = datetime(2026, 7, 10, 12, 0, 0)


def test_exact_model_match_nearest_in_time() -> None:
    idx = [
        ("gpt-oss-20b", _T0 + timedelta(seconds=20), 0.05),  # farther
        ("gpt-oss-20b", _T0 + timedelta(seconds=2), 0.01),  # nearest
    ]
    # Nearest-in-time wins (0.01), NOT max (0.05).
    assert match_spend("gpt-oss-20b", _T0, idx) == 0.01


def test_no_prefix_bleed_between_models() -> None:
    """A `gpt-4o` spend must NOT be matched to a `gpt-oss-20b` run."""
    idx = [
        ("gpt-4o", _T0 + timedelta(seconds=1), 9.99),  # expensive different model
    ]
    # Old prefix logic (`gpt` in `gpt-4o`) + max() would have written 9.99.
    assert match_spend("gpt-oss-20b", _T0, idx) is None


def test_no_match_outside_window_returns_none() -> None:
    idx = [("gpt-oss-20b", _T0 + timedelta(seconds=45), 0.02)]
    assert match_spend("gpt-oss-20b", _T0, idx) is None


def test_empty_index_returns_none() -> None:
    assert match_spend("any-model", _T0, []) is None


def test_exact_match_within_window_before_and_after() -> None:
    idx = [
        ("m", _T0 - timedelta(seconds=5), 0.03),  # 5s before, nearest
        ("m", _T0 + timedelta(seconds=10), 0.04),
    ]
    assert match_spend("m", _T0, idx) == 0.03


def test_picks_correct_model_among_many() -> None:
    idx = [
        ("gpt-4o", _T0 + timedelta(seconds=1), 5.0),
        ("gpt-oss-20b", _T0 + timedelta(seconds=3), 0.02),
        ("claude-opus", _T0 + timedelta(seconds=1), 8.0),
    ]
    assert match_spend("gpt-oss-20b", _T0, idx) == 0.02
