"""F-032 followup #3 — per-stage cost block on composition cells.

The composition runner must aggregate per-stage ``tokens_in`` /
``tokens_out`` into a single structured cost block on the cell record,
so the scoreboard cost slot can be backfilled for pipeline cells
(EXP-030 v4 wrote NULL ``cost_usd`` on every composition cell because
this seam didn't exist).

Schema (matches ``docs/exp/EXP-030b-monitoring.md`` pipeline-record
output):

    {
        "tokens_in_<stage>":  int,
        "tokens_out_<stage>": int,
        ...
        "cost_usd":           float | None,
        "partial":            bool,
    }

``partial=True`` flags that at least one stage couldn't emit tokens
(e.g., a no-network verifier arm); the cost is a floor, not a true
total.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

from lab.platform.composition import PipelineResult
from lab.sweep.runner.composition_cell import (
    _build_cost_block,
    _pipeline_result_to_cell_result,
)

# --- _build_cost_block --------------------------------------------------


def test_two_stage_pipeline_sums_correctly() -> None:
    """Researcher + verifier: per-stage keys land, totals roll up."""
    block = _build_cost_block(
        stage_names=["researcher", "verifier"],
        stage_outputs=[
            {"answer": "x", "tokens_in": 1200, "tokens_out": 300},
            {"verified_answer": "x", "tokens_in": 400, "tokens_out": 150},
        ],
        model=None,  # skip cost lookup; we only check token roll-up
    )
    assert block["tokens_in_researcher"] == 1200
    assert block["tokens_out_researcher"] == 300
    assert block["tokens_in_verifier"] == 400
    assert block["tokens_out_verifier"] == 150
    assert block["partial"] is False
    assert block["cost_usd"] is None  # no model => no pricing


def test_two_stage_pipeline_with_model_prices() -> None:
    """When ``model`` resolves in the price table, ``cost_usd`` is non-null."""
    with patch(
        "lab.observability.cost.compute_cost_usd",
        return_value=0.0042,
    ) as priced:
        block = _build_cost_block(
            stage_names=["researcher", "verifier"],
            stage_outputs=[
                {"answer": "x", "tokens_in": 1200, "tokens_out": 300},
                {"verified_answer": "x", "tokens_in": 400, "tokens_out": 150},
            ],
            model="minimax-m3-cloud",
        )
    # compute_cost_usd called once with summed totals.
    priced.assert_called_once_with("minimax-m3-cloud", 1600, 450)
    assert block["cost_usd"] == pytest.approx(0.0042)
    assert block["partial"] is False


def test_stage_with_null_cost_marks_partial() -> None:
    """A stage whose output lacks tokens flips partial=True; other stages still sum."""
    block = _build_cost_block(
        stage_names=["researcher", "verifier"],
        stage_outputs=[
            {"answer": "x", "tokens_in": 900, "tokens_out": 200},
            # No-network verifier arm: no tokens emitted.
            {"verified_answer": "x"},
        ],
        model=None,
    )
    assert block["tokens_in_researcher"] == 900
    assert block["tokens_out_researcher"] == 200
    assert "tokens_in_verifier" not in block
    assert "tokens_out_verifier" not in block
    assert block["partial"] is True


def test_all_stages_null_tokens_raises() -> None:
    """A pipeline where no stage emits usage is broken — must raise."""
    with pytest.raises(ValueError, match="no stage emitted tokens_in/tokens_out"):
        _build_cost_block(
            stage_names=["researcher", "verifier"],
            stage_outputs=[
                {"answer": "no tokens here"},
                {"verified_answer": "still no tokens"},
            ],
            model=None,
        )


def test_unknown_model_keeps_cost_usd_none_and_does_not_raise() -> None:
    """Price-table miss: cost_usd is None, partial stays False."""
    with patch("lab.observability.cost.compute_cost_usd", return_value=None):
        block = _build_cost_block(
            stage_names=["researcher", "verifier"],
            stage_outputs=[
                {"answer": "x", "tokens_in": 100, "tokens_out": 50},
                {"verified_answer": "x", "tokens_in": 50, "tokens_out": 20},
            ],
            model="some-unmapped-model",
        )
    assert block["cost_usd"] is None
    assert block["partial"] is False
    assert block["tokens_in_researcher"] == 100


def test_error_path_shorter_stage_outputs_still_emits_block() -> None:
    """Pipeline errored at stage[1]: stage_outputs has only the researcher entry.

    The cost block still lands for the completed stage, and ``partial=True``
    because the verifier never produced a record.
    """
    block = _build_cost_block(
        stage_names=["researcher", "verifier"],
        stage_outputs=[
            {"answer": "x", "tokens_in": 800, "tokens_out": 180},
        ],
        model=None,
    )
    assert block["tokens_in_researcher"] == 800
    assert block["tokens_out_researcher"] == 180
    assert "tokens_in_verifier" not in block
    assert block["partial"] is True


# --- F-032 v4 sweep replay: cell-level integration ----------------------


def test_f032_v4_sweep_replay_produces_non_null_cost_usd() -> None:
    """Replay of the F-032 EXP-030 v4 cell shape: pipeline cell now lands a
    ``cost_usd`` instead of writing NULL like v4 did.

    Cell shape lifted from `analysis/f-032-exp-030-v4-postmortem.json`
    (pipeline arm, COMP-CLOUD-WINNERS-004): researcher + verifier with
    minimax-m3-cloud tier pricing. The exact dollar amount depends on
    the price table; what we assert is that the cost slot is no longer
    structurally null.
    """
    pr = PipelineResult(
        stage_outputs=[
            {"answer": "Climate paper X says Y.", "tokens_in": 8400, "tokens_out": 1200},
            {
                "verified_answer": "Climate paper X says Y. [verified]",
                "tokens_in": 2200,
                "tokens_out": 480,
            },
        ],
        final_output={
            "verified_answer": "Climate paper X says Y. [verified]",
            "tokens_in": 2200,
            "tokens_out": 480,
        },
    )
    with patch(
        "lab.observability.cost.compute_cost_usd",
        return_value=0.0089,
    ):
        cr = _pipeline_result_to_cell_result(
            run_id="run-replay",
            pr=pr,
            latency_ms=4200,
            stage_names=["researcher", "verifier"],
            model="minimax-m3-cloud",
        )

    # Before this fix, cost_usd was None on every pipeline cell.
    assert cr.cost_usd is not None
    assert cr.cost_usd == pytest.approx(0.0089)
    # Totals are still summed into the CellResult so persistence.py's
    # _compute_cost_usd_if_missing has something to price.
    assert cr.tokens_in == 10600
    assert cr.tokens_out == 1680
    # Structured cost block is on the raw_response under pipeline.cost.
    assert cr.raw_response is not None
    pipeline_block = cr.raw_response["pipeline"]
    assert "cost" in pipeline_block
    cost = pipeline_block["cost"]
    assert cost["tokens_in_researcher"] == 8400
    assert cost["tokens_out_researcher"] == 1200
    assert cost["tokens_in_verifier"] == 2200
    assert cost["tokens_out_verifier"] == 480
    assert cost["cost_usd"] == pytest.approx(0.0089)
    assert cost["partial"] is False


def test_pipeline_result_without_stage_names_skips_cost_block() -> None:
    """Back-compat: older callers that don't pass stage_names still get a CellResult."""
    pr = PipelineResult(
        stage_outputs=[{"answer": "x", "tokens_in": 100, "tokens_out": 50}],
        final_output={"answer": "x", "tokens_in": 100, "tokens_out": 50},
    )
    cr = _pipeline_result_to_cell_result(run_id="r", pr=pr, latency_ms=1)
    assert cr.cost_usd is None
    assert cr.raw_response is not None
    # No "cost" key when stage_names wasn't threaded.
    assert "cost" not in cr.raw_response["pipeline"]
    # But totals still aggregate so persistence.py can price the cell.
    assert cr.tokens_in == 100
    assert cr.tokens_out == 50


