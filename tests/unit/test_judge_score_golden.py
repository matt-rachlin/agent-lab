"""Golden regression suite for the scale-aware judge parser.

Guards the 2026-07-10 review CRITICAL finding: the old parser clamped a 1-5
rubric reply to 1.0 before the scale was known, so every rubric-compliant
trajectory scored a perfect 1.0. The fix splits parsing (`parse_judge_score`,
raw + un-clamped) from rescaling (`rescale_to_unit`, per the *declared* scale)
so the numeric score flows through structurally.

Chosen 1-5 mapping: ``score / 5`` (1→0.2 … 5→1.0). See ``rescale_to_unit``.
"""

from __future__ import annotations

import pytest

from lab.eval.judge import parse_judge_response, parse_judge_score, rescale_to_unit

# ---------------------------------------------------------------------------
# parse_judge_score — raw, un-clamped extraction across reply shapes.
# ---------------------------------------------------------------------------


def test_strict_json_1_to_5() -> None:
    """The bug's exact failing case: {"score": 2} must survive as raw 2.0."""
    parsed = parse_judge_score('{"score": 2, "reasoning": "very likely failed"}')
    assert parsed is not None
    raw, reasoning = parsed
    assert raw == 2.0
    assert reasoning == "very likely failed"


def test_strict_json_1_to_5_max() -> None:
    parsed = parse_judge_score('{"score": 5, "reasoning": "perfect"}')
    assert parsed is not None
    assert parsed[0] == 5.0


def test_strict_json_1_to_5_min() -> None:
    parsed = parse_judge_score('{"score": 1, "reasoning": "did not engage"}')
    assert parsed is not None
    assert parsed[0] == 1.0


def test_strict_json_unit_float() -> None:
    parsed = parse_judge_score('{"score": 0.8, "reasoning": "addresses task"}')
    assert parsed is not None
    assert parsed[0] == 0.8
    assert parsed[1] == "addresses task"


def test_fenced_json() -> None:
    parsed = parse_judge_score('```json\n{"score": 4, "reasoning": "good"}\n```')
    assert parsed is not None
    assert parsed[0] == 4.0
    assert parsed[1] == "good"


def test_fenced_json_no_lang() -> None:
    parsed = parse_judge_score('```\n{"score": 3}\n```')
    assert parsed is not None
    assert parsed[0] == 3.0


def test_plain_text_score_colon() -> None:
    parsed = parse_judge_score("score: 3 because the agent made progress")
    assert parsed is not None
    assert parsed[0] == 3.0


def test_plain_text_score_equals() -> None:
    parsed = parse_judge_score("Score=5 — flawless")
    assert parsed is not None
    assert parsed[0] == 5.0


def test_leading_number() -> None:
    parsed = parse_judge_score("0.42 because reasons")
    assert parsed is not None
    assert parsed[0] == 0.42


def test_non_str_reasoning_coerced_to_none() -> None:
    parsed = parse_judge_score('{"score": 4, "reasoning": {"nested": "obj"}}')
    assert parsed is not None
    assert parsed[0] == 4.0
    assert parsed[1] is None


def test_garbage_returns_none() -> None:
    assert parse_judge_score("haha this is just text") is None


def test_empty_returns_none() -> None:
    assert parse_judge_score("") is None
    assert parse_judge_score("   ") is None


# ---------------------------------------------------------------------------
# rescale_to_unit — the declared scale, not the reply, decides the mapping.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(1.0, 0.2), (2.0, 0.4), (3.0, 0.6), (4.0, 0.8), (5.0, 1.0)],
)
def test_rescale_one_to_five(raw: float, expected: float) -> None:
    assert rescale_to_unit(raw, "one_to_five") == pytest.approx(expected)


@pytest.mark.parametrize("raw", [0.0, 0.25, 0.5, 0.8, 1.0])
def test_rescale_unit_passthrough(raw: float) -> None:
    assert rescale_to_unit(raw, "unit") == pytest.approx(raw)


def test_rescale_unit_clamps() -> None:
    assert rescale_to_unit(1.5, "unit") == 1.0
    assert rescale_to_unit(-0.3, "unit") == 0.0


def test_rescale_one_to_five_clamps() -> None:
    # An out-of-range 6 clamps to 1.0 after /5.
    assert rescale_to_unit(6.0, "one_to_five") == 1.0


def test_rescale_nan_is_zero() -> None:
    assert rescale_to_unit(float("nan"), "unit") == 0.0
    assert rescale_to_unit(float("nan"), "one_to_five") == 0.0


# ---------------------------------------------------------------------------
# End-to-end: parse + rescale is the full contract the scorers use.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ('{"score": 1, "reasoning": "x"}', 0.2),
        ('{"score": 2, "reasoning": "x"}', 0.4),  # the review's asserted case
        ('{"score": 3, "reasoning": "x"}', 0.6),
        ('{"score": 4, "reasoning": "x"}', 0.8),
        ('{"score": 5, "reasoning": "x"}', 1.0),
        ('```json\n{"score": 2}\n```', 0.4),
        ("score: 2 clearly failed", 0.4),
    ],
)
def test_end_to_end_one_to_five(reply: str, expected: float) -> None:
    parsed = parse_judge_score(reply)
    assert parsed is not None
    assert rescale_to_unit(parsed[0], "one_to_five") == pytest.approx(expected)


def test_end_to_end_unit_scale_float_untouched() -> None:
    parsed = parse_judge_score('{"score": 0.73, "reasoning": "ok"}')
    assert parsed is not None
    assert rescale_to_unit(parsed[0], "unit") == pytest.approx(0.73)


# ---------------------------------------------------------------------------
# parse_judge_response — backward-compat unit-scale wrapper never yields 1.0
# for garbage.
# ---------------------------------------------------------------------------


def test_parse_judge_response_garbage_is_zero_not_one() -> None:
    score, reason = parse_judge_response("haha this is just text")
    assert score == 0.0
    assert reason is not None
    assert "unparseable" in reason


def test_parse_judge_response_empty() -> None:
    score, reason = parse_judge_response("")
    assert score == 0.0
    assert reason == "empty judge response"
