"""Unit tests for the EXP-082 metric-reliability driver — CPU-only, no GPU.

Exercises the pure analysis: model parsing (exactly 2), the cell matrix, the variance
decomposition + single-seed false-order rate, the CI-width-vs-N bootstrap, the CMMD
subsample stability (on synthetic numpy embeddings), and a mocked generation cell.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
import pytest

_SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"


def _load() -> ModuleType:
    sys.path.insert(0, str(_SCRIPTS))
    spec = importlib.util.spec_from_file_location(
        "exp082_metric_reliability", _SCRIPTS / "exp082_metric_reliability.py"
    )
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["exp082_metric_reliability"] = mod
    spec.loader.exec_module(mod)
    return mod


exp = _load()
from _diffusion_sweep import (  # type: ignore[import-not-found]  # noqa: E402  # pyright: ignore[reportMissingImports]
    BlockOutcome,
    BlockScores,
    ScoreItem,
    ScoreOutcome,
    SeedResult,
)

from lab.tasks.diffusion import DiffCategory, DiffusionPromptTask, Expectation  # noqa: E402


def _stub_score_block(
    value: float = 0.5,
    *,
    fail_metrics: tuple[str, ...] = (),
    calls: list[tuple[str, tuple[str, ...]]] | None = None,
) -> Any:
    """A ``score_block`` stub: one call per (metric, block), scoring every item by id."""

    def _score(*, metric: str, items: list[ScoreItem], env: object, **_kw: object) -> BlockScores:
        if calls is not None:
            calls.append((metric, tuple(it.id for it in items)))
        if metric in fail_metrics:
            raise exp.ScorerError(f"{metric} backbone missing")
        return BlockScores(
            scores={
                it.id: ScoreOutcome(metric=metric, version="v", axis="ax", value=value)
                for it in items
            }
        )

    return _score


def _task(pid: str) -> DiffusionPromptTask:
    return DiffusionPromptTask(
        suite="lab-internal-100-v1",
        prompt_id=pid,
        category=DiffCategory.SINGLE_OBJECT,
        prompt=f"prompt {pid}",
        expect=Expectation(objects=["bicycle"]),
    )


# --- parsing + matrix ------------------------------------------------------


def test_parse_models_requires_two() -> None:
    m = exp.parse_models({"models": [{"id": "a", "steps": 8}, "b"]})
    assert m == [("a", 8), ("b", None)]
    with pytest.raises(ValueError, match="exactly 2"):
        exp.parse_models({"models": ["only-one"]})


def test_build_cells_matrix() -> None:
    tasks = [_task(f"id-{i}") for i in range(3)]
    cells = exp.build_cells([("a", 8), ("b", None)], tasks, list(range(16)))
    assert len(cells) == 2 * 3 * 16


# --- seed batching: the matrix must survive it -----------------------------


@pytest.mark.parametrize("k", [None, 1, 2, 4, 8, 16, 32])
def test_batched_matrix_equals_unbatched_matrix(k: int | None) -> None:
    """Batching is execution-only: flattened blocks reproduce the matrix exactly."""
    tasks = [_task(f"id-{i}") for i in range(5)]
    cells = exp.build_cells([("a", 8), ("b", None)], tasks, list(range(16)))
    flat = [c for b in exp.build_blocks(cells, k) for c in b.cells]
    assert flat == cells
    assert [(c.model_id, c.prompt_id, c.seed) for c in flat] == [
        (c.model_id, c.prompt_id, c.seed) for c in cells
    ]


def test_full_pre_reg_matrix_is_3200_cells_at_200_blocks() -> None:
    """EXP-082's pre-reg: 2 models x 100 prompts x 16 seeds = 3200 cells, unchanged.

    The 16-seed depth is the deepest group in the campaign — 16 images per model load.
    """
    tasks = [_task(f"id-{i}") for i in range(100)]
    cells = exp.build_cells([("a", 8), ("b", None)], tasks, list(range(16)))
    assert len(cells) == 3200
    blocks = exp.build_blocks(cells, None)
    assert len(blocks) == 200  # 3200 / 16
    assert all(len(b.seeds) == 16 for b in blocks)
    assert sum(len(b.seeds) for b in blocks) == 3200


def test_build_blocks_rejects_bad_batch_size() -> None:
    tasks = [_task("id-0")]
    cells = exp.build_cells([("a", 8), ("b", None)], tasks, [0, 1])
    with pytest.raises(ValueError, match=">= 1"):
        exp.build_blocks(cells, 0)


# --- variance decomposition ------------------------------------------------


def _scored_records(gap: float, seed_noise: float) -> list[dict[str, Any]]:
    """Synthetic: model A shifted by `gap` over B; seed jitter ~ seed_noise."""
    rng = np.random.default_rng(0)
    records = []
    for model, base in (("A", gap), ("B", 0.0)):
        for p in range(5):
            for s in range(8):
                val = base + 0.1 * p + rng.normal(0.0, seed_noise)
                records.append(
                    {
                        "model": model,
                        "task_slug": f"p{p}",
                        "seed": s,
                        "status": "ok",
                        "scores": {"vqascore": float(val)},
                    }
                )
    return records


def test_variance_components_gap_dominates_when_noise_small() -> None:
    scored = exp._scores_by_model(_scored_records(gap=1.0, seed_noise=0.01), "vqascore")
    vc = exp.variance_components(scored)
    assert vc["model_gap"] == pytest.approx(1.0, abs=0.05)
    # tiny seed noise → sigma_seed well below the gap
    assert vc["sigma_seed"] < vc["model_gap"]
    assert vc["sigma_seed_ge_gap"] is False
    # ordering never flips with tiny noise
    assert vc["single_seed_false_order_rate"] == pytest.approx(0.0, abs=0.02)


def test_variance_components_noise_dominates_flips_order() -> None:
    scored = exp._scores_by_model(_scored_records(gap=0.02, seed_noise=1.0), "vqascore")
    vc = exp.variance_components(scored)
    assert vc["sigma_seed"] >= vc["model_gap"]
    assert vc["sigma_seed_ge_gap"] is True
    assert vc["single_seed_false_order_rate"] > 0.1  # a single seed frequently flips


# --- CI-width-vs-N ---------------------------------------------------------


def test_ci_width_vs_n_narrows_with_n() -> None:
    scored = exp._scores_by_model(_scored_records(gap=0.5, seed_noise=0.5), "vqascore")
    ci = exp.ci_width_vs_n(scored, ns=(1, 4, 16), n_boot=300, seed=1)
    w1 = ci["curve"]["1"]["width"]
    w16 = ci["curve"]["16"]["width"]
    assert w16 < w1  # more seeds → tighter model-gap CI


# --- CMMD subsample stability ----------------------------------------------


def test_cmmd_stability_high_tau_for_separated_sets() -> None:
    rng = np.random.default_rng(1)
    ref = rng.normal(0.0, 1.0, size=(200, 8))
    a = rng.normal(0.1, 1.0, size=(200, 8))  # close to ref → lower CMMD
    b = rng.normal(3.0, 1.0, size=(200, 8))  # far from ref → higher CMMD
    stab = exp.cmmd_stability(a, b, ref, n=100, n_boot=100, seed=2)
    assert stab["sign_concordance_tau"] == pytest.approx(1.0)  # ordering never flips
    assert stab["cmmd_cv"] is not None
    assert stab["tau_ge_0_90"] is True


# --- block execution -------------------------------------------------------


def _block(seeds: tuple[int, ...]) -> Any:
    return exp.Block(model_id="a", steps=8, prompt_id="id-0", category="single_object", seeds=seeds)


def _run(gen: Any, seeds: tuple[int, ...]) -> list[dict[str, Any]]:
    return exp._run_block(
        _block(seeds),
        _task("id-0"),
        width=1024,
        height=1024,
        gpu_wait_sec=1.0,
        gen_fn=gen,
        env={},
        persist_scores=False,
    )


def test_run_block_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    def _gen(**_kw: object) -> BlockOutcome:
        return BlockOutcome(
            status="succeeded",
            model_id="a",
            seeds=[0, 1],
            results=[
                SeedResult(seed=s, sha=f"sha{s}", image_path=Path(f"/tmp/x{s}.png"), generate_s=4.0)
                for s in (0, 1)
            ],
            wall_s=20.0,
        )

    monkeypatch.setattr(exp, "score_block", _stub_score_block())
    recs = _run(_gen, (0, 1))
    assert len(recs) == 2
    assert [r["sha"] for r in recs] == ["sha0", "sha1"]
    for rec in recs:
        assert rec["status"] == "ok"
        assert rec["scores"]["vqascore"] == 0.5
        assert rec["s_per_image"] == pytest.approx(10.0)  # 20 / 2 seeds
        assert rec["s_per_image_generate"] == pytest.approx(4.0)  # load-excluded
        assert rec["peak_vram_scope"] == "block"


def test_score_block_called_once_per_metric_for_a_16_seed_block(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """EXP-082's 16-seed block: 2 scorer processes for 16 images, not 32."""
    seeds = tuple(range(16))
    calls: list[tuple[str, tuple[str, ...]]] = []
    monkeypatch.setattr(exp, "score_block", _stub_score_block(calls=calls))

    def _gen(**_kw: object) -> BlockOutcome:
        return BlockOutcome(
            status="succeeded",
            model_id="a",
            seeds=list(seeds),
            results=[
                SeedResult(seed=s, sha=f"sha{s}", image_path=Path(f"/tmp/x{s}.png")) for s in seeds
            ],
            wall_s=200.0,
        )

    recs = _run(_gen, seeds)
    assert len(recs) == 16
    assert len(calls) == 2  # vqascore + hpsv2 — ONE process each for the whole block
    for _metric, ids in calls:
        assert ids == tuple(str(s) for s in seeds)


