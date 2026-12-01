"""Runner-level test for per-stage token telemetry (2b.8, F-030 gate #3).

Two seams:

1. ``_pipeline_result_to_cell_result`` attaches the structured ``stage_tokens``
   list into ``raw_response["pipeline"]["stage_tokens"]`` (additive to the flat
   ``cost`` block) when stage outputs carry the frozen producer keys.
2. ``_emit_stage_metrics_to_mlflow`` emits the frozen ``stage.<name>.<field>``
   metric names via the runner's MlflowMirror handle (mocked here, matching the
   ``compute_cost_usd`` patch pattern used elsewhere in the sweep tests).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

from lab.platform.composition import PipelineResult
from lab.platform.stage_telemetry import aggregate_stage_tokens
from lab.sweep.runner.composition_cell import (
    _augment_producer_keys,
    _emit_stage_metrics_to_mlflow,
    _pipeline_result_to_cell_result,
)


def _measured_pr() -> PipelineResult:
    return PipelineResult(
        stage_outputs=[
            {
                "answer": "x",
                "tokens_in": 5000,
                "tokens_out": 800,
                "model": "gemma4-12b",
                "calls": 3,
            },
            {
                "verified_answer": "x [verified]",
                "tokens_in": 400,
                "tokens_out": 60,
                "model": "gemma4-12b",
                "calls": 1,
            },
        ],
        final_output={
            "verified_answer": "x [verified]",
            "tokens_in": 400,
            "tokens_out": 60,
            "model": "gemma4-12b",
            "calls": 1,
        },
        stage_wall_s=[12.5, 2.0],
    )


def test_augment_producer_keys_stamps_model_and_calls() -> None:
    out = _augment_producer_keys({"tokens_in": 10, "tokens_out": 2}, model="m", calls=4)
    assert out["model"] == "m"
    assert out["calls"] == 4
    # setdefault: an existing key wins.
    out2 = _augment_producer_keys({"model": "already", "calls": 9}, model="m", calls=4)
    assert out2["model"] == "already"
    assert out2["calls"] == 9
    # non-dict passes through untouched.
    assert _augment_producer_keys("str", model="m", calls=1) == "str"


def test_stage_tokens_attached_to_raw_response() -> None:
    cr = _pipeline_result_to_cell_result(
        run_id="run-1",
        pr=_measured_pr(),
        latency_ms=4200,
        stage_names=["researcher", "verifier"],
        model=None,
    )
    assert cr.raw_response is not None
    pipeline_block = cr.raw_response["pipeline"]
    assert "stage_tokens" in pipeline_block
    rows = pipeline_block["stage_tokens"]
    assert [r["stage_name"] for r in rows] == ["researcher", "verifier"]
    assert rows[0]["tokens_out"] == 800
    assert rows[0]["model"] == "gemma4-12b"
    assert rows[0]["calls"] == 3
    assert rows[0]["wall_s"] == 12.5
    # The flat cost block is still there (additive, not replaced).
    assert "cost" in pipeline_block


def test_old_shape_outputs_omit_stage_tokens_but_still_land() -> None:
    """Outputs lacking model/calls (pre-2b.8 shape) -> no stage_tokens, cell OK."""
    pr = PipelineResult(
        stage_outputs=[{"answer": "x", "tokens_in": 100, "tokens_out": 50}],
        final_output={"answer": "x", "tokens_in": 100, "tokens_out": 50},
    )
    cr = _pipeline_result_to_cell_result(
        run_id="r", pr=pr, latency_ms=1, stage_names=["researcher"], model=None
    )
    assert cr.raw_response is not None
    assert "stage_tokens" not in cr.raw_response["pipeline"]
    # legacy token totals still land via _aggregate_stage_tokens
    assert cr.tokens_in == 100


def test_emit_stage_metrics_uses_frozen_metric_names() -> None:
    cell_tok = aggregate_stage_tokens(
        ["researcher", "verifier"],
        _measured_pr().stage_outputs,
        wall_s_by_stage=[12.5, 2.0],
    )
    fake_cell = SimpleNamespace(
        experiment_slug="EXP-018-comp",
        run_id="run-1",
        model_litellm_id="gemma4-12b",
        task_slug="t1",
        seed=0,
        config=SimpleNamespace(model_dump=dict),
    )

    captured: dict[str, Any] = {}

    def _fake_log_run(_slug: str, _run_id: str, **kwargs: Any) -> str:
        captured.update(kwargs)
        return "mlflow-run-uuid"

    mirror_instance = MagicMock()
    mirror_instance.log_run.side_effect = _fake_log_run

    with patch(
        "lab.observability.mlflow_mirror.MlflowMirror",
        return_value=mirror_instance,
    ):
        _emit_stage_metrics_to_mlflow(cell=fake_cell, cell_tok=cell_tok)  # type: ignore[arg-type]

    mirror_instance.log_run.assert_called_once()
    metrics = captured["metrics"]
    assert metrics["stage.researcher.tokens_out"] == 800.0
    assert metrics["stage.verifier.tokens_in"] == 400.0
    assert metrics["stage.researcher.calls"] == 3.0
    assert metrics["stage.total.tokens_in"] == 5400.0
    assert metrics["stage.total.wall_s"] == 14.5


def test_emit_stage_metrics_swallows_mirror_failure() -> None:
    cell_tok = aggregate_stage_tokens(
        ["researcher"],
        [{"tokens_in": 1, "tokens_out": 1, "model": "m", "calls": 1}],
    )
    fake_cell = SimpleNamespace(
        experiment_slug="s",
        run_id="r",
        model_litellm_id="m",
        task_slug="t",
        seed=0,
        config=SimpleNamespace(model_dump=dict),
    )
    with patch(
        "lab.observability.mlflow_mirror.MlflowMirror",
        side_effect=RuntimeError("mlflow import boom"),
    ):
        # must not raise
        _emit_stage_metrics_to_mlflow(cell=fake_cell, cell_tok=cell_tok)  # type: ignore[arg-type]
