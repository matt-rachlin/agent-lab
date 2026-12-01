"""Fixture tests for the MemoryBench admission adapter."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lab.eval.external.memorybench import (
    LICENSE,
    LICENSE_GATED,
    SOURCE_URL,
    MemoryBenchCellResult,
    load_memorybench_tasks,
    memorybench_result_to_eval_result,
)

pytestmark = pytest.mark.integration


def _fixture_row() -> dict[str, object]:
    return {
        "test_idx": 456,
        "input_chat_messages": json.dumps(
            [
                {"role": "system", "content": "Answer concisely."},
                {"role": "user", "content": "What does ironside mean?"},
            ]
        ),
        "dataset_name": "NFCats",
        "lang": "en",
        "info": json.dumps({"golden_answer": "A person of great strength."}),
        "dialog": json.dumps(
            [
                {"role": "user", "content": "What does ironside mean?"},
                {"role": "assistant", "content": "A steadfast person."},
            ]
        ),
        "implicit_feedback": json.dumps(
            [{"round": 1, "satisfaction_score": 8, "terminated": True}]
        ),
    }


def test_jsonl_row_maps_to_lab_task(tmp_path: Path) -> None:
    export = tmp_path / "nfcats.jsonl"
    export.write_text(json.dumps(_fixture_row()) + "\n", encoding="utf-8")

    tasks = load_memorybench_tasks(export, split="test", metric="accuracy")
    assert len(tasks) == 1
    task = tasks[0]
    assert task.suite == "memorybench"
    assert task.slug == "NFCats-456"
    assert task.category == "NFCats"
    assert task.external_id == "NFCats/456"
    assert "user: What does ironside mean?" in task.input
    assert task.max_turns == 1
    assert task.tool_budget == 0

    assert task.rubric is not None
    rubric = task.rubric.model_dump()
    assert rubric["type"] == "custom"
    assert rubric["memorybench_test_idx"] == "456"
    assert rubric["memorybench_split"] == "test"
    assert rubric["memorybench_metric"] == "accuracy"
    assert rubric["info"]["golden_answer"] == "A person of great strength."
    assert rubric["implicit_feedback"][0]["satisfaction_score"] == 8


def test_upstream_metric_maps_to_lab_eval_result() -> None:
    upstream = {
        "test_idx": 456,
        "dataset": "NFCats",
        "metrics": {"accuracy": True, "f1": 0.75},
    }
    cell = MemoryBenchCellResult.from_upstream(upstream, metric="f1")
    assert cell.dataset == "NFCats"
    assert cell.score == 0.75

    result = memorybench_result_to_eval_result(upstream, metric="f1", threshold=0.7)
    assert result.score == 0.75
    assert result.passed is True
    assert result.skipped is False
    assert result.metadata == {
        "memorybench_dataset": "NFCats",
        "memorybench_test_idx": "456",
        "metric": "f1",
        "metrics": {"accuracy": True, "f1": 0.75},
    }

    with pytest.raises(ValueError, match="metric is required"):
        memorybench_result_to_eval_result(upstream)


def test_source_and_license_are_pinned_and_ungated() -> None:
    assert SOURCE_URL == "https://huggingface.co/datasets/THUIR/MemoryBench"
    assert LICENSE == "MIT"
    assert LICENSE_GATED is False
