"""Pins report's primary-evaluator pick to APPLICATION COUNT, not alphabetical
(audit correctness #17)."""

from __future__ import annotations

from lab.analyze.report import _pick_primary_evaluator


def test_picks_most_applied_not_alphabetical() -> None:
    # 'aaa' sorts first alphabetically but was applied only once; 'zzz' has the
    # most applications and must win.
    by_eval = [
        {"model": "m1", "evaluator": "aaa", "n": 1},
        {"model": "m1", "evaluator": "zzz", "n": 40},
        {"model": "m2", "evaluator": "zzz", "n": 40},
    ]
    assert _pick_primary_evaluator(by_eval) == "zzz"


def test_sums_counts_across_models() -> None:
    by_eval = [
        {"model": "m1", "evaluator": "aaa", "n": 30},
        {"model": "m2", "evaluator": "aaa", "n": 30},  # aaa total = 60
        {"model": "m1", "evaluator": "bbb", "n": 50},  # bbb total = 50
    ]
    assert _pick_primary_evaluator(by_eval) == "aaa"


def test_tie_breaks_alphabetically() -> None:
    by_eval = [
        {"model": "m1", "evaluator": "bbb", "n": 10},
        {"model": "m1", "evaluator": "aaa", "n": 10},
    ]
    assert _pick_primary_evaluator(by_eval) == "aaa"
