"""Unit tests for the EXP-081 refine-loop driver — CPU-only, no GPU/subprocess.

Exercises: cell matrix, the sub-seed triplet, element-caption derivation, the
all-correct grade, both arm cell paths (worker + critic + scorer mocked), and the
paired-delta aggregation.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"


def _load() -> ModuleType:
    sys.path.insert(0, str(_SCRIPTS))
    spec = importlib.util.spec_from_file_location(
        "exp081_refine_loop", _SCRIPTS / "exp081_refine_loop.py"
    )
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["exp081_refine_loop"] = mod
    spec.loader.exec_module(mod)
    return mod


exp = _load()
from _diffusion_sweep import (  # type: ignore[import-not-found]  # noqa: E402  # pyright: ignore[reportMissingImports]
    BlockOutcome,
    GenOutcome,
    ScoreOutcome,
    SeedResult,
)
from lab.diffusion.refine import Critique, ElementCheck  # noqa: E402

from lab.tasks.diffusion import DiffCategory, DiffusionPromptTask, Expectation  # noqa: E402


def _task(expect: Expectation, prompt: str = "a photo") -> DiffusionPromptTask:
    return DiffusionPromptTask(
        suite="geneval-compositional-v1",
        prompt_id="two_object-deadbeef",
        category=DiffCategory.TWO_OBJECT,
        prompt=prompt,
        expect=expect,
    )


# --- matrix + seeds --------------------------------------------------------


def test_build_cells_both_arms() -> None:
    tasks = [
        _task(Expectation(objects=["cat"])).model_copy(update={"prompt_id": f"id-{i}"})
        for i in range(2)
    ]
    cells = exp.build_cells(tasks, [0, 1, 2])
    assert len(cells) == 2 * 2 * 3  # arms x prompts x seeds
    assert {c.arm for c in cells} == {"refine", "bon"}


def test_arm_subseeds_distinct_and_shared() -> None:
    assert exp.arm_subseeds(0, 3) == [0, 1000, 2000]
    assert exp.arm_subseeds(5, 2) == [5, 1005]
    # distinct so best-of-N gets diverse samples
    assert len(set(exp.arm_subseeds(3, 3))) == 3


# --- element captions ------------------------------------------------------


def test_element_captions_covers_each_shape() -> None:
    caps = dict(
        exp.element_captions(
            Expectation(
                objects=["car", "bench"],
                colors={"car": "red"},
                counts={"bench": 2},
                relation="left_of",
                relation_args=["car", "bench"],
                text="OPEN",
            )
        )
    )
    assert caps["color:car"] == "a photo of a red car"
    assert caps["count:bench"] == "a photo of 2 bench"
    assert "to the left of" in caps["relation:left_of"]
    assert 'text "OPEN"' in caps["text"]
    # a plain object with no count/color emits the generic caption
    caps2 = dict(exp.element_captions(Expectation(objects=["dog"])))
    assert caps2["object:dog"] == "a photo of a dog"


def test_grade_all_correct_gate() -> None:
    expect = Expectation(objects=["cat", "dog"])

    def _score(*, metric: str, image_path: Path, prompt: str, env: object) -> ScoreOutcome:
        val = 0.9 if "cat" in prompt else 0.3  # dog fails the gate
        return ScoreOutcome(metric=metric, version="v", axis="a", value=val)

    graded = exp.grade_all_correct(Path("/tmp/x.png"), expect, tau=0.5, env={}, score_fn=_score)
    assert graded["all_correct"] is False
    assert graded["n_elements"] == 2
    # both above gate → all-correct
    graded2 = exp.grade_all_correct(
        Path("/tmp/x.png"),
        Expectation(objects=["cat"]),
        tau=0.5,
        env={},
        score_fn=_score,
    )
    assert graded2["all_correct"] is True


# --- cell execution (worker + critic + scorer mocked) ----------------------


def _ctx(critic: object, persist: bool = False) -> object:
    return exp.GenContext(
        model_id="sdxl-base",
        width=1024,
        height=1024,
        steps=25,
        gpu_wait_sec=1.0,
        env={},
        critic=critic,
        persist_scores=persist,
    )


class _StubCritic:
    """Returns an all-passed critique so refine stops after one iteration."""

    def critique(self, image: object, prompt: str) -> Critique:
        return Critique(score=0.95, elements=(ElementCheck(element="cat", passed=True),))


def _patch_worker_and_scorer(monkeypatch: pytest.MonkeyPatch, gate_value: float = 0.9) -> None:
    def _worker(**_kw: object) -> GenOutcome:
        return GenOutcome(
            status="succeeded",
            model_id="sdxl-base",
            seed=0,
            shas=["sha-abc"],
            image_paths=[Path("/tmp/x.png")],
            wall_s=1.0,
        )

    def _score(*, metric: str, image_path: Path, prompt: str, env: object) -> ScoreOutcome:
        return ScoreOutcome(metric=metric, version="v", axis="a", value=gate_value)

    monkeypatch.setattr(exp, "run_worker", _worker)
    monkeypatch.setattr(exp, "score_image", _score)


def _patch_multiseed_and_scorer(
    monkeypatch: pytest.MonkeyPatch, gate_value: float = 0.6
) -> dict[str, list[int]]:
    """Patch the BoN batched generator. Returns a spy dict (load count + seeds)."""
    spy: dict[str, list[int]] = {"loads": [], "seeds": []}

    def _multiseed(*, prompt: str, model_id: str, seeds: list[int], **_kw: object) -> BlockOutcome:
        spy["loads"].append(1)
        spy["seeds"] = list(seeds)
        return BlockOutcome(
            status="succeeded",
            model_id=model_id,
            seeds=list(seeds),
            results=[
                SeedResult(seed=s, sha=f"sha-{s}", image_path=Path(f"/tmp/{s}.png"), generate_s=1.0)
                for s in seeds
            ],
            wall_s=1.0,
        )

    def _score(*, metric: str, image_path: Path, prompt: str, env: object) -> ScoreOutcome:
        return ScoreOutcome(metric=metric, version="v", axis="a", value=gate_value)

    monkeypatch.setattr(exp, "run_worker_multiseed", _multiseed)
    monkeypatch.setattr(exp, "score_image", _score)
    return spy


def test_run_cell_refine_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_worker_and_scorer(monkeypatch, gate_value=0.9)
    cell = exp.Cell(arm="refine", prompt_id="id-0", category="two_object", seed=0)
    rec = exp.run_cell(
        cell, _task(Expectation(objects=["cat"])), _ctx(_StubCritic()), budget=3, tau=0.5
    )
    assert rec["status"] == "ok"
    assert rec["all_correct"] is True
    assert rec["generations_consumed"] == 1  # early stop on the 0.9 gate (>=0.8)
    assert rec["hpsv2"] == 0.9


def test_run_cell_bon_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    spy = _patch_multiseed_and_scorer(monkeypatch, gate_value=0.6)
    cell = exp.Cell(arm="bon", prompt_id="id-0", category="two_object", seed=0)
    rec = exp.run_cell(
        cell, _task(Expectation(objects=["cat"])), _ctx(_StubCritic()), budget=3, tau=0.5
    )
    assert rec["status"] == "ok"
    assert rec["generations_consumed"] == 3  # BoN always spends the budget
    # The whole sub-seed triplet is drawn in ONE worker load (the optimization).
    assert sum(spy["loads"]) == 1
    assert spy["seeds"] == [0, 1000, 2000]


def test_run_cell_bon_batched_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    """BoN keeps the max-gate image; batching preserves the per-seed selection."""
    _patch_multiseed_and_scorer(monkeypatch)
    # distinct gate scores by image path so the argmax is unambiguous
    by_path = {"/tmp/0.png": 0.4, "/tmp/1000.png": 0.9, "/tmp/2000.png": 0.6}

    def _score(*, metric: str, image_path: Path, prompt: str, env: object) -> ScoreOutcome:
        return ScoreOutcome(metric=metric, version="v", axis="a", value=by_path[str(image_path)])

    monkeypatch.setattr(exp, "score_image", _score)
    cell = exp.Cell(arm="bon", prompt_id="id-0", category="two_object", seed=0)
    rec = exp.run_cell(
        cell, _task(Expectation(objects=["cat"])), _ctx(_StubCritic()), budget=3, tau=0.5
    )
    assert rec["status"] == "ok"
    assert rec["gate_score"] == pytest.approx(0.9)  # seed 1000's image won


def test_run_cell_bon_block_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed block fails the whole cell, as the old per-seed loop did."""

    def _bad_block(*, prompt: str, model_id: str, seeds: list[int], **_kw: object) -> BlockOutcome:
        return BlockOutcome(
            status="failed",
            model_id=model_id,
            seeds=list(seeds),
            results=[SeedResult(seed=s, error="OOM") for s in seeds],
            error="OOM",
        )

    monkeypatch.setattr(exp, "run_worker_multiseed", _bad_block)
    cell = exp.Cell(arm="bon", prompt_id="id-0", category="two_object", seed=0)
    rec = exp.run_cell(
        cell, _task(Expectation(objects=["cat"])), _ctx(_StubCritic()), budget=3, tau=0.5
    )
    assert rec["status"] == "failed"
    assert "OOM" in rec["error"]


