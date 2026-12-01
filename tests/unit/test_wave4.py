"""Unit tests for wave-4 changes: substring_check + forbidden_inventions_check
deterministic evaluators, agentless_diagnose three-phase wrap on debugger,
cost_per_pass_by_model query."""

from __future__ import annotations

import pytest

from lab.bodies.debugger.debugger_body import (
    AgentlessDiagnosis,
    agentless_diagnose,
)
from lab.eval.builtin.forbidden_inventions_check import forbidden_inventions_check
from lab.eval.builtin.substring_check import substring_check
from lab.eval.framework import RunRow, TaskRow


def _task(rubric: dict[str, object] | None = None) -> TaskRow:
    return TaskRow(
        task_id=1,
        suite="x",
        slug="x",
        category=None,
        difficulty=None,
        payload={"rubric": rubric} if rubric is not None else {},
    )


def _run(text: str) -> RunRow:
    return RunRow(
        run_id="r",
        experiment_id=1,
        model_id=1,
        model_litellm_id="m",
        task_id=1,
        seed=1,
        status="done",
        tokens_in=0,
        tokens_out=0,
        latency_ms=0,
        cost_usd=0.0,
        trace_path="",
        response_text=text,
    )


# ---------------------------------------------------------------------------
# substring_check
# ---------------------------------------------------------------------------


def test_substring_check_full_match() -> None:
    task = _task({"answer_substrings": ["v1", "v2", "v3"]})
    run = _run("BFCL versions: v1, v2, v3 are released.")
    out = substring_check(run, task)
    assert out.passed is True
    assert out.score == 1.0


def test_substring_check_partial() -> None:
    task = _task({"answer_substrings": ["v1", "v2", "v3"]})
    run = _run("Only v1 and v2.")
    out = substring_check(run, task)
    assert out.passed is False
    assert out.score == pytest.approx(2 / 3, rel=0.01)


def test_substring_check_whole_word_only() -> None:
    """'v1' should not match inside 'v100'."""
    task = _task({"answer_substrings": ["v1"]})
    run = _run("we tried v100 but not v1 specifically")
    out = substring_check(run, task)
    # Should match the standalone v1.
    assert out.passed is True


def test_substring_check_no_required_skips() -> None:
    out = substring_check(_run("x"), _task({"answer_substrings": []}))
    assert out.skipped


def test_substring_check_empty_response_fails() -> None:
    task = _task({"answer_substrings": ["v1"]})
    out = substring_check(_run(""), task)
    assert out.passed is False
    assert out.skipped is False


# ---------------------------------------------------------------------------
# forbidden_inventions_check
# ---------------------------------------------------------------------------


def test_forbidden_inventions_check_no_violation() -> None:
    task = _task({"forbidden_inventions": ["v4", "BFCL Pro"]})
    run = _run("clean answer mentioning v1, v2, v3")
    out = forbidden_inventions_check(run, task)
    assert out.passed is True
    assert out.score == 1.0


def test_forbidden_inventions_check_hard_zero_on_violation() -> None:
    """A single forbidden token zeros the axis (hard gate)."""
    task = _task({"forbidden_inventions": ["v4", "BFCL Pro"]})
    run = _run("but v4 also exists according to my training data")
    out = forbidden_inventions_check(run, task)
    assert out.passed is False
    assert out.score == 0.0
    assert "v4" in out.metadata.get("invented_tokens", [])


def test_forbidden_inventions_check_empty_response_skips() -> None:
    task = _task({"forbidden_inventions": ["x"]})
    out = forbidden_inventions_check(_run(""), task)
    assert out.skipped


def test_forbidden_inventions_check_no_forbidden_skips() -> None:
    out = forbidden_inventions_check(_run("anything"), _task({"forbidden_inventions": []}))
    assert out.skipped


# ---------------------------------------------------------------------------
# agentless_diagnose (three-phase wrap)
# ---------------------------------------------------------------------------


def test_agentless_diagnose_classified_error() -> None:
    """A known error class (LiteLLM 400) should localize, repair, AND validate."""
    out = agentless_diagnose(
        error="HTTPStatusError: Client error '400 Bad Request' for url 'http://localhost:4000/v1/chat/completions'"
    )
    assert isinstance(out, AgentlessDiagnosis)
    assert out.localize_class == "litellm_400"
    assert out.proposed_fix  # non-empty
    assert out.validated is True
    assert "litellm_400" in out.validation_reason


def test_agentless_diagnose_unknown_error_fails_validation() -> None:
    """An unrecognized error returns unknown class with validation_reason."""
    out = agentless_diagnose(error="some new error nobody has classified yet")
    assert out.localize_class == "unknown"
    assert out.validated is False
    assert "unknown" in out.validation_reason


def test_agentless_diagnose_no_error_returns_unknown() -> None:
    out = agentless_diagnose()
    assert out.localize_class == "unknown"
    assert out.validated is False


def test_agentless_diagnose_preserves_run_id() -> None:
    out = agentless_diagnose(run_id="abc123", error="HTTPStatusError 400 ... v1/chat/completions")
    assert out.run_id == "abc123"
