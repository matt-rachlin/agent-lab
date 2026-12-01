"""Unit tests for the EXP-084 dLLM FIM driver — CPU-only, no models, no GPU.

Loads ``scripts/exp084_dllm_infill.py`` directly and exercises the pure logic:
lane/cell-matrix construction, the graceful-skip cell path, pass^k, and the
aggregation — with the engines mocked (no binary, no ollama).
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "exp084_dllm_infill.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("exp084_dllm_infill", _SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["exp084_dllm_infill"] = mod
    spec.loader.exec_module(mod)
    return mod


exp = _load()


# --- pass^k ----------------------------------------------------------------


def test_pass_hat_k_semantics() -> None:
    # pass^1 = c/n
    assert exp.pass_hat_k(4, 8, 1) == pytest.approx(0.5)
    # all-correct → 1.0 for any k
    assert exp.pass_hat_k(8, 8, 8) == pytest.approx(1.0)
    # fewer correct than k → 0
    assert exp.pass_hat_k(3, 8, 4) == 0.0
    # C(4,2)/C(8,2) = 6/28
    assert exp.pass_hat_k(4, 8, 2) == pytest.approx(6 / 28)


# --- lane + cell matrix ----------------------------------------------------


def test_build_lanes_all_skip_without_weights_or_ollama(tmp_path: Path) -> None:
    # No GGUFs in the dir + ollama unreachable → every lane carries a skip reason,
    # but lane construction itself never raises (graceful).
    lanes = exp.build_lanes(tmp_path, [32, 128], temperature=0.2, block_length=32, probe=False)
    # 1 dLLM (Dream; LLaDA dropped as unloadable, c5f63240) x 2 step configs
    # + 1 AR lane = 3 lanes
    assert len(lanes) == 3
    dllm = [la for la in lanes if la.kind == "dllm"]
    assert len(dllm) == 2
    assert all(la.skip_reason is not None for la in dllm)  # no weights
    ar = [la for la in lanes if la.kind == "ar"]
    assert len(ar) == 1
    assert ar[0].model_id == exp.AR_MODEL


def test_build_cells_matrix_size(tmp_path: Path) -> None:
    lanes = exp.build_lanes(tmp_path, [64], temperature=0.2, block_length=32, probe=False)
    # fabricate 3 tiny tasks
    from lab.tasks.fim_infill import FimCategory, FimTask

    tasks = [
        FimTask(
            suite="s",
            task_id=f"return_expr-{i:08x}",
            category=FimCategory.RETURN_EXPR,
            prefix="def f():\n    return ",
            hole="1",
            suffix="\n",
            kind="exact",
        )
        for i in range(3)
    ]
    seeds = [0, 1, 2, 3]
    cells = exp.build_cells(lanes, tasks, seeds)
    # 3 lanes (2 dllm@1step + 1 ar) x 3 tasks x 4 seeds
    assert len(cells) == len(lanes) * len(tasks) * len(seeds)
    assert {c.model_id for c in cells} == {la.model_id for la in lanes}
    assert all(0 <= c.seed < 4 for c in cells)


def test_step_configs_named() -> None:
    assert exp._step_configs([32, 128]) == [("steps32", 32), ("steps128", 128)]


# --- cell execution: skip path ---------------------------------------------


def test_run_cell_records_skip(tmp_path: Path) -> None:
    lanes = exp.build_lanes(tmp_path, [64], temperature=0.2, block_length=32, probe=False)
    lane_by_key = {(la.model_id, la.config_name): la for la in lanes}
    from lab.tasks.fim_infill import FimCategory, FimTask

    task = FimTask(
        suite="s",
        task_id="return_expr-deadbeef",
        category=FimCategory.RETURN_EXPR,
        prefix="def f():\n    return ",
        hole="1",
        suffix="\n",
        kind="exact",
    )
    # pick a dLLM lane (skipped: no weights)
    dllm_lane = next(la for la in lanes if la.kind == "dllm")
    cell = exp.Cell(
        model_id=dllm_lane.model_id,
        kind="dllm",
        config_name=dllm_lane.config_name,
        task_id=task.task_id,
        seed=0,
        steps=dllm_lane.params.steps,
    )
    rec = exp._run_cell(lane_by_key, cell, task)
    assert rec["status"] == "skipped"
    assert rec["verified"] is False
    assert rec["error"]  # a non-empty skip reason


# --- cell execution: ok path with a mock engine ----------------------------


class _StubEngine:
    """A SupportsInfill stub that returns a fixed fill (no binary/network)."""

    model_id = "stub"

    def __init__(self, fill_text: str) -> None:
        self._fill = fill_text

    def available(self) -> str | None:
        return None

    def fill(self, prefix: str, suffix: str, *, params: object = None) -> object:
        return exp.InfillResult(
            text=self._fill,
            raw_stdout="",
            tokens_out=3,
            wall_s=0.1,
            tok_per_s=30.0,
            steps=64,
            backend="stub",
            model=self.model_id,
        )

    def draft(self, prompt: str, *, params: object = None) -> object:
        return self.fill(prompt, "")


def test_run_cell_grades_correct_and_wrong() -> None:
    from lab.tasks.fim_infill import FimCategory, FimTask

    task = FimTask(
        suite="s",
        task_id="return_expr-cafe",
        category=FimCategory.RETURN_EXPR,
        prefix="def add(a, b):\n    return ",
        hole="a + b",
        suffix="\n",
        kind="exec",
        harness="assert add(2, 3) == 5",
    )
    lane_ok = exp.Lane(
        model_id="stub",
        kind="dllm",
        config_name="steps64",
        params=exp.DllmParams(steps=64),
        engine=_StubEngine("a + b"),
    )
    lane_bad = exp.Lane(
        model_id="stub2",
        kind="dllm",
        config_name="steps64",
        params=exp.DllmParams(steps=64),
        engine=_StubEngine("a - b"),
    )
    key = {
        ("stub", "steps64"): lane_ok,
        ("stub2", "steps64"): lane_bad,
    }
    ok_cell = exp.Cell("stub", "dllm", "steps64", task.task_id, 0, 64)
    bad_cell = exp.Cell("stub2", "dllm", "steps64", task.task_id, 0, 64)
    ok = exp._run_cell(key, ok_cell, task)
    bad = exp._run_cell(key, bad_cell, task)
    assert ok["status"] == "ok"
    assert ok["verified"] is True
    assert ok["correct"] is True
    assert ok["tok_per_s"] == 30.0
    assert bad["status"] == "ok"
    assert bad["verified"] is False
    assert bad["correct"] is False


# --- aggregation -----------------------------------------------------------


def test_aggregate_pass_k_and_skips() -> None:
    # Two arms: one all-correct scored, one all-skipped.
    records = []
    for _seed in range(8):
        records.append(
            {
                "model": "m",
                "config": "steps64",
                "kind": "dllm",
                "steps": 64,
                "task_slug": "t1",
                "status": "ok",
                "correct": True,
                "tok_per_s": 20.0,
                "wall_s": 0.5,
            }
        )
    for _seed in range(8):
        records.append(
            {
                "model": "m2",
                "config": "steps64",
                "kind": "dllm",
                "steps": 64,
                "task_slug": "t1",
                "status": "skipped",
                "error": "no weights",
            }
        )
    summary = exp._aggregate(records, n_resamples=50, seed=1)
    ok_arm = summary["arms"]["m::steps64"]
    assert ok_arm["pass_k"]["1"]["point"] == pytest.approx(1.0)
    assert ok_arm["pass_k"]["8"]["point"] == pytest.approx(1.0)
    assert ok_arm["tok_per_s_mean"] == 20.0
    assert ok_arm["n_skipped"] == 0
    skip_arm = summary["arms"]["m2::steps64"]
    assert skip_arm["n_scored"] == 0
    assert skip_arm["n_skipped"] == 8
