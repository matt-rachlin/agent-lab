"""F-032 followup #4 — in-step rubric-judge apply on composition cells.

Pre-EXP-030b operational fix. EXP-030 v4 ran judges disjointly from the
sweep (separate ``lab eval apply`` step), which let the scoreboard mirror
fire against an empty ``eval_results`` and emit a spurious
``tier-0-measured: fail``. EXP-030b's weekly frozen-seed arm sets
``config.extra.judge_apply_inline=True`` so the rubric stack
(``not_empty`` + ``citation_url_check`` + ``llm_judge_research_grounded`` +
``llm_judge_quality``) applies in-step and the cell's ``raw_response``
carries a ``rubric_scores`` block with the same keys EXP-030 v4 used.

These tests pin the behavior:

1. **Opt-in**: with ``judge_apply_inline=True`` the cell record contains
   ``rubric_scores`` keyed by the EXP-030 v4 evaluator names.
2. **Legacy compat**: without the flag (or with it falsey), the cell
   record is unchanged — no ``rubric_scores`` block.
3. **Per-judge isolation**: a judge that errors mid-cell does NOT crash
   the cell — its slot in ``rubric_scores`` carries an ``error`` string
   and the cell still records via ``_insert_run``.
4. **Schema parity**: the per-evaluator wire shape matches the columns
   downstream EXP-030 v4 analysis expects (``score``, ``passed``,
   ``skipped``, ``skip_reason``, ``reasoning``, ``error``) so the
   analyse-side tooling does not need a rewrite.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from lab.sweep.runner.composition_cell import (
    _execute_composition_cell,
)
from lab.sweep.runner.judge_apply_inline import (
    DEFAULT_JUDGE_MODEL,
    RUBRIC_EVALUATOR_NAMES,
    apply_rubric_inline,
)
from lab.sweep.runner.schedule import Cell, CellResult

# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _mock_persistence(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mute Postgres + MinIO writers so these tests stay pure.

    Mirrors the pattern in ``tests/unit/test_runner_composition.py``.
    The inline-apply helper also has a DB writer
    (``_persist_rubric_eval_results``); we mute it too so the tests run
    without a live Postgres.
    """
    monkeypatch.setattr(
        "lab.sweep.runner.persistence._insert_run",
        lambda **kw: None,
    )
    monkeypatch.setattr(
        "lab.sweep.runner.persistence._persist_trace",
        lambda **kw: "s3://lab/runs/test/trace.jsonl",
    )
    monkeypatch.setattr(
        "lab.sweep.runner.composition_cell._persist_composition_attribution",
        lambda **kw: None,
    )
    monkeypatch.setattr(
        "lab.sweep.runner.judge_apply_inline._persist_rubric_eval_results",
        lambda **kw: None,
    )


def _cell(*, extra: dict[str, Any]) -> Cell:
    """Build a composition_pipeline Cell pointing at a single 'echo' stage.

    The task payload carries an EXP-030-flavor rubric so the rubric
    evaluators have something to read.
    """
    return Cell(
        run_id="run-1",
        experiment_id=1,
        experiment_slug="EXP-030B",
        model_id=2,
        model_litellm_id="minimax-m3-cloud",
        model_backend="litellm-cloud",
        task_id=3,
        task_slug="research-history-transformer-paper",
        task_payload={
            "input": "When was the Transformer paper published?",
            "rubric": {
                "type": "llm_judge",
                "answer_substrings": ["Attention Is All You Need"],
                "required_citation_domains": ["arxiv.org"],
                "forbidden_inventions": ["Transformer XL-Mega"],
            },
        },
        config=SimpleNamespace(  # type: ignore[arg-type]
            name="arm-pipeline",
            scaffold="composition_pipeline",
            extra=extra,
            model_dump=lambda: {"name": "arm-pipeline", "extra": extra},
        ),
        config_hash="h",
        seed=0,
    )


