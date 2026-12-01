"""Unit tests for `lab.sweep.runner.composition_cell` (EXP-018 wiring).

Covers:
- `_is_composition_cell` flags the scaffold correctly.
- `_build_stages` resolves registry entries and rejects bad config.
- `_pipeline_result_to_cell_result` maps both success and failure paths.
- `execute_cell` dispatches a composition cell through the new branch
  instead of the single-turn / agent / BFCL paths.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from lab.platform.composition import PipelineResult
from lab.sweep.runner import (
    STAGE_REGISTRY,
    UnknownStageError,
    _is_composition_cell,
)
from lab.sweep.runner.composition_cell import (
    _aggregate_stage_tokens,
    _build_stages,
    _execute_composition_cell,
    _pipeline_result_to_cell_result,
)
from lab.sweep.runner.schedule import Cell


@pytest.fixture(autouse=True)
def _mock_persistence(monkeypatch: pytest.MonkeyPatch) -> None:
    """`_execute_composition_cell` writes to Postgres + MinIO after EXP-018's
    persistence gap fix. The dispatch/error tests here don't care about
    persistence — they care about routing — so we mock all three writers.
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


def _cell(*, scaffold: str = "composition_pipeline", extra: dict[str, Any] | None = None) -> Cell:
    return Cell(
        run_id="run-1",
        experiment_id=1,
        experiment_slug="EXP-018",
        model_id=2,
        model_litellm_id="m",
        model_backend="ollama-local",
        task_id=3,
        task_slug="t",
        task_payload={"input": "what is X?"},
        config=SimpleNamespace(  # type: ignore[arg-type]
            name="c", scaffold=scaffold, extra=extra or {}
        ),
        config_hash="h",
        seed=0,
    )


def test_is_composition_cell_true_for_pipeline_scaffold() -> None:
    cfg = SimpleNamespace(scaffold="composition_pipeline")
    assert _is_composition_cell(cfg) is True


def test_is_composition_cell_false_for_other_scaffolds() -> None:
    for s in ("single_turn", "react", "plan_execute", None):
        assert _is_composition_cell(SimpleNamespace(scaffold=s)) is False


def test_registry_has_known_stage_names() -> None:
    # Post EXP-018 2026-06-16 amendment: researcher + verifier are the live
    # stages. Old scout / synthesizer names route to deprecation stubs.
    for name in ("researcher", "verifier"):
        assert name in STAGE_REGISTRY
    for name in ("synthesizer", "scout"):
        assert name in STAGE_REGISTRY  # deprecation stub kept for clear error
    # other stub stages registered so misconfig fails loudly
    for name in ("analyst", "maintainer", "comms", "ops"):
        assert name in STAGE_REGISTRY


def test_deprecated_scout_stage_raises_with_clear_message() -> None:
    cell = _cell(extra={"stages": ["scout"]})
    stages = _build_stages(cell, litellm_key="k")
    with pytest.raises(NotImplementedError, match="renamed to 'researcher'"):
        stages[0][1]("any input")


def test_deprecated_synthesizer_stage_raises_with_clear_message() -> None:
    cell = _cell(extra={"stages": ["synthesizer"]})
    stages = _build_stages(cell, litellm_key="k")
    with pytest.raises(NotImplementedError, match="renamed to 'researcher'"):
        stages[0][1]("any input")


def test_build_stages_resolves_known_names() -> None:
    cell = _cell(extra={"stages": ["synthesizer"]})
    stages = _build_stages(cell, litellm_key="k")
    assert [n for n, _ in stages] == ["synthesizer"]
    assert callable(stages[0][1])


def test_build_stages_rejects_unknown_name() -> None:
    cell = _cell(extra={"stages": ["nonesuch"]})
    with pytest.raises(UnknownStageError, match="unknown stage"):
        _build_stages(cell, litellm_key="k")


def test_build_stages_rejects_non_list() -> None:
    cell = _cell(extra={})
    with pytest.raises(UnknownStageError, match="non-empty"):
        _build_stages(cell, litellm_key="k")


def test_build_stages_rejects_empty_list() -> None:
    cell = _cell(extra={"stages": []})
    with pytest.raises(UnknownStageError, match="non-empty"):
        _build_stages(cell, litellm_key="k")


def test_build_stages_rejects_non_string_entries() -> None:
    cell = _cell(extra={"stages": [42]})
    with pytest.raises(UnknownStageError, match="must be str"):
        _build_stages(cell, litellm_key="k")


