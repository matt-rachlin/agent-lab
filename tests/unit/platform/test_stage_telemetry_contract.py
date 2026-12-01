"""Contract test — lab.platform.stage_telemetry frozen names (F-030 #3, feeds 2b.8).

Pins the frozen field names, the MLflow metric-name convention, and the
constants. The aggregation logic (``aggregate_stage_tokens``) is a 2b.8 stub —
only its signature is pinned here.
"""

from __future__ import annotations

import inspect
from dataclasses import fields

from lab.platform.stage_telemetry import (
    STAGE_METRIC_FIELDS,
    STAGE_METRIC_PREFIX,
    STAGE_OUTPUT_TOKEN_KEYS,
    STAGE_TOTAL_KEY,
    CellStageTokens,
    StageTokens,
    aggregate_stage_tokens,
    mlflow_stage_metrics,
    stage_metric_name,
)


def test_stage_tokens_field_names_frozen() -> None:
    assert [f.name for f in fields(StageTokens)] == [
        "stage_name",
        "tokens_in",
        "tokens_out",
        "model",
        "calls",
        "wall_s",
    ]


def test_cell_aggregate_field_names_frozen() -> None:
    assert [f.name for f in fields(CellStageTokens)] == [
        "stages",
        "tokens_in_total",
        "tokens_out_total",
        "calls_total",
        "wall_s_total",
        "partial",
    ]


def test_metric_name_convention_frozen() -> None:
    assert STAGE_METRIC_PREFIX == "stage."
    assert STAGE_TOTAL_KEY == "total"
    assert stage_metric_name("researcher", "tokens_out") == "stage.researcher.tokens_out"
    assert stage_metric_name(STAGE_TOTAL_KEY, "tokens_in") == "stage.total.tokens_in"
    assert STAGE_METRIC_FIELDS == ("tokens_in", "tokens_out", "calls", "wall_s")
    assert STAGE_OUTPUT_TOKEN_KEYS == ("tokens_in", "tokens_out", "model", "calls")


def test_mlflow_projection_keys_and_values() -> None:
    cell = CellStageTokens(
        stages=[
            StageTokens("researcher", 5000, 800, "gemma4-12b", 3, 12.5),
            StageTokens("verifier", 400, 60, "gemma4-12b", 1, 2.0),
        ],
        tokens_in_total=5400,
        tokens_out_total=860,
        calls_total=4,
        wall_s_total=14.5,
        partial=False,
    )
    metrics = mlflow_stage_metrics(cell)
    assert metrics["stage.researcher.tokens_out"] == 800.0
    assert metrics["stage.verifier.tokens_in"] == 400.0
    assert metrics["stage.total.tokens_in"] == 5400.0
    assert metrics["stage.total.wall_s"] == 14.5
    # every value is a float (MLflow metric type)
    assert all(isinstance(v, float) for v in metrics.values())
    # one row per (stage, field) + one total row per field
    assert len(metrics) == (len(cell.stages) + 1) * len(STAGE_METRIC_FIELDS)


def test_aggregate_signature_frozen() -> None:
    sig = inspect.signature(aggregate_stage_tokens)
    assert list(sig.parameters) == ["stage_names", "stage_outputs", "wall_s_by_stage"]
