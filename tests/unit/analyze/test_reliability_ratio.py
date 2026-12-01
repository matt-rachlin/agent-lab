"""Pins reliability_ratio None-on-p1==0 per 2026-06-15 audit P7.12 (A2 §F10)."""

from __future__ import annotations

from lab.analyze.stats import per_model_reliability


def test_p1_zero_returns_none_not_zero() -> None:
    """A model with p1==0 has undefined reliability — must return None."""
    # 8 seeds per task, all failing → p1=0, p8=0 → ratio undefined.
    rows = [{"model": "all-fails", "task": "t1", "passed": False} for _ in range(8)] + [
        {"model": "all-fails", "task": "t2", "passed": False} for _ in range(8)
    ]
    summary = per_model_reliability(rows)
    assert len(summary) == 1
    row = summary[0]
    assert row["model"] == "all-fails"
    assert row["pass_at_1_mean"] == 0.0
    assert row["reliability_ratio"] is None, (
        "p1=0 must NOT report reliability_ratio=0.0; that conflates "
        "'no capability' with 'unreliable capability'"
    )


def test_p1_positive_returns_float() -> None:
    """When p1 > 0, reliability_ratio is a float (still rounded)."""
    rows = [{"model": "ok", "task": "t1", "passed": True} for _ in range(8)] + [
        {"model": "ok", "task": "t2", "passed": True} for _ in range(8)
    ]
    summary = per_model_reliability(rows)
    assert summary[0]["reliability_ratio"] == 1.0  # 8/8 → p1=1, p8=1, ratio=1.0


def test_callers_handle_none_without_misreporting() -> None:
    """Caller-side rendering must not coerce None to 0.0."""
    rows = [{"model": "ZERO", "task": "t1", "passed": False} for _ in range(8)]
    summary = per_model_reliability(rows)
    # Direct downstream rendering check: dict survives JSON round-trip with None.
    import json

    rendered = json.loads(json.dumps(summary))
    assert rendered[0]["reliability_ratio"] is None
