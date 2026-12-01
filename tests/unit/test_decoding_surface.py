"""Unit tests for lab.eval.decoding_surface — the reasoning-surface probe.

No live model: the completion function is mocked to emit healthy (think blocks
present, long answers) or collapsed (no think, terse) responses per surface.
"""

from __future__ import annotations

from typing import Any

import pytest

from lab.eval.decoding_surface import (
    DEFAULT_SURFACES,
    ProbeItem,
    Surface,
    SurfaceCollapseError,
    analyze_response,
    assert_surface_retained,
    probe_reasoning_surface,
    summarize,
    think_present,
)

ITEMS = [
    ProbeItem(id="q1", category="math", question="What is 2+2 and why?"),
    ProbeItem(id="q2", category="logic", question="If all A are B, are some B A?"),
]


def _resp(content: str, reasoning: str = "") -> dict[str, Any]:
    msg: dict[str, Any] = {"content": content}
    if reasoning:
        msg["reasoning_content"] = reasoning
    return {"choices": [{"message": msg}]}


def _healthy_fn(**kwargs: Any) -> dict[str, Any]:
    """Permissive surface keeps the CoT surface; collapse surface goes terse."""
    system = kwargs["messages"][0]["content"]
    if "one sentence" in system:  # collapse surface
        return _resp("4.")
    return _resp(
        "<think>Two plus two is four; the sum follows from counting.</think>"
        "The answer is 4, because addition combines the two quantities."
    )


def _collapsed_fn(**kwargs: Any) -> dict[str, Any]:
    """Even the permissive surface collapses — no think, terse answer."""
    return _resp("4.")


def test_think_present_detects_think_block() -> None:
    assert think_present({"content": "<think>x</think>y"})
    assert think_present({"content": "y", "reasoning_content": "some reasoning"})
    assert not think_present({"content": "just an answer"})
    assert not think_present({"content": "y", "reasoning_content": "   "})


def test_analyze_response_strips_think_from_answer() -> None:
    answer = "The answer is 42, precisely, because the arithmetic works out that way."
    cell = analyze_response(
        _resp(f"<think>long private reasoning here</think>{answer}"),
        question_id="q1",
        category="math",
        surface="permissive",
    )
    assert cell.has_think
    assert not cell.degenerate
    assert cell.answer_preview == answer
    assert "<think>" not in cell.answer_preview


def test_analyze_response_flags_degenerate() -> None:
    cell = analyze_response(_resp("4."), question_id="q1", category="math", surface="collapse")
    assert not cell.has_think
    assert cell.degenerate


def test_probe_healthy_surface_retained() -> None:
    result = probe_reasoning_surface("mock-r1", ITEMS, completion_fn=_healthy_fn)
    assert result.surface_retained
    assert result.permissive_think_rate == 1.0
    assert result.permissive_degenerate_rate == 0.0
    assert result.n_cells == len(ITEMS) * len(DEFAULT_SURFACES)
    assert "PASS" in result.verdict


def test_probe_collapsed_surface_fails() -> None:
    result = probe_reasoning_surface("mock-r1", ITEMS, completion_fn=_collapsed_fn)
    assert not result.surface_retained
    assert result.permissive_think_rate == 0.0
    assert result.permissive_degenerate_rate == 1.0
    assert "FAIL" in result.verdict


def test_assert_surface_retained_passes_healthy() -> None:
    result = assert_surface_retained("mock-r1", ITEMS, completion_fn=_healthy_fn)
    assert result.surface_retained


def test_assert_surface_retained_raises_on_collapse() -> None:
    with pytest.raises(SurfaceCollapseError) as exc:
        assert_surface_retained("mock-r1", ITEMS, completion_fn=_collapsed_fn)
    assert not exc.value.result.surface_retained
    assert "FAIL" in str(exc.value)


def test_probe_infra_error_becomes_error_cell() -> None:
    def _boom(**kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("litellm connection refused")

    result = probe_reasoning_surface("mock-r1", ITEMS, completion_fn=_boom)
    # Every cell errored → no scorable permissive cells → not retained, no crash.
    assert not result.surface_retained
    assert result.permissive_think_rate is None
    assert all(c.error is not None for c in result.cells)
    assert result.n_cells == len(ITEMS) * len(DEFAULT_SURFACES)


def test_on_cell_callback_streams_every_cell() -> None:
    seen: list[str] = []
    probe_reasoning_surface(
        "mock-r1", ITEMS, completion_fn=_healthy_fn, on_cell=lambda c: seen.append(c.surface)
    )
    assert len(seen) == len(ITEMS) * len(DEFAULT_SURFACES)


def test_summarize_honors_custom_surface_names() -> None:
    """A wrapper can name surfaces body_shape/brief as long as it passes them."""
    surfaces = (
        Surface("body_shape", "reason step by step", retains_reasoning=True),
        Surface("brief", "one sentence, no reasoning", retains_reasoning=False),
    )

    def _fn(**kwargs: Any) -> dict[str, Any]:
        system = kwargs["messages"][0]["content"]
        if "one sentence" in system:
            return _resp("4.")
        return _resp(
            "<think>reasoning</think>The full careful answer is four, "
            "following from combining the two quantities."
        )

    result = probe_reasoning_surface("mock-r1", ITEMS, surfaces=surfaces, completion_fn=_fn)
    assert result.surface_retained
    assert result.permissive_think_rate == 1.0


def test_summarize_threshold_boundary() -> None:
    """Exactly at the min-think / max-degenerate thresholds counts as retained."""
    from lab.eval.decoding_surface import SurfaceCell

    cells = [
        SurfaceCell("q1", "c", "permissive", has_think=True, answer_chars=200),
        SurfaceCell("q2", "c", "permissive", has_think=False, degenerate=True, answer_chars=2),
    ]
    # 0.5 think-rate, 0.5 degenerate-rate — both exactly at the default bounds.
    result = summarize(cells, "mock-r1")
    assert result.surface_retained
