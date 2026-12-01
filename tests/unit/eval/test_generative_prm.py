"""Unit tests for the generative_prm evaluator.

Covers:
  * trace parsing (turn records → step records)
  * aggregation arithmetic (mean over step scores)
  * empty-trace skip
  * one-bad-step → fails the threshold
  * judge prompt shape matches the runbook (task, step index, tool call
    block, score-only-JSON reply requirement)
"""

from __future__ import annotations

import json
from typing import Any

import lab.eval.builtin.generative_prm  # noqa: F401  -- registers the evaluator
from lab.eval.builtin.generative_prm import (
    _MAX_STEPS_TO_SCORE,
    _PASS_THRESHOLD,
    _build_step_prompt,
    generative_prm,
    parse_steps,
    score_steps,
)
from lab.eval.framework import _REGISTRY, Judge, RunRow, TaskRow, get_registry

# ---------------------------------------------------------------------------
# Helpers — fixtures
# ---------------------------------------------------------------------------


def _make_run(*, trace_path: str | None = "s3://lab/traces/test.jsonl") -> RunRow:
    return RunRow(
        run_id="run-test-1",
        experiment_id=1,
        model_id=1,
        model_litellm_id="qwen3-4b",
        task_id=42,
        seed=0,
        status="done",
        tokens_in=10,
        tokens_out=20,
        latency_ms=300,
        cost_usd=0.001,
        trace_path=trace_path,
        response_text="final answer",
    )


def _make_task(
    *,
    payload: dict[str, Any] | None = None,
) -> TaskRow:
    return TaskRow(
        task_id=42,
        suite="test-suite",
        slug="test-task",
        category="cat",
        difficulty="easy",
        payload=payload or {"input": "What is 2+2?", "gold_answer": "4"},
    )


def _make_trace_blob(turns: list[dict[str, Any]]) -> bytes:
    """Synthesise a trace with header + turns + footer in the expected order."""
    lines = [json.dumps({"type": "header", "run_id": "run-test-1"})]
    for t in turns:
        lines.append(json.dumps({"type": "turn", **t}))
    lines.append(json.dumps({"type": "footer", "actual_turns": len(turns)}))
    return ("\n".join(lines) + "\n").encode("utf-8")


def _scripted_judge(scores: list[float]) -> tuple[Judge, list[str]]:
    """A judge that returns the next scripted score per call.

    Returns (judge, prompts) where ``prompts`` collects every prompt sent
    to the judge, in order. Use ``prompts`` to assert prompt shape.
    """
    pending = list(scores)
    seen_prompts: list[str] = []

    def judge_fn(
        *,
        prompt: str,
        expected_format: str = "score_reasoning",
    ) -> tuple[float, str | None]:
        seen_prompts.append(prompt)
        if not pending:
            return 0.0, "no more scripted scores"
        s = pending.pop(0)
        return s, f"scripted score {s}"

    return judge_fn, seen_prompts


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


def test_evaluator_registered() -> None:
    entry = _REGISTRY["generative_prm"]
    assert entry.version == "1.0"
    assert entry.category == "llm_judge"
    assert entry.judge_model == "qwen2-math-7b"
    assert entry.threshold == _PASS_THRESHOLD


def test_registry_lookup_via_public_api() -> None:
    """EXP-036 dispatch resolves `generative_prm` through the public
    `get_registry()` (mirrors what `lab.eval._resolve_evaluators` does
    when a sweep config names the scorer). Guards against a future
    refactor of the registry surface that would silently drop the
    scorer from the dispatch path.
    """
    # The builtin module is imported at the top of this test file, so
    # the @evaluator decorator has run; force-import register_all to
    # match the production code path callers use (`__main__` + sweep
    # runner both call it).
    from lab.eval.builtin import register_all

    register_all()
    registry = get_registry()
    assert "generative_prm" in registry, (
        f"generative_prm not in public registry; have: {sorted(registry)}"
    )
    entry = registry["generative_prm"]
    # The dispatch path calls entry.fn(run, task, judge=judge) — this
    # asserts that call shape is honoured by the registered callable.
    assert callable(entry.fn)
    # End-to-end registry-driven invocation: skip on no-judge is the
    # cheapest exercise that proves the registered callable is the one
    # this module owns.
    res = entry.fn(_make_run(trace_path=None), _make_task())
    assert res.skipped


