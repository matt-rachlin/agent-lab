"""MemoryBench admission loader and per-item result adapter.

This module only maps exported JSON/JSONL rows and already-computed upstream
metric details. It does not download the dataset, replay feedback, invoke a
memory system, or reproduce MemoryBench's dataset-specific scorers.

Dataset source: https://huggingface.co/datasets/THUIR/MemoryBench
Code source: https://github.com/THUIR/MemoryBench
License: MIT (declared by both sources at the pinned revisions below).
"""

from __future__ import annotations

import ast
import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lab.eval.framework import EvalResult
from lab.tasks.registry import Task as LabTask
from lab.tasks.registry import TaskRubric

SUITE_NAME = "memorybench"
SOURCE_URL = "https://huggingface.co/datasets/THUIR/MemoryBench"
SOURCE_REVISION = "3acd60a4bd35b43b408f0e6db4c5f1e88df5e96d"
CODE_SOURCE_URL = "https://github.com/THUIR/MemoryBench"
CODE_REVISION = "5eafebca4e9ffbb2f0087ade13c498cf95fbc09a"
LICENSE = "MIT"
LICENSE_GATED = False


def _decode_structured(value: Any) -> Any:
    """Decode structured HF string columns without executing code."""
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        try:
            return ast.literal_eval(value)
        except (SyntaxError, ValueError):
            return value


def _prompt_text(row: Mapping[str, Any]) -> tuple[str, list[dict[str, str]] | None]:
    prompt = row.get("input_prompt")
    if isinstance(prompt, str) and prompt.strip():
        return prompt.strip(), None

    raw_messages = _decode_structured(row.get("input_chat_messages"))
    if not isinstance(raw_messages, list) or not raw_messages:
        raise ValueError("MemoryBench row needs input_prompt or input_chat_messages")
    messages: list[dict[str, str]] = []
    for message in raw_messages:
        if not isinstance(message, Mapping):
            raise ValueError("MemoryBench input_chat_messages entries must be objects")
        role = message.get("role")
        content = message.get("content")
        if not isinstance(role, str) or not isinstance(content, str):
            raise ValueError("MemoryBench chat messages need string role/content")
        messages.append({"role": role, "content": content})
    text = "\n\n".join(f"{message['role']}: {message['content']}" for message in messages)
    return text, messages


