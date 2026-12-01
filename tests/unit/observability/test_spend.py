"""Unit tests for cost.match_spend (spend.py).

This function is a regression guard for the 2026-07-10 review HIGH: the old
logic loose-prefix matched and took max(), writing the most expensive nearby
*different-model* spend into the ledger. These tests pin the fixed behavior:
EXACT model match only, nearest-in-time within the window, else None.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from lab.observability.spend import match_spend

T0 = datetime(2026, 7, 1, 12, 0, 0, tzinfo=UTC)


def _at(sec: float) -> datetime:
    return T0 + timedelta(seconds=sec)


def test_exact_model_within_window_matches() -> None:
    idx = [("gpt-4o-mini", _at(2), 0.05)]
    assert match_spend("gpt-4o-mini", T0, idx) == 0.05


def test_different_model_never_matches_even_if_closer() -> None:
    """The core regression: a nearer different-model spend must NOT be chosen."""
    idx = [
        ("claude-opus-4-7", _at(0), 9.99),  # same time, WRONG model, expensive
        ("gpt-4o-mini", _at(3), 0.02),  # correct model, slightly later
    ]
    assert match_spend("gpt-4o-mini", T0, idx) == 0.02


def test_no_exact_model_in_window_returns_none() -> None:
    idx = [("claude-opus-4-7", _at(1), 9.99)]
    assert match_spend("gpt-4o-mini", T0, idx) is None


def test_picks_nearest_in_time_among_same_model() -> None:
    idx = [
        ("m", _at(-8), 1.0),
        ("m", _at(2), 2.0),  # nearest
        ("m", _at(20), 3.0),
    ]
    assert match_spend("m", T0, idx, window_sec=30.0) == 2.0


def test_window_boundary_is_exclusive() -> None:
    """A spend exactly window_sec away is outside the window (strict <)."""
    idx = [("m", _at(30), 5.0)]
    assert match_spend("m", T0, idx, window_sec=30.0) is None
    assert match_spend("m", T0, idx, window_sec=31.0) == 5.0


def test_empty_index_returns_none() -> None:
    assert match_spend("m", T0, []) is None
