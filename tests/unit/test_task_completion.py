"""task_completion oracle — the ADR-009 nonzero completion floor (TS-03).

Pure mapping + trajectory parser tests: an inert/no-end-state trajectory fails,
a satisfied end state passes, a non-completion-gated task skips.
"""

from __future__ import annotations

import json

from lab.eval.builtin.task_completion import (
    _declares_success_predicate,
    _footer_score,
    result_from_score,
)


def _footer(score: object) -> bytes:
    lines = [
        json.dumps({"type": "turn", "tool_calls": []}),
        json.dumps({"type": "footer", "score": score}),
    ]
    return ("\n".join(lines) + "\n").encode()


# --- success-predicate detection ---
def test_declares_predicate_via_success_key() -> None:
    assert _declares_success_predicate({"success_predicate": "file exists"})


def test_declares_predicate_via_sandbox_end_state() -> None:
    assert _declares_success_predicate({"sandbox": {"end_state": "row inserted"}})


def test_no_predicate_declared() -> None:
    assert not _declares_success_predicate({"input": "hi"})


# --- footer score parsing ---
def test_footer_score_parses() -> None:
    assert _footer_score(_footer(1.0)) == 1.0
    assert _footer_score(_footer(0.0)) == 0.0


def test_footer_score_missing_is_none() -> None:
    assert _footer_score(_footer(None)) is None
    assert _footer_score(b"") is None


# --- pure mapping (the ADR-009 floor semantics) ---
def test_completed_end_state_passes() -> None:
    r = result_from_score(1.0)
    assert r.passed is True
    assert r.score == 1.0


def test_inert_trajectory_fails_not_skips() -> None:
    """The load-bearing case: no end_state score => 0.0 fail, NOT a skip, so an
    inert agent trips the completion floor."""
    r = result_from_score(None)
    assert r.passed is False
    assert r.score == 0.0
    assert r.skipped is False


def test_partial_completion_fails() -> None:
    r = result_from_score(0.5)
    assert r.passed is False
    assert r.score == 0.0


def _run(trace_path: str | None) -> object:
    from lab.eval.framework import RunRow

    return RunRow(
        run_id="r",
        experiment_id=None,
        model_id=1,
        model_litellm_id="m",
        task_id=1,
        seed=0,
        status="done",
        tokens_in=None,
        tokens_out=None,
        latency_ms=None,
        cost_usd=None,
        trace_path=trace_path,
        response_text=None,
    )


def _task(payload: dict[str, object]) -> object:
    from lab.eval.framework import TaskRow

    return TaskRow(task_id=1, suite="s", slug="t", category=None, difficulty=None, payload=payload)


def test_evaluator_skips_non_gated_task() -> None:
    from lab.eval.builtin.task_completion import task_completion

    res = task_completion(_run(None), _task({"input": "x"}))  # type: ignore[arg-type]
    assert res.skipped is True


def test_evaluator_gated_task_no_trace_fails() -> None:
    """A completion-gated task whose trajectory is unreadable (no s3 trace) scores
    0.0 — inaction cannot pass."""
    from lab.eval.builtin.task_completion import task_completion

    res = task_completion(_run(None), _task({"success_predicate": "file exists"}))  # type: ignore[arg-type]
    assert res.skipped is False
    assert res.passed is False
    assert res.score == 0.0