# ---------------------------------------------------------------------------
# parse_steps
# ---------------------------------------------------------------------------


def test_parse_steps_extracts_each_turn() -> None:
    blob = _make_trace_blob(
        [
            {
                "turn": 1,
                "content_preview": "I will call the calculator",
                "reasoning_content": "Need 2+2",
                "tool_calls": [
                    {
                        "tool": "calc",
                        "args": {"expr": "2+2"},
                        "result": 4,
                        "latency_ms": 5,
                        "error": None,
                    }
                ],
            },
            {
                "turn": 2,
                "content_preview": "The answer is 4",
                "tool_calls": [],
            },
        ]
    )
    steps = parse_steps(blob)
    assert len(steps) == 2
    assert steps[0]["turn"] == 1
    assert steps[0]["tool_calls"][0]["tool"] == "calc"
    assert steps[0]["terminal"] is False
    # Last turn has no tool calls → terminal.
    assert steps[1]["terminal"] is True


def test_parse_steps_handles_no_trace() -> None:
    assert parse_steps(None) == []
    assert parse_steps(b"") == []


def test_parse_steps_skips_malformed_lines() -> None:
    blob = b'{"type":"header"}\nnot json at all\n{"type":"turn","turn":1}\n'
    steps = parse_steps(blob)
    assert len(steps) == 1
    assert steps[0]["turn"] == 1


# ---------------------------------------------------------------------------
# score_steps + aggregation
# ---------------------------------------------------------------------------


def test_score_steps_mean_aggregation_above_threshold() -> None:
    """Three good steps → mean 1.0, passes threshold."""
    steps = parse_steps(
        _make_trace_blob(
            [
                {"turn": 1, "content_preview": "s1", "tool_calls": []},
                {"turn": 2, "content_preview": "s2", "tool_calls": []},
                {"turn": 3, "content_preview": "s3", "tool_calls": []},
            ]
        )
    )
    judge, _ = _scripted_judge([1.0, 1.0, 1.0])
    scores, reasons = score_steps(steps, task_input="x", gold_answer=None, judge=judge)
    assert scores == [1.0, 1.0, 1.0]
    assert all(r is not None for r in reasons)


def test_score_steps_one_bad_step_drops_below_threshold() -> None:
    """Three steps, one at 0.0 → mean 0.66... → below 0.7 → fails."""
    steps = parse_steps(
        _make_trace_blob(
            [
                {"turn": 1, "content_preview": "good", "tool_calls": []},
                {"turn": 2, "content_preview": "bad", "tool_calls": []},
                {"turn": 3, "content_preview": "good", "tool_calls": []},
            ]
        )
    )
    judge, _ = _scripted_judge([1.0, 0.0, 1.0])
    scores, _reasons = score_steps(steps, task_input="x", gold_answer=None, judge=judge)
    mean = sum(scores) / len(scores)
    assert mean < _PASS_THRESHOLD
    assert any(s < 0.5 for s in scores)


def test_score_steps_caps_at_max_steps() -> None:
    """Long trajectory is tail-truncated to _MAX_STEPS_TO_SCORE."""
    n_synth = _MAX_STEPS_TO_SCORE + 5
    steps = parse_steps(
        _make_trace_blob(
            [{"turn": i, "content_preview": f"s{i}", "tool_calls": []} for i in range(n_synth)]
        )
    )
    assert len(steps) == n_synth
    judge, prompts = _scripted_judge([1.0] * n_synth)
    scores, _ = score_steps(steps, task_input="x", gold_answer=None, judge=judge)
    assert len(scores) == _MAX_STEPS_TO_SCORE
    assert len(prompts) == _MAX_STEPS_TO_SCORE


# ---------------------------------------------------------------------------
# Prompt shape — the runbook contract
# ---------------------------------------------------------------------------


def test_step_prompt_has_required_fields() -> None:
    step = {
        "turn": 1,
        "content": "Calling calc",
        "reasoning": "I need a calculator",
        "tool_calls": [{"tool": "calc", "args": {"expr": "2+2"}, "result": 4, "error": None}],
        "planner": False,
        "terminal": False,
    }
    prompt = _build_step_prompt(
        task_input="What is 2+2?",
        gold_answer="4",
        step_index=0,
        n_steps=2,
        step=step,
        prior_summary="",
    )
    # Task is shown
    assert "What is 2+2?" in prompt
    # Step index is shown (1 of 2)
    assert "Step 1 of 2" in prompt
    # Tool call block is rendered
    assert "tool=calc" in prompt
    assert "2+2" in prompt
    # JSON reply contract — load-bearing for the judge parser
    assert '"score"' in prompt
    assert '"reasoning"' in prompt


