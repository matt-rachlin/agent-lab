"""Unit tests for `_format_trajectory_for_judge`.

The trajectory_judge scorer's *transport* (calling run_judge, rescaling) is
covered by ``tests/unit/test_scorer_trajectory_judge.py``. This file pins the
untested piece: how the lab trajectory dict is *rendered* into the text block
the judge reads. Rendering bugs (a dropped tool call, an un-truncated 50 KB
result, a missing final answer) silently change what the judge grades, so each
behaviour gets its own assertion.
"""

from __future__ import annotations

from inspect_ai.model import ChatMessageAssistant, ChatMessageUser
from inspect_ai.solver import TaskState

from lab.inspect_bridge.scorer import _format_trajectory_for_judge
from lab.tasks.registry import Task


def _state(lab_agent: dict, *, final: str = "done", user: str = "Read x.txt") -> TaskState:
    task = Task.model_validate(
        {"suite": "t", "slug": "s", "input": user, "max_turns": 3, "tool_budget": 2}
    )
    return TaskState(
        model="x",
        sample_id="s",
        epoch=0,
        input=user,
        messages=[
            ChatMessageUser(content=user),
            ChatMessageAssistant(content=final),
        ],
        metadata={"lab_task": task, "lab_agent": lab_agent},
    )


def test_render_includes_task_and_final_response() -> None:
    """The judge block opens with the task input and closes with the final answer."""
    state = _state({"turns": []}, final="The file says hello", user="Read x.txt")
    out = _format_trajectory_for_judge(state, {"turns": []})
    assert out.startswith("Task: Read x.txt")
    assert "Final response: The file says hello" in out


def test_render_lists_tool_calls_with_name_args_result() -> None:
    """Each tool call is rendered as `tool(args) -> result` so the judge sees it."""
    lab_agent = {
        "turns": [
            {
                "turn": 0,
                "content_preview": "I'll read it.",
                "tool_calls": [
                    {"tool": "fs_read", "args": {"path": "x.txt"}, "result": "hello world"}
                ],
            }
        ]
    }
    out = _format_trajectory_for_judge(state=_state(lab_agent), lab_agent=lab_agent)
    assert "Turn 0:" in out
    assert "assistant: I'll read it." in out
    assert "fs_read(" in out
    assert '"path": "x.txt"' in out
    assert "hello world" in out


def test_render_unwraps_truncated_content_preview_dict() -> None:
    """A `{_truncated, preview}` content marker renders as its preview text.

    The solver stores an over-cap assistant message as a truncation marker
    dict; the judge must see the preview string, not the dict repr.
    """
    lab_agent = {
        "turns": [{"turn": 0, "content_preview": {"_truncated": True, "preview": "PARTIAL_TEXT"}}]
    }
    out = _format_trajectory_for_judge(state=_state(lab_agent), lab_agent=lab_agent)
    assert "assistant: PARTIAL_TEXT" in out
    assert "_truncated" not in out


def test_render_emits_error_line_for_failed_turn() -> None:
    """A turn carrying an error surfaces an `error:` line to the judge."""
    lab_agent = {"turns": [{"turn": 0, "error": "litellm timeout"}]}
    out = _format_trajectory_for_judge(state=_state(lab_agent), lab_agent=lab_agent)
    assert "error: litellm timeout" in out


def test_render_truncates_long_assistant_content() -> None:
    """A giant assistant message is capped with an ellipsis, not dumped whole."""
    big = "A" * 5000
    lab_agent = {"turns": [{"turn": 0, "content_preview": big}]}
    out = _format_trajectory_for_judge(state=_state(lab_agent), lab_agent=lab_agent)
    # per_turn_cap defaults to 2048; the run of A's must be clipped well under 5000.
    assert "A" * 2048 in out
    assert "A" * 2049 not in out
    assert "…" in out
