"""Built-in cost/token/latency gates — cost_under, tokens_under, latency_under.

These are pure grading functions (RunRow -> EvalResult). `cost_under` and
`tokens_under` had no dedicated tests; `latency_under` was tested for the
pass/fail/skip trichotomy but never at the exact threshold boundary, which is
where the `<=` (code) vs `<` (docstring) discrepancy matters. Every threshold
is read from the environment at *import time*, so these tests assert against the
module-level defaults (0.05 USD, 500 tokens, 10000 ms) rather than re-importing.
"""

from __future__ import annotations

from lab.eval.builtin.cost_under import DEFAULT_THRESHOLD_USD, cost_under
from lab.eval.builtin.latency_under import DEFAULT_THRESHOLD_MS, latency_under
from lab.eval.builtin.tokens_under import DEFAULT_THRESHOLD, tokens_under
from lab.eval.framework import RunRow, TaskRow


def _run(
    *,
    cost_usd: float | None = None,
    tokens_out: int | None = None,
    latency_ms: int | None = None,
) -> RunRow:
    return RunRow(
        run_id="r1",
        experiment_id=1,
        model_id=1,
        model_litellm_id="m1",
        task_id=1,
        seed=1,
        status="done",
        tokens_in=10,
        tokens_out=tokens_out,
        latency_ms=latency_ms,
        cost_usd=cost_usd,
        trace_path=None,
        response_text="hi",
    )


def _task() -> TaskRow:
    return TaskRow(task_id=1, suite="t", slug="t1", category="x", difficulty="easy", payload={})


# ---------------------------------------------------------------------------
# cost_under
# ---------------------------------------------------------------------------


def test_cost_under_below_threshold_passes() -> None:
    out = cost_under(_run(cost_usd=DEFAULT_THRESHOLD_USD / 2), _task())
    assert out.passed is True
    assert out.score == 1.0


def test_cost_under_at_threshold_passes() -> None:
    # `run.cost_usd <= DEFAULT_THRESHOLD_USD` — the boundary is inclusive.
    out = cost_under(_run(cost_usd=DEFAULT_THRESHOLD_USD), _task())
    assert out.passed is True


def test_cost_under_above_threshold_fails() -> None:
    out = cost_under(_run(cost_usd=DEFAULT_THRESHOLD_USD + 0.001), _task())
    assert out.passed is False
    assert out.score == 0.0


def test_cost_under_none_skips_not_fails() -> None:
    # No cost recorded yet (Phase 4) must SKIP, not silently fail — otherwise
    # every un-instrumented run would tank the cost gate.
    out = cost_under(_run(cost_usd=None), _task())
    assert out.skipped is True
    assert out.passed is None


def test_cost_under_zero_passes() -> None:
    out = cost_under(_run(cost_usd=0.0), _task())
    assert out.passed is True


# ---------------------------------------------------------------------------
# tokens_under
# ---------------------------------------------------------------------------


def test_tokens_under_below_threshold_passes() -> None:
    out = tokens_under(_run(tokens_out=DEFAULT_THRESHOLD - 1), _task())
    assert out.passed is True


def test_tokens_under_at_threshold_passes() -> None:
    out = tokens_under(_run(tokens_out=DEFAULT_THRESHOLD), _task())
    assert out.passed is True


def test_tokens_under_above_threshold_fails() -> None:
    out = tokens_under(_run(tokens_out=DEFAULT_THRESHOLD + 1), _task())
    assert out.passed is False


def test_tokens_under_none_skips() -> None:
    out = tokens_under(_run(tokens_out=None), _task())
    assert out.skipped is True
    assert out.passed is None


def test_tokens_under_zero_passes() -> None:
    out = tokens_under(_run(tokens_out=0), _task())
    assert out.passed is True


# ---------------------------------------------------------------------------
# latency_under — boundary the existing framework test omits
# ---------------------------------------------------------------------------


def test_latency_under_at_threshold_passes() -> None:
    # Pins the `<=` implementation: exactly at the threshold PASSES, even though
    # the docstring reads "< THRESHOLD". If this ever flips to strict `<`, this
    # test is the regression tripwire.
    out = latency_under(_run(latency_ms=DEFAULT_THRESHOLD_MS), _task())
    assert out.passed is True


def test_latency_under_one_over_threshold_fails() -> None:
    out = latency_under(_run(latency_ms=DEFAULT_THRESHOLD_MS + 1), _task())
    assert out.passed is False


def test_latency_under_reasoning_reports_ms() -> None:
    out = latency_under(_run(latency_ms=42), _task())
    assert out.passed is True
    assert out.reasoning is not None
    assert "42" in out.reasoning
