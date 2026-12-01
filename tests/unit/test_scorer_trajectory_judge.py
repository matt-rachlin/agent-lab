"""Unit tests for `lab.inspect_bridge.scorer.trajectory_judge`.

We don't hit a real LiteLLM here — `run_judge` is monkeypatched. The
test surface is (a) the prompt the judge receives includes the
trajectory bits and (b) the 1-5 rubric score is rescaled to [0,1] via the
declared ``one_to_five`` scale (score/5), flowing through structurally
rather than being sniffed out of the reasoning text.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from inspect_ai.model import ChatMessageAssistant, ChatMessageUser
from inspect_ai.scorer import NOANSWER, Target
from inspect_ai.solver import TaskState

from lab.eval.judge import JudgeOutcome
from lab.inspect_bridge import scorer as scorer_mod
from lab.inspect_bridge.scorer import trajectory_judge
from lab.tasks.registry import Task


def _state() -> TaskState:
    task = Task.model_validate(
        {
            "suite": "test",
            "slug": "tj",
            "input": "Read 'x.txt' and tell me what it says.",
            "max_turns": 3,
            "tool_budget": 2,
        }
    )
    lab_agent = {
        "actual_turns": 2,
        "tool_call_count": 1,
        "terminated_reason": "model_finished",
        "turns": [
            {
                "turn": 0,
                "content_preview": "I'll read the file.",
                "tool_calls": [
                    {
                        "tool": "fs_read",
                        "args": {"path": "x.txt"},
                        "result": "hello",
                    }
                ],
            },
            {
                "turn": 1,
                "content_preview": "The file says: hello",
            },
        ],
    }
    return TaskState(
        model="x",
        sample_id="s",
        epoch=0,
        input="Read 'x.txt' and tell me what it says.",
        messages=[
            ChatMessageUser(content="Read 'x.txt' and tell me what it says."),
            ChatMessageAssistant(content="The file says: hello"),
        ],
        metadata={"lab_task": task, "lab_agent": lab_agent},
    )


def _run(s: Any, state: TaskState) -> Any:
    return asyncio.run(s(state, Target("")))


def test_trajectory_judge_calls_judge_with_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    """A rubric-compliant ``{"score": 4}`` reply must score 0.8, not 1.0.

    Regression for the 2026-07-10 review CRITICAL judge bug where every
    1-5 reply collapsed to a perfect 1.0.
    """
    captured: dict[str, Any] = {}

    def fake_run_judge(*, model: str, prompt: str, scale: str, **_: Any) -> JudgeOutcome:
        captured["model"] = model
        captured["prompt"] = prompt
        captured["scale"] = scale
        # run_judge rescales 4 on the one_to_five scale → 0.8.
        return JudgeOutcome(score=4.0 / 5.0, reasoning="looks good", raw_score=4.0)

    monkeypatch.setattr(scorer_mod, "run_judge", fake_run_judge)
    out = _run(trajectory_judge(judge_model="gpt-oss-120b-cloud"), _state())
    assert captured["model"] == "gpt-oss-120b-cloud"
    assert captured["scale"] == "one_to_five"
    assert "Task: Read 'x.txt'" in captured["prompt"]
    assert "fs_read" in captured["prompt"]
    # Score 4 → 0.8
    assert out.value == pytest.approx(0.8)
    assert out.metadata is not None
    assert out.metadata["raw_score"] == 4.0


def test_trajectory_judge_low_score_is_not_perfect(monkeypatch: pytest.MonkeyPatch) -> None:
    """A ``{"score": 1}`` "clearly wrong" reply must score 0.2, not 1.0."""

    def fake_run_judge(*, model: str, prompt: str, scale: str, **_: Any) -> JudgeOutcome:
        return JudgeOutcome(score=1.0 / 5.0, reasoning="did not engage", raw_score=1.0)

    monkeypatch.setattr(scorer_mod, "run_judge", fake_run_judge)
    out = _run(trajectory_judge(), _state())
    assert out.value == pytest.approx(0.2)


def test_trajectory_judge_unparseable_is_noanswer(monkeypatch: pytest.MonkeyPatch) -> None:
    """An unparseable judge reply is flagged NOANSWER, never a default value."""

    def fake_run_judge(*, model: str, prompt: str, scale: str, **_: Any) -> JudgeOutcome:
        return JudgeOutcome(score=None, reasoning="unparseable judge reply: 'blah'", raw_score=None)

    monkeypatch.setattr(scorer_mod, "run_judge", fake_run_judge)
    out = _run(trajectory_judge(), _state())
    assert out.value == NOANSWER


def test_trajectory_judge_handles_transport_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run_judge(*, model: str, prompt: str, scale: str, **_: Any) -> JudgeOutcome:
        raise ConnectionError("litellm down")

    monkeypatch.setattr(scorer_mod, "run_judge", fake_run_judge)
    out = _run(trajectory_judge(), _state())
    assert out.value == NOANSWER
    assert "judge unavailable" in (out.explanation or "")