def test_stub_stage_raises_not_implemented() -> None:
    cell = _cell(extra={"stages": ["scout"]})
    stages = _build_stages(cell, litellm_key="k")
    _, fn = stages[0]
    with pytest.raises(NotImplementedError, match="scout"):
        fn("any input")


def test_pipeline_result_to_cell_result_success_with_answer_dict() -> None:
    pr = PipelineResult(
        stage_outputs=["intermediate", {"answer": "hello"}],
        final_output={"answer": "hello"},
    )
    cr = _pipeline_result_to_cell_result(run_id="r", pr=pr, latency_ms=12)
    assert cr.status == "done"
    assert cr.response_text == "hello"
    assert cr.error is None
    assert cr.latency_ms == 12
    assert cr.raw_response is not None
    assert cr.raw_response["pipeline"]["final_output"] == {"answer": "hello"}


def test_pipeline_result_to_cell_result_success_with_string_output() -> None:
    pr = PipelineResult(stage_outputs=["x"], final_output="x")
    cr = _pipeline_result_to_cell_result(run_id="r", pr=pr, latency_ms=1)
    assert cr.status == "done"
    assert cr.response_text == "x"


def test_pipeline_result_to_cell_result_success_with_misc_dict_serialized() -> None:
    pr = PipelineResult(stage_outputs=[{"k": 1}], final_output={"k": 1})
    cr = _pipeline_result_to_cell_result(run_id="r", pr=pr, latency_ms=0)
    assert cr.status == "done"
    assert cr.response_text == '{"k": 1}'


def test_pipeline_result_to_cell_result_failure_records_stage() -> None:
    pr = PipelineResult(
        stage_outputs=["s1-out"],
        error_stage=1,
        error_stage_name="synthesizer",
        error="RuntimeError: oops",
    )
    cr = _pipeline_result_to_cell_result(run_id="r", pr=pr, latency_ms=5)
    assert cr.status == "error"
    assert cr.response_text is None
    assert cr.error is not None
    assert "synthesizer" in cr.error
    assert "oops" in cr.error
    assert cr.raw_response is not None
    assert cr.raw_response["pipeline"]["error_stage"] == 1


def test_execute_composition_cell_returns_error_on_unknown_stage() -> None:
    cell = _cell(extra={"stages": ["nonesuch"]})
    cr = _execute_composition_cell(cell=cell, litellm_key="k", timeout=10, manifest_sha="abc")
    assert cr.status == "error"
    assert cr.error is not None
    assert "unknown stage" in cr.error


