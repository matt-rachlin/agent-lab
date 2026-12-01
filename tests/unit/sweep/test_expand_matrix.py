"""Sweep matrix expansion — `expand_matrix` + judge-panel expansion.

`expand_matrix` is the cartesian-product decision logic at the heart of a sweep.
It was only exercised via the full e2e sweep (DB + models + tasks). Here `get_tasks`
is the sole boundary mocked; the expansion cardinality, cell wiring, error paths,
and the judge-panel special case are tested in isolation.
"""

from __future__ import annotations

from typing import Any

import pytest

from lab.sweep.config import ExperimentRef, RunConfig, SweepConfig, TaskRef
from lab.sweep.runner import schedule
from lab.sweep.runner.schedule import (
    JUDGE_PANEL_BACKEND,
    expand_matrix,
)


def _tasks(*slugs: str) -> list[dict[str, Any]]:
    return [
        {
            "task_id": i + 1,
            "suite": "smoke",
            "slug": s,
            "category": "x",
            "difficulty": "easy",
            "payload": {"input": s},
        }
        for i, s in enumerate(slugs)
    ]


def _spec(
    *,
    models: list[str],
    configs: list[RunConfig] | None = None,
    seeds: list[int],
) -> SweepConfig:
    return SweepConfig(
        experiment=ExperimentRef(slug="exp-test"),
        tasks=TaskRef(suite="smoke", slugs=None),
        models=models,
        configs=configs or [RunConfig(name="default")],
        seeds=seeds,
    )


@pytest.fixture(autouse=True)
def _stub_tasks(monkeypatch: pytest.MonkeyPatch) -> None:
    # Default: two tasks. Individual tests override via monkeypatch again.
    monkeypatch.setattr(schedule, "get_tasks", lambda suite, slugs: _tasks("t1", "t2"))


# ---------------------------------------------------------------------------
# cardinality + cell wiring
# ---------------------------------------------------------------------------


def test_cartesian_cardinality() -> None:
    # 2 models x 2 tasks x 3 seeds x 1 config = 12 cells.
    spec = _spec(models=["m1", "m2"], seeds=[0, 1, 2])
    models = {"m1": (10, "ollama"), "m2": (20, "openai")}
    cells = expand_matrix(spec, experiment_id=99, models=models)
    assert len(cells) == 12
    # every (model, task, seed) combination appears exactly once
    keys = {(c.model_litellm_id, c.task_slug, c.seed) for c in cells}
    assert len(keys) == 12


def test_multiple_configs_multiply_the_matrix() -> None:
    spec = _spec(
        models=["m1"],
        configs=[RunConfig(name="a"), RunConfig(name="b")],
        seeds=[0],
    )
    cells = expand_matrix(spec, 1, {"m1": (10, "ollama")})
    # 1 model x 2 tasks x 1 seed x 2 configs = 4
    assert len(cells) == 4


def test_cell_carries_model_and_backend_from_lookup() -> None:
    spec = _spec(models=["m1"], seeds=[0])
    cells = expand_matrix(spec, 7, {"m1": (42, "vllm")})
    c = cells[0]
    assert c.model_id == 42
    assert c.model_backend == "vllm"
    assert c.experiment_id == 7
    assert c.experiment_slug == "exp-test"


def test_run_ids_unique_across_the_matrix() -> None:
    spec = _spec(models=["m1", "m2"], seeds=[0, 1])
    cells = expand_matrix(spec, 1, {"m1": (1, "b"), "m2": (2, "b")})
    run_ids = [c.run_id for c in cells]
    assert len(set(run_ids)) == len(run_ids)


# ---------------------------------------------------------------------------
# error paths
# ---------------------------------------------------------------------------


def test_unregistered_model_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = _spec(models=["ghost"], seeds=[0])
    with pytest.raises(ValueError, match=r"ghost.*not registered"):
        expand_matrix(spec, 1, {})  # empty lookup -> model missing


def test_no_tasks_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(schedule, "get_tasks", lambda suite, slugs: [])
    spec = _spec(models=["m1"], seeds=[0])
    with pytest.raises(ValueError, match="no tasks found"):
        expand_matrix(spec, 1, {"m1": (1, "b")})


# ---------------------------------------------------------------------------
# judge_panel expansion
# ---------------------------------------------------------------------------


def _panel_spec() -> SweepConfig:
    cfg = RunConfig(
        name="panelcfg",
        scaffold="judge_panel",
        extra={"panels": {"p1": ["j1", "j2"], "p2": ["j2", "j3"]}},
    )
    return SweepConfig(
        experiment=ExperimentRef(slug="exp-panel"),
        tasks=TaskRef(suite="smoke", slugs=None),
        models=["j1", "j2", "j3"],
        configs=[cfg],
        seeds=[0, 1],
    )


def test_judge_panel_expands_over_panels_not_judges() -> None:
    # The sweep unit is the PANEL: 2 panels x 2 tasks x 2 seeds = 8 cells,
    # NOT one-per-judge.
    spec = _panel_spec()
    models = {"j1": (1, "cloud"), "j2": (2, "cloud"), "j3": (3, "cloud")}
    cells = expand_matrix(spec, 5, models)
    assert len(cells) == 8
    panel_names = {c.model_litellm_id for c in cells}
    assert panel_names == {"p1", "p2"}


def test_judge_panel_cell_wiring() -> None:
    spec = _panel_spec()
    models = {"j1": (11, "cloud"), "j2": (22, "cloud"), "j3": (33, "cloud")}
    cells = expand_matrix(spec, 5, models)
    p1 = next(c for c in cells if c.model_litellm_id == "p1")
    # backend is the synthetic panel tag (routes to serial dispatch)
    assert p1.model_backend == JUDGE_PANEL_BACKEND
    # model_id points at the roster's FIRST judge (a valid FK)
    assert p1.model_id == 11


def test_judge_panel_missing_judge_raises() -> None:
    spec = _panel_spec()
    # j3 absent from the lookup -> panel p2 references an unregistered judge
    models = {"j1": (1, "cloud"), "j2": (2, "cloud")}
    with pytest.raises(ValueError, match="j3"):
        expand_matrix(spec, 5, models)
