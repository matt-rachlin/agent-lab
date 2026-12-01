"""Composition-level test: per-stage tokens + wall time flow through pipeline().

Asserts the 2b.8 producer surface — ``PipelineResult.stage_wall_s`` is timed per
completed stage and index-aligned with ``stage_outputs`` — so that
``aggregate_stage_tokens`` can attribute per-stage usage straight off a pipeline
run with fake bodies (no LLM).
"""

from __future__ import annotations

from typing import Any

from lab.platform.composition import PipelineResult, pipeline
from lab.platform.stage_telemetry import aggregate_stage_tokens


def _fake_researcher(_x: Any) -> dict[str, Any]:
    return {
        "answer": "researched",
        "tokens_in": 5000,
        "tokens_out": 800,
        "model": "gemma4-12b",
        "calls": 3,
    }


def _fake_verifier(prev: Any) -> dict[str, Any]:
    assert isinstance(prev, dict)  # the pipeline threaded the researcher output in
    return {
        "verified_answer": "verified: " + str(prev.get("answer")),
        "tokens_in": 400,
        "tokens_out": 60,
        "model": "gemma4-12b",
        "calls": 1,
    }


def test_pipeline_records_wall_s_aligned_with_outputs() -> None:
    pr = pipeline(
        [("researcher", _fake_researcher), ("verifier", _fake_verifier)],
        initial_input="q",
    )
    assert pr.ok
    assert len(pr.stage_outputs) == 2
    # New additive field: one wall-time per completed stage, index-aligned.
    assert len(pr.stage_wall_s) == len(pr.stage_outputs)
    assert all(isinstance(w, float) and w >= 0.0 for w in pr.stage_wall_s)


def test_per_stage_tokens_flow_through_pipeline_to_aggregate() -> None:
    pr = pipeline(
        [("researcher", _fake_researcher), ("verifier", _fake_verifier)],
        initial_input="q",
    )
    cell = aggregate_stage_tokens(
        ["researcher", "verifier"],
        pr.stage_outputs,
        wall_s_by_stage=pr.stage_wall_s,
    )
    assert cell.partial is False
    assert cell.stages[0].stage_name == "researcher"
    assert cell.stages[0].tokens_in == 5000
    assert cell.stages[0].tokens_out == 800
    assert cell.stages[0].model == "gemma4-12b"
    assert cell.stages[0].calls == 3
    # wall_s came from the pipeline's own timing, not the body dict.
    assert cell.stages[0].wall_s == pr.stage_wall_s[0]
    assert cell.stages[1].tokens_in == 400
    assert cell.tokens_in_total == 5400
    assert cell.tokens_out_total == 860
    assert cell.calls_total == 4


def test_pipeline_error_keeps_wall_s_and_outputs_aligned() -> None:
    def _boom(_prev: Any) -> dict[str, Any]:
        raise RuntimeError("verifier exploded")

    pr = pipeline(
        [("researcher", _fake_researcher), ("verifier", _boom)],
        initial_input="q",
    )
    assert not pr.ok
    assert pr.error_stage == 1
    # The failing stage produced neither an output nor a wall-time entry.
    assert len(pr.stage_outputs) == 1
    assert len(pr.stage_wall_s) == 1
    # Aggregating the partial run marks the unpaired verifier partial.
    cell = aggregate_stage_tokens(
        ["researcher", "verifier"], pr.stage_outputs, wall_s_by_stage=pr.stage_wall_s
    )
    assert cell.partial is True
    assert cell.tokens_in_total == 5000


def test_stage_wall_s_defaults_empty_on_fresh_result() -> None:
    # Back-compat: an explicitly-constructed PipelineResult has an empty list.
    pr = PipelineResult(stage_outputs=[{"tokens_in": 1, "tokens_out": 1}])
    assert pr.stage_wall_s == []
