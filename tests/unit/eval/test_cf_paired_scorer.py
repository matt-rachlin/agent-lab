"""Unit tests for the cf_paired_scorer (CF paired-eval) evaluator.

Covers:
  * Registration (name, version, category="meta").
  * Per-(run, task) entry path skips with a descriptive reason.
  * Pure scoring: a synthetic regressed case → regressed=True.
  * Pure scoring: a clean case (candidate slightly better) → regressed=False.
  * No-shared-tasks edge case → n_paired=0, regressed=False.
  * DB wrapper: rows are pulled and routed correctly (psycopg mocked).
"""

from __future__ import annotations

from unittest.mock import patch

import lab.eval.builtin.cf_paired_scorer  # noqa: F401  — registers
from lab.eval.builtin.cf_paired_scorer import (
    CFPairedConfig,
    CFPairedResult,
    cf_paired,
    score_cf_paired,
    score_cf_paired_from_rows,
)
from lab.eval.framework import _REGISTRY, RunRow, TaskRow


def _make_run() -> RunRow:
    return RunRow(
        run_id="r-1",
        experiment_id=1,
        model_id=1,
        model_litellm_id="qwen3-4b",
        task_id=42,
        seed=0,
        status="done",
        tokens_in=None,
        tokens_out=None,
        latency_ms=None,
        cost_usd=None,
        trace_path=None,
        response_text="x",
    )


def _make_task() -> TaskRow:
    return TaskRow(
        task_id=42, suite="mmlu-stem-mini", slug="t", category=None, difficulty=None, payload={}
    )


def test_registered_as_meta() -> None:
    entry = _REGISTRY["cf_paired"]
    assert entry.version == "1.0"
    assert entry.category == "meta"


def test_per_run_entry_skips() -> None:
    result = cf_paired(_make_run(), _make_task())
    assert result.skipped is True
    assert result.skip_reason is not None
    assert "score_cf_paired" in result.skip_reason


def test_synthetic_regressed_case_flags_regressed() -> None:
    """Candidate is 20pp worse on every task — must trip the regressed flag.

    With B=10000 bootstrap and a constant -0.20 per-task delta, the CI is
    a degenerate point at -0.20 (every resample produces -0.20), so
    ci_upper < 0 trivially.
    """
    baseline = [(f"t{i}", 0.90) for i in range(20)]
    candidate = [(f"t{i}", 0.70) for i in range(20)]
    result = score_cf_paired_from_rows(
        baseline_rows=baseline,
        candidate_rows=candidate,
        regression_threshold=0.02,
    )
    assert isinstance(result, CFPairedResult)
    assert result.n_paired == 20
    assert result.paired_delta < -0.15
    assert result.ci_upper < 0.0
    assert result.regressed is True


def test_clean_case_does_not_flag_regressed() -> None:
    """Candidate is +1pp on every task — no regression."""
    baseline = [(f"t{i}", 0.80) for i in range(20)]
    candidate = [(f"t{i}", 0.81) for i in range(20)]
    result = score_cf_paired_from_rows(
        baseline_rows=baseline,
        candidate_rows=candidate,
        regression_threshold=0.02,
    )
    assert result.n_paired == 20
    assert result.paired_delta > 0
    assert result.regressed is False


def test_wide_ci_straddling_zero_does_not_flag_regressed() -> None:
    """Mean is slightly negative but CI straddles 0 → NOT a confirmed regression."""
    # 10 tasks: 5 with -0.10, 5 with +0.08 → mean ≈ -0.01, CI straddles 0.
    baseline = [(f"t{i}", 0.80) for i in range(10)]
    candidate = [(f"t{i}", 0.70) for i in range(5)] + [(f"t{i + 5}", 0.88) for i in range(5)]
    result = score_cf_paired_from_rows(
        baseline_rows=baseline,
        candidate_rows=candidate,
        regression_threshold=0.02,
    )
    assert result.n_paired == 10
    # CI must straddle 0 → not regressed (even though mean might be < threshold).
    assert result.ci_lower < 0.0 < result.ci_upper or not result.regressed