def _register_echo_stage(monkeypatch: pytest.MonkeyPatch, response: str) -> None:
    """Register a pass-through stage that synthesises a plausible answer dict."""
    from lab.sweep.runner import composition_cell as comp_mod

    def factory(_cell: Any, _key: str) -> Any:
        def stage(_input: Any) -> Any:
            return {
                "answer": response,
                "tokens_in": 100,
                "tokens_out": 50,
            }

        return stage

    monkeypatch.setitem(comp_mod.STAGE_REGISTRY, "echo", factory)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_inline_apply_off_by_default_no_rubric_scores(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Legacy-compat: absent flag → no rubric_scores block, no judge calls."""
    _register_echo_stage(monkeypatch, response="The Transformer paper.")

    calls: list[dict[str, Any]] = []

    def _spy(**kwargs: Any) -> dict[str, dict[str, Any]]:
        calls.append(kwargs)
        return {}

    monkeypatch.setattr("lab.sweep.runner.judge_apply_inline.apply_rubric_inline", _spy)

    cell = _cell(extra={"stages": ["echo"]})
    cr = _execute_composition_cell(cell=cell, litellm_key="k", timeout=10, manifest_sha="abc")
    assert cr.status == "done"
    assert cr.raw_response is not None
    assert "rubric_scores" not in cr.raw_response
    assert calls == []  # judges never fired


def test_inline_apply_false_no_rubric_scores(monkeypatch: pytest.MonkeyPatch) -> None:
    """Explicit False also short-circuits — legacy disjoint flow preserved."""
    _register_echo_stage(monkeypatch, response="The Transformer paper.")
    cell = _cell(extra={"stages": ["echo"], "judge_apply_inline": False})
    cr = _execute_composition_cell(cell=cell, litellm_key="k", timeout=10, manifest_sha="abc")
    assert cr.raw_response is not None
    assert "rubric_scores" not in cr.raw_response


def test_inline_apply_on_attaches_rubric_scores_with_v4_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With ``judge_apply_inline=True`` the cell record carries ``rubric_scores``
    keyed by the four EXP-030 v4 rubric evaluators."""
    _register_echo_stage(
        monkeypatch,
        response=(
            "Attention Is All You Need (Vaswani et al. 2017). See https://arxiv.org/abs/1706.03762."
        ),
    )

    # Stub the inline apply to avoid pulling litellm in CI.
    def _fake_apply(
        *, cell: Cell, cell_result: CellResult, judge_model: str
    ) -> dict[str, dict[str, Any]]:
        assert judge_model == DEFAULT_JUDGE_MODEL
        return {
            "not_empty": {
                "score": 1.0,
                "passed": True,
                "skipped": False,
                "skip_reason": None,
                "reasoning": "44 chars",
                "error": None,
            },
            "citation_url_check": {
                "score": 1.0,
                "passed": True,
                "skipped": False,
                "skip_reason": None,
                "reasoning": "matched 1/1 required domains (arxiv.org); 1 URLs in response",
                "error": None,
            },
            "llm_judge_research_grounded": {
                "score": 0.9,
                "passed": True,
                "skipped": False,
                "skip_reason": None,
                "reasoning": "subs=1.00 cite=1.00 inv=1.00 judge=0.90 -> min=0.90",
                "error": None,
            },
            "llm_judge_quality": {
                "score": 0.8,
                "passed": True,
                "skipped": False,
                "skip_reason": None,
                "reasoning": "addresses the task",
                "error": None,
            },
        }

    monkeypatch.setattr("lab.sweep.runner.judge_apply_inline.apply_rubric_inline", _fake_apply)

    cell = _cell(extra={"stages": ["echo"], "judge_apply_inline": True})
    cr = _execute_composition_cell(cell=cell, litellm_key="k", timeout=10, manifest_sha="abc")
    assert cr.status == "done"
    assert cr.raw_response is not None
    assert "rubric_scores" in cr.raw_response
    scores = cr.raw_response["rubric_scores"]
    # Exact key parity with EXP-030 v4.
    assert set(scores) == set(RUBRIC_EVALUATOR_NAMES)
    # Schema parity — each entry has the same per-judge column set.
    expected_keys = {"score", "passed", "skipped", "skip_reason", "reasoning", "error"}
    for name in RUBRIC_EVALUATOR_NAMES:
        assert set(scores[name]) == expected_keys, name


def test_inline_apply_custom_judge_model_threaded_through(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Operator can pin a different judge via ``judge_apply_inline_model``."""
    _register_echo_stage(monkeypatch, response="ok")

    seen_models: list[str] = []

    def _spy(*, cell: Cell, cell_result: CellResult, judge_model: str) -> dict[str, dict[str, Any]]:
        seen_models.append(judge_model)
        return {}

    monkeypatch.setattr("lab.sweep.runner.judge_apply_inline.apply_rubric_inline", _spy)

    cell = _cell(
        extra={
            "stages": ["echo"],
            "judge_apply_inline": True,
            "judge_apply_inline_model": "deepseek-v4-cloud",
        }
    )
    _execute_composition_cell(cell=cell, litellm_key="k", timeout=10, manifest_sha="abc")
    assert seen_models == ["deepseek-v4-cloud"]


def test_inline_apply_one_judge_error_does_not_crash_cell(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A judge that errors mid-cell records an ``error`` field; cell still records.

    This is the F-032 §"What this means" property: judge failures must
    not lose the cell. The cell continues through ``_insert_run`` (which
    is what proves "the cell still records") and the other judges still
    score normally.
    """
    _register_echo_stage(monkeypatch, response="Attention Is All You Need")

    insert_calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        "lab.sweep.runner.persistence._insert_run",
        lambda **kw: insert_calls.append(kw) or None,
    )

    # Make the llm_judge_research_grounded evaluator raise; the framework's
    # apply_rubric_inline already catches per-evaluator errors and records
    # them as ``error`` fields. We exercise the real loop here, but stub
    # the registry lookup so only the targeted judge raises.
    from lab.eval.framework import RegisteredEvaluator

    def _boom_fn(*_a: Any, **_kw: Any) -> Any:
        raise RuntimeError("judge timed out")

    def _ok_not_empty(run: Any, _task: Any) -> Any:
        from lab.eval.framework import EvalResult

        if run.response_text and run.response_text.strip():
            return EvalResult.passed_(reasoning=f"{len(run.response_text)} chars")
        return EvalResult.failed(reasoning="empty")

    def _ok_citation(run: Any, _task: Any) -> Any:
        from lab.eval.framework import EvalResult

        return EvalResult.scored(0.5, passed=False, reasoning="stub")

    def _ok_quality(run: Any, _task: Any, *, judge: Any = None) -> Any:
        from lab.eval.framework import EvalResult

        return EvalResult.scored(0.8, reasoning="stub")

    fake_registry = {
        "not_empty": RegisteredEvaluator(
            name="not_empty",
            version="1.0",
            fn=_ok_not_empty,
            description="",
            threshold=1.0,
            category="deterministic",
            judge_model=None,
            module_path="x",
        ),
        "citation_url_check": RegisteredEvaluator(
            name="citation_url_check",
            version="1.0",
            fn=_ok_citation,
            description="",
            threshold=1.0,
            category="deterministic",
            judge_model=None,
            module_path="x",
        ),
        "llm_judge_research_grounded": RegisteredEvaluator(
            name="llm_judge_research_grounded",
            version="1.0",
            fn=_boom_fn,
            description="",
            threshold=0.7,
            category="llm_judge",
            judge_model="glm-5.1-cloud",
            module_path="x",
        ),
        "llm_judge_quality": RegisteredEvaluator(
            name="llm_judge_quality",
            version="1.0",
            fn=_ok_quality,
            description="",
            threshold=0.7,
            category="llm_judge",
            judge_model="glm-5.1-cloud",
            module_path="x",
        ),
    }
    monkeypatch.setattr("lab.eval.framework.get_registry", lambda: fake_registry)
    monkeypatch.setattr("lab.eval.builtin.register_all", lambda: None)
    # The inline judge constructor would call litellm; stub it.
    monkeypatch.setattr(
        "lab.sweep.runner.judge_apply_inline._make_inline_judge",
        lambda *, model: lambda *, prompt, expected_format="score_reasoning": (0.5, "stub"),
    )

    cell = _cell(extra={"stages": ["echo"], "judge_apply_inline": True})
    cr = _execute_composition_cell(cell=cell, litellm_key="k", timeout=10, manifest_sha="abc")
    # The cell itself still landed in the runs table (best-effort persist).
    assert cr.status == "done"
    assert len(insert_calls) == 1
    # The rubric_scores block carries the error for the boom judge AND clean
    # scores for the other three.
    assert cr.raw_response is not None
    scores = cr.raw_response["rubric_scores"]
    assert scores["llm_judge_research_grounded"]["error"] is not None
    assert "judge timed out" in scores["llm_judge_research_grounded"]["error"]
    assert scores["llm_judge_research_grounded"]["score"] is None
    # Other three still scored.
    assert scores["not_empty"]["passed"] is True
    assert scores["not_empty"]["error"] is None
    assert scores["citation_url_check"]["score"] == 0.5
    assert scores["citation_url_check"]["error"] is None
    assert scores["llm_judge_quality"]["score"] == 0.8
    assert scores["llm_judge_quality"]["error"] is None


# ---------------------------------------------------------------------------
# Direct tests of apply_rubric_inline — schema parity
# ---------------------------------------------------------------------------


def test_apply_rubric_inline_empty_response_skips_all_with_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No response_text → every key present, all marked skipped — the
    downstream analyser still sees the same column set."""
    cell = _cell(extra={"stages": ["echo"], "judge_apply_inline": True})
    cell_result = CellResult(
        run_id=cell.run_id,
        status="done",
        tokens_in=0,
        tokens_out=0,
        latency_ms=1,
        cost_usd=None,
        error=None,
        response_text="",
        raw_response={},
    )
    out = apply_rubric_inline(cell=cell, cell_result=cell_result)
    assert set(out) == set(RUBRIC_EVALUATOR_NAMES)
    expected_keys = {"score", "passed", "skipped", "skip_reason", "reasoning", "error"}
    for name in RUBRIC_EVALUATOR_NAMES:
        assert set(out[name]) == expected_keys
        assert out[name]["skipped"] is True
        assert out[name]["skip_reason"] == "empty response_text"


def test_apply_rubric_inline_schema_matches_v4_columns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each rubric_scores entry exposes exactly the columns the EXP-030 v4
    analysis expects: ``score``, ``passed``, ``skipped``, ``skip_reason``,
    ``reasoning``, ``error``."""
    from lab.eval.framework import EvalResult, RegisteredEvaluator

    def _stub_det(run: Any, task: Any) -> Any:
        return EvalResult.scored(1.0, passed=True, reasoning="stub")

    def _stub_judge(run: Any, task: Any, *, judge: Any = None) -> Any:
        return EvalResult.scored(0.9, reasoning="stub")

    fake_registry = {
        name: RegisteredEvaluator(
            name=name,
            version="1.0",
            fn=_stub_judge if "judge" in name else _stub_det,
            description="",
            threshold=0.7 if "judge" in name else 1.0,
            category="llm_judge" if "judge" in name else "deterministic",
            judge_model="glm-5.1-cloud" if "judge" in name else None,
            module_path="x",
        )
        for name in RUBRIC_EVALUATOR_NAMES
    }
    monkeypatch.setattr("lab.eval.framework.get_registry", lambda: fake_registry)
    monkeypatch.setattr("lab.eval.builtin.register_all", lambda: None)
    monkeypatch.setattr(
        "lab.sweep.runner.judge_apply_inline._make_inline_judge",
        lambda *, model: lambda *, prompt, expected_format="score_reasoning": (0.9, "stub"),
    )

    cell = _cell(extra={"stages": ["echo"], "judge_apply_inline": True})
    cell_result = CellResult(
        run_id=cell.run_id,
        status="done",
        tokens_in=100,
        tokens_out=50,
        latency_ms=42,
        cost_usd=None,
        error=None,
        response_text="A non-trivial answer.",
        raw_response={},
    )
    out = apply_rubric_inline(cell=cell, cell_result=cell_result)
    expected_keys = {"score", "passed", "skipped", "skip_reason", "reasoning", "error"}
    for name in RUBRIC_EVALUATOR_NAMES:
        assert set(out[name]) == expected_keys, name
        # No errors path — clean scoring populates score + reasoning.
        assert out[name]["error"] is None
        assert out[name]["skipped"] is False
        assert out[name]["score"] is not None