def test_metric_batch_failure_records_all_16_cells_as_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A dead scorer-batch process costs the block's scores, never its cells."""
    seeds = tuple(range(16))
    monkeypatch.setattr(exp, "score_block", _stub_score_block(fail_metrics=("vqascore", "hpsv2")))

    def _gen(**_kw: object) -> BlockOutcome:
        return BlockOutcome(
            status="succeeded",
            model_id="a",
            seeds=list(seeds),
            results=[
                SeedResult(seed=s, sha=f"sha{s}", image_path=Path(f"/tmp/x{s}.png")) for s in seeds
            ],
            wall_s=200.0,
        )

    recs = _run(_gen, seeds)
    assert len(recs) == 16  # every cell still recorded
    assert [r["seed"] for r in recs] == list(seeds)
    for rec in recs:
        assert rec["status"] == "failed"
        assert "backbone missing" in rec["score_errors"]["vqascore"]


def test_run_block_failed_block_records_all_16_seeds() -> None:
    """A failed 16-seed block records 16 failed cells — no silent cell loss."""
    seeds = tuple(range(16))

    def _gen(**_kw: object) -> BlockOutcome:
        return BlockOutcome(
            status="failed",
            model_id="a",
            seeds=list(seeds),
            results=[SeedResult(seed=s, error="worker timeout") for s in seeds],
            wall_s=9000.0,
            error="worker timeout",
        )

    recs = _run(_gen, seeds)
    assert len(recs) == 16
    assert [r["seed"] for r in recs] == list(seeds)
    assert all(r["status"] == "failed" for r in recs)
    assert all("timeout" in r["error"] for r in recs)


def test_analyze_assembles_metrics() -> None:
    records = _scored_records(gap=0.5, seed_noise=0.2)
    # add hpsv2 to each record so both metrics analyze
    for r in records:
        r["scores"]["hpsv2"] = r["scores"]["vqascore"] * 0.5
    summary = exp.analyze(records, ["A", "B"], n_boot=100, seed=1, cmmd=None)
    assert "vqascore" in summary["metrics"]
    assert "hpsv2" in summary["metrics"]
    assert summary["metrics"]["vqascore"]["variance_components"]["model_gap"] is not None