def test_step_prompt_emits_call_shape_runbook_expects() -> None:
    """Per runbook §Aggregation: every step prompt MUST carry
    task, step index, tools-with-results, and JSON-only reply contract.
    This is the regression guard for prompt drift.
    """
    blob = _make_trace_blob(
        [
            {
                "turn": 1,
                "content_preview": "x",
                "tool_calls": [{"tool": "web_search", "args": {"q": "foo"}, "result": "bar"}],
            },
        ]
    )
    steps = parse_steps(blob)
    judge, prompts = _scripted_judge([1.0])
    score_steps(steps, task_input="task!", gold_answer="ans!", judge=judge)
    assert len(prompts) == 1
    p = prompts[0]
    for required in [
        "Task the agent is solving:",
        "task!",
        "Reference answer",
        "ans!",
        "Step 1 of 1",
        "tool=web_search",
        "Reply with JSON only",
    ]:
        assert required in p, f"missing '{required}' in step prompt"


# ---------------------------------------------------------------------------
# End-to-end: generative_prm decision behaviour
# ---------------------------------------------------------------------------


def test_generative_prm_skips_when_no_judge(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    res = generative_prm(_make_run(), _make_task())
    assert res.skipped
    assert "no judge" in (res.skip_reason or "").lower()


def test_generative_prm_skips_when_no_trace() -> None:
    judge, _ = _scripted_judge([1.0])
    res = generative_prm(_make_run(trace_path=None), _make_task(), judge=judge)
    assert res.skipped


def test_generative_prm_skips_when_trace_has_no_turns(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """No type=turn records in trace → skip (single-turn shape)."""
    blob = b'{"type":"header"}\n{"type":"messages","messages":[]}\n{"type":"footer"}\n'
    monkeypatch.setattr(
        "lab.eval.builtin.generative_prm._trace_blob",
        lambda _path: blob,
    )
    judge, _ = _scripted_judge([1.0])
    res = generative_prm(_make_run(), _make_task(), judge=judge)
    assert res.skipped


def test_generative_prm_aggregates_and_passes(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """All-good trajectory passes; metadata shape is what the runbook promises."""
    blob = _make_trace_blob(
        [
            {"turn": 1, "content_preview": "s1", "tool_calls": []},
            {"turn": 2, "content_preview": "s2", "tool_calls": []},
        ]
    )
    monkeypatch.setattr(
        "lab.eval.builtin.generative_prm._trace_blob",
        lambda _path: blob,
    )
    judge, _ = _scripted_judge([1.0, 0.8])
    res = generative_prm(_make_run(), _make_task(), judge=judge)
    assert not res.skipped
    assert res.score is not None
    assert abs(res.score - 0.9) < 1e-9
    assert res.passed is True
    md = res.metadata
    assert md["n_steps"] == 2
    assert md["n_failed_steps"] == 0
    assert md["per_step_scores"] == [1.0, 0.8]
    assert md["aggregation"] == "mean"
    assert md["judge_model"] == "qwen2-math-7b"


def test_generative_prm_one_bad_step_fails_threshold(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Three-step trajectory with one bad step → mean below 0.7 → fails."""
    blob = _make_trace_blob(
        [
            {"turn": 1, "content_preview": "s1", "tool_calls": []},
            {"turn": 2, "content_preview": "s2", "tool_calls": []},
            {"turn": 3, "content_preview": "s3", "tool_calls": []},
        ]
    )
    monkeypatch.setattr(
        "lab.eval.builtin.generative_prm._trace_blob",
        lambda _path: blob,
    )
    judge, _ = _scripted_judge([1.0, 0.0, 1.0])
    res = generative_prm(_make_run(), _make_task(), judge=judge)
    assert res.score is not None
    assert res.score < _PASS_THRESHOLD
    assert res.passed is False
    assert res.metadata["n_failed_steps"] == 1
    assert res.metadata["min_step_score"] == 0.0