def test_error_path_emits_cost_block_with_partial_true() -> None:
    """Stage-error cells still land a cost block (partial=True) for the
    completed-before-failure stages so cost attribution survives errors."""
    pr = PipelineResult(
        stage_outputs=[{"answer": "researcher ran", "tokens_in": 900, "tokens_out": 250}],
        error_stage=1,
        error_stage_name="verifier",
        error="RuntimeError: boom",
    )
    with patch("lab.observability.cost.compute_cost_usd", return_value=0.0017):
        cr = _pipeline_result_to_cell_result(
            run_id="r",
            pr=pr,
            latency_ms=10,
            stage_names=["researcher", "verifier"],
            model="minimax-m3-cloud",
        )
    assert cr.status == "error"
    assert cr.cost_usd == pytest.approx(0.0017)
    assert cr.raw_response is not None
    cost = cr.raw_response["pipeline"]["cost"]
    assert cost["partial"] is True
    assert cost["tokens_in_researcher"] == 900
    assert "tokens_in_verifier" not in cost


def test_broken_pipeline_no_emit_warns_but_lands_cell(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """If every stage somehow produced output but none emitted tokens, the
    cost-block builder raises — but the caller swallows the ValueError and
    lands the cell without a cost block (logged as a warning)."""
    pr = PipelineResult(
        stage_outputs=[
            {"answer": "no usage"},
            {"verified_answer": "still none"},
        ],
        final_output={"verified_answer": "still none"},
    )
    captured: list[dict[str, Any]] = []

    def _capture(event: str, **kw: Any) -> None:
        captured.append({"event": event, **kw})

    with patch(
        "lab.sweep.runner.composition_cell.log.warning",
        side_effect=_capture,
    ):
        cr = _pipeline_result_to_cell_result(
            run_id="r",
            pr=pr,
            latency_ms=1,
            stage_names=["researcher", "verifier"],
            model="minimax-m3-cloud",
        )
    assert cr.status == "done"
    assert cr.cost_usd is None
    assert cr.raw_response is not None
    assert "cost" not in cr.raw_response["pipeline"]
    assert any(c["event"] == "composition_cost_block_broken" for c in captured)
