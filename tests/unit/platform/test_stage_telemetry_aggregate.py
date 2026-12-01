"""Unit tests for ``aggregate_stage_tokens`` (2b.8, F-030 gate #3).

The frozen names + signature are pinned in ``test_stage_telemetry_contract.py``;
this file exercises the aggregation LOGIC landed in 2b.8: per-stage attribution,
the ``partial`` floor semantics, wall-time threading, and the two ``ValueError``
failure modes (all-silent + reserved ``total`` name).
"""

from __future__ import annotations

import pytest

from lab.platform.stage_telemetry import (
    STAGE_TOTAL_KEY,
    aggregate_stage_tokens,
    mlflow_stage_metrics,
)


def _stage_out(tin: int, tout: int, model: str = "gemma4-12b", calls: int = 1) -> dict[str, object]:
    return {"tokens_in": tin, "tokens_out": tout, "model": model, "calls": calls}


def test_two_measured_stages_sum_and_attribute() -> None:
    cell = aggregate_stage_tokens(
        ["researcher", "verifier"],
        [_stage_out(5000, 800, "gemma4-12b", 3), _stage_out(400, 60, "gemma4-12b", 1)],
        wall_s_by_stage=[12.5, 2.0],
    )
    assert cell.partial is False
    assert [s.stage_name for s in cell.stages] == ["researcher", "verifier"]
    assert cell.stages[0].tokens_in == 5000
    assert cell.stages[0].tokens_out == 800
    assert cell.stages[0].model == "gemma4-12b"
    assert cell.stages[0].calls == 3
    assert cell.stages[0].wall_s == 12.5
    assert cell.tokens_in_total == 5400
    assert cell.tokens_out_total == 860
    assert cell.calls_total == 4
    assert cell.wall_s_total == 14.5


def test_stage_missing_keys_contributes_zero_and_marks_partial() -> None:
    """A stage lacking model/calls (a partial producer) contributes 0 + partial."""
    cell = aggregate_stage_tokens(
        ["researcher", "verifier"],
        [
            _stage_out(900, 200),
            {"tokens_in": 400, "tokens_out": 60},  # no model / calls
        ],
    )
    assert cell.partial is True
    assert cell.stages[0].tokens_in == 900
    # unmeasured stage contributes nothing, but keeps its slot for alignment
    assert cell.stages[1].tokens_in == 0
    assert cell.stages[1].model == ""
    assert cell.tokens_in_total == 900
    assert cell.tokens_out_total == 200


def test_non_dict_output_marks_partial() -> None:
    cell = aggregate_stage_tokens(
        ["researcher", "verifier"],
        [_stage_out(100, 20), "just a string"],
    )
    assert cell.partial is True
    assert cell.stages[1].tokens_in == 0
    assert cell.tokens_in_total == 100


def test_unpaired_suffix_from_midpipeline_error_marks_partial() -> None:
    """Pipeline errored at stage[1]: only one output present, verifier unpaired."""
    cell = aggregate_stage_tokens(
        ["researcher", "verifier"],
        [_stage_out(800, 180)],
        wall_s_by_stage=[1.5],
    )
    assert cell.partial is True
    assert len(cell.stages) == 1  # only the completed stage lands a record
    assert cell.stages[0].tokens_in == 800
    assert cell.tokens_in_total == 800


def test_wall_s_defaults_zero_when_absent_or_short() -> None:
    cell = aggregate_stage_tokens(
        ["researcher", "verifier"],
        [_stage_out(100, 20), _stage_out(50, 10)],
        wall_s_by_stage=[3.0],  # shorter than stages
    )
    assert cell.stages[0].wall_s == 3.0
    assert cell.stages[1].wall_s == 0.0
    assert cell.wall_s_total == 3.0

    cell_none = aggregate_stage_tokens(["researcher"], [_stage_out(100, 20)], wall_s_by_stage=None)
    assert cell_none.stages[0].wall_s == 0.0


def test_junk_token_values_coerce_to_zero() -> None:
    cell = aggregate_stage_tokens(
        ["researcher"],
        [{"tokens_in": None, "tokens_out": "notanint", "model": "m", "calls": None}],
    )
    assert cell.stages[0].tokens_in == 0
    assert cell.stages[0].tokens_out == 0
    assert cell.stages[0].calls == 0
    # still counts as "measured" — the keys are present, so no ValueError
    assert cell.partial is False


def test_all_stages_silent_raises() -> None:
    with pytest.raises(ValueError, match="no stage reported usage"):
        aggregate_stage_tokens(
            ["researcher", "verifier"],
            [{"answer": "x"}, {"verified_answer": "y"}],
        )


def test_reserved_total_stage_name_raises() -> None:
    with pytest.raises(ValueError, match="reserved roll-up row"):
        aggregate_stage_tokens(
            ["researcher", STAGE_TOTAL_KEY],
            [_stage_out(100, 20), _stage_out(50, 10)],
        )


def test_aggregate_feeds_mlflow_projection() -> None:
    """End-to-end: aggregate -> mlflow_stage_metrics yields the frozen names."""
    cell = aggregate_stage_tokens(
        ["researcher", "verifier"],
        [_stage_out(5000, 800, "gemma4-12b", 3), _stage_out(400, 60, "gemma4-12b", 1)],
        wall_s_by_stage=[12.5, 2.0],
    )
    metrics = mlflow_stage_metrics(cell)
    assert metrics["stage.researcher.tokens_out"] == 800.0
    assert metrics["stage.verifier.calls"] == 1.0
    assert metrics["stage.total.tokens_in"] == 5400.0
    assert metrics["stage.total.wall_s"] == 14.5