def test_run_cell_worker_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def _bad_worker(**_kw: object) -> GenOutcome:
        return GenOutcome(status="failed", model_id="sdxl-base", seed=0, error="OOM")

    monkeypatch.setattr(exp, "run_worker", _bad_worker)
    cell = exp.Cell(arm="refine", prompt_id="id-0", category="two_object", seed=0)
    rec = exp.run_cell(
        cell, _task(Expectation(objects=["cat"])), _ctx(_StubCritic()), budget=3, tau=0.5
    )
    assert rec["status"] == "failed"
    assert "OOM" in rec["error"]


# --- aggregation -----------------------------------------------------------


def test_aggregate_paired_delta() -> None:
    records = []
    # refine all-correct on every seed; bon never → delta = +1.0
    for arm, ac in (("refine", True), ("bon", False)):
        for seed in range(8):
            records.append(
                {
                    "arm": arm,
                    "task_slug": "id-0",
                    "category": "two_object",
                    "seed": seed,
                    "status": "ok",
                    "all_correct": ac,
                    "generations_consumed": 1 if arm == "refine" else 3,
                    "hpsv2": 0.5,
                }
            )
    summary = exp._aggregate(records, n_boot=200, seed=1)
    assert summary["arms"]["refine"]["all_correct_rate"] == pytest.approx(1.0)
    assert summary["arms"]["bon"]["all_correct_rate"] == pytest.approx(0.0)
    assert summary["all_correct_delta"]["point"] == pytest.approx(1.0)
    assert summary["arms"]["refine"]["mean_generations"] == pytest.approx(1.0)
    # equal hpsv2 → guard holds
    assert summary["reward_hacking_guard"]["guard_ok"] is True
