"""Unit tests for `lab.bodies.judge_ensemble`."""

from __future__ import annotations

from collections.abc import Callable

from lab.bodies.judge_ensemble.ensemble_body import (
    EnsembleVerdict,
    JudgeOutcome,
    _aggregate,
    judge_with_ensemble,
)


def _judge(score: float, reasoning: str = "") -> Callable[[str], tuple[float, str]]:
    def _fn(_prompt: str) -> tuple[float, str]:
        return score, reasoning

    return _fn


def _raising_judge(message: str) -> Callable[[str], tuple[float, str]]:
    def _fn(_prompt: str) -> tuple[float, str]:
        raise RuntimeError(message)

    return _fn


# ---------------------------------------------------------------------------
# _aggregate — happy paths
# ---------------------------------------------------------------------------


def test_aggregate_unanimous_pass() -> None:
    outcomes = [
        JudgeOutcome(judge_id="glm-5.1-cloud", score=0.9, reasoning="ok", passed=True),
        JudgeOutcome(judge_id="kimi-k2.6-cloud", score=0.8, reasoning="ok", passed=True),
        JudgeOutcome(judge_id="deepseek-v4-pro-cloud", score=0.85, reasoning="ok", passed=True),
    ]
    v = _aggregate(outcomes, threshold=0.7, subject_model=None)
    assert v.passed is True
    assert v.unanimous is True
    assert v.n_pass == 3
    assert v.n_fail == 0
    assert v.n_errored == 0
    assert round(v.score, 2) == 0.85


def test_aggregate_majority_pass_not_unanimous() -> None:
    outcomes = [
        JudgeOutcome(judge_id="a", score=0.9, reasoning="", passed=True),
        JudgeOutcome(judge_id="b", score=0.8, reasoning="", passed=True),
        JudgeOutcome(judge_id="c", score=0.4, reasoning="", passed=False),
    ]
    v = _aggregate(outcomes, threshold=0.7, subject_model=None)
    assert v.passed is True
    assert v.unanimous is False
    assert v.n_pass == 2
    assert v.n_fail == 1


def test_aggregate_majority_fail() -> None:
    outcomes = [
        JudgeOutcome(judge_id="a", score=0.9, reasoning="", passed=True),
        JudgeOutcome(judge_id="b", score=0.3, reasoning="", passed=False),
        JudgeOutcome(judge_id="c", score=0.4, reasoning="", passed=False),
    ]
    v = _aggregate(outcomes, threshold=0.7, subject_model=None)
    assert v.passed is False
    assert v.n_pass == 1
    assert v.n_fail == 2


def test_aggregate_handles_all_errored() -> None:
    outcomes = [
        JudgeOutcome(judge_id="a", score=0.0, reasoning=None, passed=False, error="boom"),
        JudgeOutcome(judge_id="b", score=0.0, reasoning=None, passed=False, error="boom"),
    ]
    v = _aggregate(outcomes, threshold=0.7, subject_model=None)
    assert v.passed is False
    assert v.unanimous is False
    assert v.n_errored == 2
    assert v.score == 0.0


# ---------------------------------------------------------------------------
# Same-family detection
# ---------------------------------------------------------------------------


def test_aggregate_flags_same_family_judge() -> None:
    outcomes = [
        JudgeOutcome(judge_id="qwen3-4b-ft", score=0.8, reasoning="", passed=True),
        JudgeOutcome(judge_id="glm-5.1-cloud", score=0.8, reasoning="", passed=True),
    ]
    v = _aggregate(outcomes, threshold=0.7, subject_model="qwen3-14b-q4")
    assert "qwen3-4b-ft" in v.self_family_warnings
    assert "glm-5.1-cloud" not in v.self_family_warnings
    # The same-family judge gets its outcome flagged too.
    sf = next(o for o in v.judges if o.judge_id == "qwen3-4b-ft")
    assert sf.same_family_warning is True


def test_aggregate_no_family_warning_when_subject_unknown() -> None:
    outcomes = [
        JudgeOutcome(judge_id="qwen3-4b-ft", score=0.8, reasoning="", passed=True),
    ]
    v = _aggregate(outcomes, threshold=0.7, subject_model="unknown-model")
    assert v.self_family_warnings == []


# ---------------------------------------------------------------------------
# judge_with_ensemble — end-to-end (no network)
# ---------------------------------------------------------------------------


def test_ensemble_three_judges_concurrent_unanimous() -> None:
    v: EnsembleVerdict = judge_with_ensemble(
        prompt="Q?",
        judges={
            "glm-5.1-cloud": _judge(0.85),
            "kimi-k2.6-cloud": _judge(0.9),
            "deepseek-v4-pro-cloud": _judge(0.75),
        },
        threshold=0.7,
        subject_model="qwen3-14b-q4",  # cross-family
    )
    assert v.passed is True
    assert v.unanimous is True
    assert v.n_judges == 3
    assert v.self_family_warnings == []


def test_ensemble_tolerates_one_errored_judge() -> None:
    v = judge_with_ensemble(
        prompt="Q?",
        judges={
            "glm-5.1-cloud": _judge(0.85),
            "kimi-k2.6-cloud": _judge(0.9),
            "deepseek-v4-pro-cloud": _raising_judge("rate limit"),
        },
        threshold=0.7,
    )
    assert v.n_errored == 1
    assert v.n_pass == 2
    assert v.passed is True  # 2 pass + 0 fail + 1 err → majority pass


def test_ensemble_emits_self_family_warning_for_same_family_judge() -> None:
    """qwen subject + qwen-family judge in the ensemble triggers the warning."""
    v = judge_with_ensemble(
        prompt="Q?",
        judges={
            "qwen3-4b-ft-toolcall-q4": _judge(0.9),
            "glm-5.1-cloud": _judge(0.5),
        },
        threshold=0.7,
        subject_model="qwen3-14b-q4",
    )
    assert "qwen3-4b-ft-toolcall-q4" in v.self_family_warnings


def test_ensemble_deterministic_judge_order() -> None:
    """Outcomes are sorted by judge_id so callers / tests don't see races."""
    v = judge_with_ensemble(
        prompt="Q?",
        judges={
            "z-judge": _judge(0.9),
            "a-judge": _judge(0.9),
            "m-judge": _judge(0.9),
        },
        threshold=0.7,
    )
    assert [o.judge_id for o in v.judges] == ["a-judge", "m-judge", "z-judge"]