def test_execute_composition_cell_runs_identity_pipeline(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the registered stage is a pure pass-through, we get a clean done cell."""
    from lab.sweep.runner import composition_cell as comp_mod

    monkeypatch.setitem(
        comp_mod.STAGE_REGISTRY,
        "echo",
        lambda _cell, _key: lambda x: f"echoed: {x}",
    )
    cell = _cell(extra={"stages": ["echo"]})
    cell.task_payload["input"] = "ping"
    cr = _execute_composition_cell(cell=cell, litellm_key="k", timeout=10, manifest_sha="abc")
    assert cr.status == "done"
    assert cr.response_text == "echoed: ping"
    assert cr.error is None


def test_execute_composition_cell_captures_stage_error(monkeypatch: pytest.MonkeyPatch) -> None:
    from lab.sweep.runner import composition_cell as comp_mod

    def _boom_factory(_cell: Any, _key: str) -> Any:
        def stage(_input: Any) -> Any:
            raise ValueError("boom")

        return stage

    monkeypatch.setitem(comp_mod.STAGE_REGISTRY, "boom", _boom_factory)
    cell = _cell(extra={"stages": ["boom"]})
    cr = _execute_composition_cell(cell=cell, litellm_key="k", timeout=10, manifest_sha="abc")
    assert cr.status == "error"
    assert cr.error is not None
    assert "boom" in cr.error
    assert "ValueError" in cr.error


# --- F-032 followup: per-stage token aggregation ---------------------------


def test_aggregate_stage_tokens_sums_across_stages() -> None:
    """The composition cell must roll per-stage usage up into the parent row.

    Without this, EXP-030 v4 wrote NULL tokens_in/tokens_out on every
    pipeline cell and cost_usd was structurally unmeasurable (F-032 H5).
    """
    stage_outputs = [
        {"answer": "x", "tokens_in": 1200, "tokens_out": 300},
        {"verified_answer": "x", "tokens_in": 400, "tokens_out": 150},
    ]
    tin, tout = _aggregate_stage_tokens(stage_outputs)
    assert tin == 1600
    assert tout == 450


def test_aggregate_stage_tokens_returns_none_when_no_usage_present() -> None:
    """No fabricated zero when no stage emitted usage — None means 'unknown'."""
    stage_outputs = [
        {"answer": "no usage here"},
        {"verified_answer": "still none"},
    ]
    tin, tout = _aggregate_stage_tokens(stage_outputs)
    assert tin is None
    assert tout is None


def test_aggregate_stage_tokens_partial_usage_still_aggregates() -> None:
    """A single emitting stage flips the saw_any flag; missing stages count as 0."""
    stage_outputs = [
        {"answer": "no tokens here"},
        {"verified_answer": "x", "tokens_in": 800, "tokens_out": 200},
    ]
    tin, tout = _aggregate_stage_tokens(stage_outputs)
    assert tin == 800
    assert tout == 200


def test_aggregate_stage_tokens_skips_non_dict_outputs() -> None:
    stage_outputs = ["raw-string", None, 42, {"tokens_in": 50, "tokens_out": 10}]
    tin, tout = _aggregate_stage_tokens(stage_outputs)
    assert tin == 50
    assert tout == 10


def test_pipeline_result_to_cell_result_success_aggregates_tokens() -> None:
    """The CellResult that lands in experiment_runs carries summed usage."""
    pr = PipelineResult(
        stage_outputs=[
            {"answer": "hi", "tokens_in": 1000, "tokens_out": 200},
            {"verified_answer": "hi", "tokens_in": 300, "tokens_out": 80},
        ],
        final_output={"verified_answer": "hi", "tokens_in": 300, "tokens_out": 80},
    )
    cr = _pipeline_result_to_cell_result(run_id="r", pr=pr, latency_ms=42)
    assert cr.tokens_in == 1300
    assert cr.tokens_out == 280


def test_pipeline_result_to_cell_result_error_aggregates_partial_tokens() -> None:
    """Stage-error path still rolls up tokens from stages that completed first."""
    pr = PipelineResult(
        stage_outputs=[{"answer": "researcher ran", "tokens_in": 900, "tokens_out": 250}],
        error_stage=1,
        error_stage_name="verifier",
        error="RuntimeError: boom",
    )
    cr = _pipeline_result_to_cell_result(run_id="r", pr=pr, latency_ms=10)
    assert cr.status == "error"
    assert cr.tokens_in == 900
    assert cr.tokens_out == 250


def test_dispatch_routes_composition_cells_through_composition_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`execute_cell` must pick the composition branch over single_turn/agent/bfcl."""
    from lab.sweep import runner as runner_mod

    composition_calls: list[Any] = []
    single_calls: list[Any] = []
    agent_calls: list[Any] = []
    bfcl_calls: list[Any] = []

    def fake_composition(**kwargs: Any) -> Any:
        composition_calls.append(kwargs)
        return runner_mod.CellResult(
            run_id=kwargs["cell"].run_id,
            status="done",
            tokens_in=None,
            tokens_out=None,
            latency_ms=0,
            cost_usd=None,
            error=None,
            response_text="ok",
            raw_response=None,
        )

    monkeypatch.setattr(runner_mod, "_execute_composition_cell", fake_composition)
    monkeypatch.setattr(
        runner_mod, "_execute_single_turn", lambda **kw: single_calls.append(kw) or None
    )
    monkeypatch.setattr(
        runner_mod, "_execute_agent_cell", lambda **kw: agent_calls.append(kw) or None
    )
    monkeypatch.setattr(
        runner_mod, "_execute_bfcl_cell", lambda **kw: bfcl_calls.append(kw) or None
    )
    monkeypatch.setattr(
        runner_mod,
        "capture_manifest",
        lambda extra: type("M", (), {"sha": "deadbeef"})(),
    )

    cell = runner_mod.Cell(
        run_id="run-comp",
        experiment_id=1,
        experiment_slug="EXP-018",
        model_id=2,
        model_litellm_id="m",
        model_backend="ollama-local",
        task_id=3,
        task_slug="t",
        task_payload={"input": "q"},
        config=runner_mod.RunConfig(
            name="comp", scaffold="composition_pipeline", extra={"stages": ["synthesizer"]}
        ),
        config_hash="h",
        seed=0,
    )
    runner_mod.execute_cell(cell, litellm_key="k", timeout=10)

    assert len(composition_calls) == 1
    assert len(single_calls) == 0
    assert len(agent_calls) == 0
    assert len(bfcl_calls) == 0