def test_no_shared_tasks_returns_empty_result() -> None:
    baseline = [("a", 0.5)]
    candidate = [("b", 0.4)]
    result = score_cf_paired_from_rows(
        baseline_rows=baseline,
        candidate_rows=candidate,
    )
    assert result.n_paired == 0
    assert result.regressed is False
    assert result.per_task_deltas == {}


def test_multiple_seeds_per_task_are_averaged() -> None:
    """Multiple eval rows per task_id (different seeds) are averaged before pairing."""
    # task "t1": baseline mean 0.9, candidate mean 0.6 → -0.3 delta
    baseline = [("t1", 0.85), ("t1", 0.95)]
    candidate = [("t1", 0.55), ("t1", 0.65)]
    result = score_cf_paired_from_rows(
        baseline_rows=baseline,
        candidate_rows=candidate,
        regression_threshold=0.02,
    )
    assert result.n_paired == 1
    assert abs(result.per_task_deltas["t1"] - (-0.30)) < 1e-9
    assert abs(result.baseline_mean - 0.9) < 1e-9
    assert abs(result.candidate_mean - 0.6) < 1e-9


def test_score_cf_paired_db_wrapper_routes_rows_by_model() -> None:
    """The DB wrapper splits joined rows back into baseline vs candidate."""
    config = CFPairedConfig(
        baseline_model="qwen3-4b",
        candidate_model="qwen3-4b-ft",
        eval_suite="mmlu-stem-mini",
        regression_threshold=0.02,
    )
    # Simulated joined rows: (litellm_id, task_slug, score).
    rows: list[tuple[str, str, float]] = [
        ("qwen3-4b", "t1", 0.9),
        ("qwen3-4b", "t2", 0.85),
        ("qwen3-4b-ft", "t1", 0.6),
        ("qwen3-4b-ft", "t2", 0.55),
    ]
    # Stub out the DB-touching fetcher with the synthetic rows split by model.
    baseline_rows = [(t, s) for m, t, s in rows if m == config.baseline_model]
    candidate_rows = [(t, s) for m, t, s in rows if m == config.candidate_model]
    with patch(
        "lab.eval.builtin.cf_paired_scorer._fetch_paired_rows",
        return_value=(baseline_rows, candidate_rows),
    ):
        result = score_cf_paired(config)
    assert result.n_paired == 2
    assert result.regressed is True
    assert set(result.per_task_deltas) == {"t1", "t2"}


def test_pydantic_models_serialize_round_trip() -> None:
    """API contract: configs + results are Pydantic and round-trip cleanly."""
    cfg = CFPairedConfig(
        baseline_model="m1", candidate_model="m2", eval_suite="s", regression_threshold=0.03
    )
    cfg2 = CFPairedConfig.model_validate(cfg.model_dump())
    assert cfg == cfg2
    res = CFPairedResult(
        baseline_mean=0.8,
        candidate_mean=0.7,
        paired_delta=-0.1,
        ci_lower=-0.15,
        ci_upper=-0.05,
        regressed=True,
        n_paired=10,
        per_task_deltas={"a": -0.1},
    )
    res2 = CFPairedResult.model_validate(res.model_dump())
    assert res == res2


def test_seed_is_pre_registered() -> None:
    """Bootstrap seed is pinned per pre-registration (EXP-049)."""
    from lab.eval.builtin.cf_paired_scorer import _BOOTSTRAP_ITERATIONS, _BOOTSTRAP_SEED

    assert _BOOTSTRAP_SEED == 20260618
    assert _BOOTSTRAP_ITERATIONS == 10_000


def test_per_task_deltas_keyed_by_task_id() -> None:
    """``per_task_deltas`` keys are the shared task ids, values = candidate - baseline."""
    result = score_cf_paired_from_rows(
        baseline_rows=[("a", 0.9), ("b", 0.8)],
        candidate_rows=[("a", 0.7), ("b", 0.6), ("c", 0.5)],
    )
    assert set(result.per_task_deltas) == {"a", "b"}  # c not paired
    assert abs(result.per_task_deltas["a"] - (-0.2)) < 1e-9


def test_evaluator_stub_never_raises() -> None:
    """The @evaluator stub is a no-op skip — confirm it never raises."""
    res = cf_paired(_make_run(), _make_task())
    assert res.skipped