def _slug(dataset: str, test_idx: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", f"{dataset}-{test_idx}").strip("-")


def memorybench_example_to_task(
    row: Mapping[str, Any],
    *,
    split: str = "test",
    metric: str | None = None,
) -> LabTask:
    """Map one official MemoryBench row into the lab ``Task`` model."""
    dataset = row.get("dataset_name")
    if not isinstance(dataset, str) or not dataset.strip():
        raise ValueError("MemoryBench row is missing dataset_name")
    test_idx_raw = row.get("test_idx")
    if test_idx_raw is None or isinstance(test_idx_raw, bool):
        raise ValueError("MemoryBench row is missing test_idx")
    test_idx = str(test_idx_raw)

    lang = row.get("lang")
    if not isinstance(lang, str) or not lang:
        raise ValueError(f"MemoryBench row {dataset}/{test_idx} is missing lang")
    info = _decode_structured(row.get("info"))
    if not isinstance(info, Mapping):
        raise ValueError(f"MemoryBench row {dataset}/{test_idx} has invalid info")

    prompt, chat_messages = _prompt_text(row)
    dialog = _decode_structured(row.get("dialog"))
    feedback = _decode_structured(row.get("implicit_feedback"))
    rubric = TaskRubric.model_validate(
        {
            "type": "custom",
            "memorybench_dataset": dataset,
            "memorybench_test_idx": test_idx,
            "memorybench_split": split,
            "memorybench_metric": metric,
            "lang": lang,
            "info": dict(info),
            "input_chat_messages": chat_messages,
            "dialog": dialog,
            "implicit_feedback": feedback,
        }
    )
    return LabTask(
        suite=SUITE_NAME,
        slug=_slug(dataset, test_idx),
        category=dataset,
        external_id=f"{dataset}/{test_idx}",
        description=f"MemoryBench {dataset} {split} item {test_idx}",
        input=prompt,
        max_turns=1,
        tool_budget=0,
        rubric=rubric,
    )


def load_memorybench_tasks(
    path: Path,
    *,
    split: str = "test",
    metric: str | None = None,
    limit: int | None = None,
) -> list[LabTask]:
    """Load MemoryBench rows from a JSON/JSONL export without downloading it.

    JSON may be a row list or a ``{"train": [...], "test": [...]}`` mapping.
    JSONL is treated as the requested split. Dataset-specific Arrow snapshots
    should be exported to one of these formats by the admission workflow.
    """
    if limit is not None and limit < 0:
        raise ValueError("limit must be >= 0")
    if path.suffix == ".jsonl":
        raw_rows: Any = [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    elif path.suffix == ".json":
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, Mapping):
            if split not in raw:
                raise ValueError(f"MemoryBench JSON has no {split!r} split")
            raw_rows = raw[split]
        else:
            raw_rows = raw
    else:
        raise ValueError("MemoryBench export must be .json or .jsonl")

    if not isinstance(raw_rows, list):
        raise ValueError("MemoryBench rows must be a JSON list")
    selected = raw_rows[:limit] if limit is not None else raw_rows
    tasks: list[LabTask] = []
    for row in selected:
        if not isinstance(row, Mapping):
            raise ValueError("MemoryBench rows must be JSON objects")
        tasks.append(memorybench_example_to_task(row, split=split, metric=metric))
    return tasks


@dataclass(frozen=True)
class MemoryBenchCellResult:
    """Lab-owned scalar projection of one upstream evaluation detail."""

    dataset: str
    test_idx: str
    metric: str
    score: float
    metrics: dict[str, Any]

    @classmethod
    def from_upstream(
        cls, raw: Mapping[str, Any], *, metric: str | None = None
    ) -> MemoryBenchCellResult:
        dataset = raw.get("dataset")
        if not isinstance(dataset, str) or not dataset:
            raise ValueError("MemoryBench result is missing dataset")
        test_idx_raw = raw.get("test_idx")
        if test_idx_raw is None or isinstance(test_idx_raw, bool):
            raise ValueError("MemoryBench result is missing test_idx")
        metrics_raw = raw.get("metrics")
        if not isinstance(metrics_raw, Mapping) or not metrics_raw:
            raise ValueError("MemoryBench result is missing metrics")
        if metric is None:
            if len(metrics_raw) != 1:
                raise ValueError(
                    "metric is required when a MemoryBench result has multiple metrics"
                )
            metric = str(next(iter(metrics_raw)))
        if metric not in metrics_raw:
            raise ValueError(f"MemoryBench result has no metric {metric!r}")
        value = metrics_raw[metric]
        if isinstance(value, (bool, int, float)):
            score = float(value)
        else:
            raise ValueError(f"MemoryBench metric {metric!r} is non-numeric")
        if not math.isfinite(score):
            raise ValueError(f"MemoryBench metric {metric!r} is non-finite")
        return cls(dataset, str(test_idx_raw), metric, score, dict(metrics_raw))

    def to_eval_result(self, *, threshold: float | None = None) -> EvalResult:
        """Map the selected official metric onto the lab scalar result shape."""
        passed = self.score >= threshold if threshold is not None else None
        return EvalResult.scored(
            self.score,
            passed=passed,
            reasoning=f"MemoryBench {self.dataset} {self.metric}: {self.score:g}",
            memorybench_dataset=self.dataset,
            memorybench_test_idx=self.test_idx,
            metric=self.metric,
            metrics=dict(self.metrics),
        )


def memorybench_result_to_eval_result(
    raw: Mapping[str, Any],
    *,
    metric: str | None = None,
    threshold: float | None = None,
) -> EvalResult:
    """Parse one upstream evaluation detail into a lab ``EvalResult``."""
    return MemoryBenchCellResult.from_upstream(raw, metric=metric).to_eval_result(
        threshold=threshold
    )


__all__ = [
    "CODE_REVISION",
    "CODE_SOURCE_URL",
    "LICENSE",
    "LICENSE_GATED",
    "SOURCE_REVISION",
    "SOURCE_URL",
    "SUITE_NAME",
    "MemoryBenchCellResult",
    "load_memorybench_tasks",
    "memorybench_example_to_task",
    "memorybench_result_to_eval_result",
]
