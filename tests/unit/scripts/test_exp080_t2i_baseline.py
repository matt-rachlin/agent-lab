"""Unit tests for the EXP-080 T2I baseline driver — CPU-only, no GPU/subprocess.

Loads ``scripts/exp080_t2i_baseline.py`` directly and exercises the pure logic:
config→arm parsing, the cell matrix, the seed-BLOCK grouping (and its
matrix-equivalence invariant), the ok/failed block paths (generation + scoring
mocked), the batched-vs-load-excluded timing attribution, and the per-model
aggregation.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

_SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"


def _load() -> ModuleType:
    sys.path.insert(0, str(_SCRIPTS))
    spec = importlib.util.spec_from_file_location(
        "exp080_t2i_baseline", _SCRIPTS / "exp080_t2i_baseline.py"
    )
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["exp080_t2i_baseline"] = mod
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
    values: dict[str, float] | None = None,
    *,
    fail_metrics: tuple[str, ...] = (),
    calls: list[tuple[str, tuple[str, ...]]] | None = None,
) -> Any:
    """A ``score_block`` stub: one call per (metric, block), scores every item by id.

    ``calls`` (when given) records ``(metric, item_ids)`` per invocation, which is how
    the tests prove the batching actually collapsed the process count.
    """
    vals = values or {"vqascore": 0.7, "hpsv2": 0.3}

    def _score(*, metric: str, items: list[ScoreItem], env: object, **_kw: object) -> BlockScores:
        if calls is not None:
            calls.append((metric, tuple(it.id for it in items)))
        if metric in fail_metrics:
            raise exp.ScorerError(f"{metric} backbone missing")
        return BlockScores(
            scores={
                it.id: ScoreOutcome(
                    metric=metric, version="v", axis="a", value=vals.get(metric, 0.1)
                )
                for it in items
            }
        )

    return _score


def _task(prompt: str = "a photo of a red bicycle") -> DiffusionPromptTask:
    return DiffusionPromptTask(
        suite="lab-internal-100-v1",
        prompt_id="single_object-deadbeef",
        category=DiffCategory.SINGLE_OBJECT,
        prompt=prompt,
        expect=Expectation(objects=["bicycle"]),
    )


# --- config + matrix -------------------------------------------------------


def test_parse_models_str_and_mapping() -> None:
    arms = exp.parse_models({"models": ["z-image-turbo", {"id": "sdxl-base", "steps": 25}]})
    assert [a.model_id for a in arms] == ["z-image-turbo", "sdxl-base"]
    assert arms[0].steps is None
    assert arms[1].steps == 25


def test_parse_models_empty_raises() -> None:
    with pytest.raises(ValueError, match="empty"):
        exp.parse_models({"models": []})


def test_build_cells_matrix_size() -> None:
    arms = exp.parse_models({"models": ["m1", "m2"]})
    tasks = [_task(f"p{i}") for i in range(3)]
    # give the 3 tasks distinct ids
    tasks = [t.model_copy(update={"prompt_id": f"id-{i}"}) for i, t in enumerate(tasks)]
    cells = exp.build_cells(arms, tasks, [0, 1, 2, 3])
    assert len(cells) == 2 * 3 * 4
    assert {c.model_id for c in cells} == {"m1", "m2"}


# --- seed batching: the matrix must survive it -----------------------------


def _matrix(arms_n: int = 4, prompts_n: int = 5, seeds_n: int = 8) -> list[Any]:
    arms = exp.parse_models({"models": [f"m{i}" for i in range(arms_n)]})
    tasks = [_task(f"p{i}").model_copy(update={"prompt_id": f"id-{i}"}) for i in range(prompts_n)]
    return exp.build_cells(arms, tasks, list(range(seeds_n)))


@pytest.mark.parametrize("k", [None, 1, 2, 3, 4, 8, 16])
def test_batched_matrix_equals_unbatched_matrix(k: int | None) -> None:
    """THE invariant: batching is execution-only — it cannot change what is recorded.

    Flattening the blocks back to cells must reproduce the unbatched matrix exactly:
    same (model, prompt, seed) tuples, same count, same order — at every batch size,
    including k=1 (degenerate: one block per cell) and k > the seed count.
    """
    cells = _matrix()
    blocks = exp.build_blocks(cells, k)
    flat = [c for b in blocks for c in b.cells]
    assert flat == cells
    assert len(flat) == len(cells)
    assert [(c.model_id, c.prompt_id, c.seed) for c in flat] == [
        (c.model_id, c.prompt_id, c.seed) for c in cells
    ]
    # No cell is claimed by two blocks.
    assert len({(c.model_id, c.prompt_id, c.seed) for c in flat}) == len(cells)


def test_build_blocks_default_batches_whole_arm() -> None:
    cells = _matrix(arms_n=4, prompts_n=5, seeds_n=8)
    blocks = exp.build_blocks(cells, None)
    # One block per (model, prompt) — 8 seeds each => 8x fewer model loads.
    assert len(blocks) == 4 * 5
    assert all(len(b.seeds) == 8 for b in blocks)
    assert blocks[0].seeds == (0, 1, 2, 3, 4, 5, 6, 7)


def test_build_blocks_chunks_and_never_mixes_prompts_or_models() -> None:
    cells = _matrix(arms_n=2, prompts_n=2, seeds_n=8)
    blocks = exp.build_blocks(cells, 3)
    # 8 seeds at chunk 3 => (3, 3, 2) per (model, prompt) group, 4 groups.
    assert [len(b.seeds) for b in blocks] == [3, 3, 2] * 4
    for b in blocks:
        assert len({(c.model_id, c.prompt_id) for c in b.cells}) == 1


def test_build_blocks_rejects_bad_batch_size() -> None:
    with pytest.raises(ValueError, match=">= 1"):
        exp.build_blocks(_matrix(), 0)


def test_full_pre_reg_matrix_is_3200_cells_at_400_blocks() -> None:
    """EXP-080's pre-reg: 4 models x 100 prompts x 8 seeds = 3200 cells, unchanged."""
    cells = _matrix(arms_n=4, prompts_n=100, seeds_n=8)
    assert len(cells) == 3200
    blocks = exp.build_blocks(cells, None)
    assert len(blocks) == 400  # 3200 images / 8 seeds per model load
    assert sum(len(b.seeds) for b in blocks) == 3200


# --- block execution -------------------------------------------------------


def _block(seeds: tuple[int, ...] = (0, 1)) -> Any:
    return exp.Block(model_id="m", steps=8, prompt_id="id-0", category="single_object", seeds=seeds)


def _stub_gen(
    ok: bool = True,
    *,
    seeds: tuple[int, ...] = (0, 1),
    wall_s: float = 1.5,
    per_seed_s: float | None = None,
) -> Any:
    def _gen(**_kw: object) -> BlockOutcome:
        if not ok:
            return BlockOutcome(
                status="failed",
                model_id="m",
                seeds=list(seeds),
                results=[SeedResult(seed=s, error="boom") for s in seeds],
                wall_s=wall_s,
                peak_vram_mb=9000,
                error="boom",
            )
        return BlockOutcome(
            status="succeeded",
            model_id="m",
            seeds=list(seeds),
            results=[
                SeedResult(
                    seed=s,
                    sha=f"sha{s}",
                    image_path=Path(f"/tmp/x{s}.png"),
                    generate_s=per_seed_s,
                )
                for s in seeds
            ],
            wall_s=wall_s,
            peak_vram_mb=9000,
        )

    return _gen


def _run(
    gen: Any,
    block: Any = None,
    *,
    metrics: tuple[str, ...] = ("vqascore", "hpsv2"),
    **kw: Any,
) -> list[dict[str, Any]]:
    return exp._run_block(
        block or _block(),
        _task(),
        width=1024,
        height=1024,
        gpu_wait_sec=1.0,
        gen_fn=gen,
        env={},
        metrics=metrics,
        persist_scores=False,
        **kw,
    )


def test_run_block_ok_scores_primary_for_every_seed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(exp, "score_block", _stub_score_block())
    recs = _run(_stub_gen(True))
    assert len(recs) == 2  # one record per seed in the block
    assert [r["seed"] for r in recs] == [0, 1]
    for rec in recs:
        assert rec["status"] == "ok"
        assert rec["verified"] is True
        assert rec["scores"]["vqascore"] == 0.7
        assert rec["aligned"] is True  # vqascore >= 0.5
        assert rec["peak_vram_mb"] == 9000
        assert rec["peak_vram_scope"] == "block"
    # each seed keeps its OWN artifact — batching must not cross-attribute images
    assert [r["sha"] for r in recs] == ["sha0", "sha1"]


def test_run_block_failed_block_records_all_n_seeds_as_failed() -> None:
    """A failed block must not swallow cells — all N come back as failed records."""
    seeds = (0, 1, 2, 3, 4, 5, 6, 7)
    recs = _run(_stub_gen(False, seeds=seeds), block=_block(seeds))
    assert len(recs) == len(seeds)
    assert [r["seed"] for r in recs] == list(seeds)
    for rec in recs:
        assert rec["status"] == "failed"
        assert rec["verified"] is False
        assert "boom" in rec["error"]


def test_run_block_partial_seed_failure_fails_only_that_cell(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A seed with no artifact fails alone; its block-mates still score."""
    monkeypatch.setattr(exp, "score_block", _stub_score_block({"vqascore": 0.7, "hpsv2": 0.7}))

    def _gen(**_kw: object) -> BlockOutcome:
        return BlockOutcome(
            status="succeeded",
            model_id="m",
            seeds=[0, 1],
            results=[
                SeedResult(seed=0, sha="sha0", image_path=Path("/tmp/x0.png")),
                SeedResult(seed=1, error="worker returned no artifact for this seed"),
            ],
            wall_s=2.0,
        )

    recs = _run(_gen)
    assert [r["status"] for r in recs] == ["ok", "failed"]
    assert "no artifact" in recs[1]["error"]


def test_run_block_missing_primary_is_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    # The stub raises the EXACT class the driver catches (`exp.ScorerError`). A bare
    # `from _diffusion_sweep import ScorerError` here can resolve to a different class
    # object than the driver captured — each test module's _load() re-executes the
    # sibling into sys.modules, so the last loader wins and `except ScorerError` stops
    # matching.
    monkeypatch.setattr(
        exp, "score_block", _stub_score_block({"vqascore": 0.6}, fail_metrics=("hpsv2",))
    )
    recs = _run(_stub_gen(True))
    for rec in recs:
        assert rec["status"] == "failed"
        assert "hpsv2" in rec["score_errors"]


# --- score batching: one process per (metric, block), cells unchanged -------


def test_score_block_called_once_per_metric_for_whole_block(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """THE scoring invariant: 5 metrics x 8 seeds = 5 scorer processes, not 40.

    Each call must carry every seed in the block, so each backbone loads ONCE per block
    instead of once per image.
    """
    calls: list[tuple[str, tuple[str, ...]]] = []
    monkeypatch.setattr(exp, "score_block", _stub_score_block(calls=calls))
    seeds = (0, 1, 2, 3, 4, 5, 6, 7)
    metrics = ("vqascore", "hpsv2", "imagereward", "pickscore", "aesthetic_v2_5")
    recs = _run(_stub_gen(True, seeds=seeds), block=_block(seeds), metrics=metrics)
    assert len(recs) == 8
    assert len(calls) == len(metrics)  # ONE process per metric — not one per image
    assert [m for m, _ in calls] == list(metrics)
    for _metric, ids in calls:
        assert ids == tuple(str(s) for s in seeds)  # the WHOLE block, one load


def test_scoring_wall_clock_is_recorded_per_block(monkeypatch: pytest.MonkeyPatch) -> None:
    """Scoring's cost is recorded, not inferred by subtracting generation from the total.

    Scoring was HALF of EXP-080's measured wall-clock before batching; a run must be able
    to report that cost directly.
    """

    def _timed(*, metric: str, items: list[ScoreItem], env: object, **_kw: object) -> BlockScores:
        return BlockScores(
            scores={
                it.id: ScoreOutcome(metric=metric, version="v", axis="a", value=0.7) for it in items
            },
            wall_s=3.0,
        )

    monkeypatch.setattr(exp, "score_block", _timed)
    seeds = (0, 1, 2, 3)
    recs = _run(_stub_gen(True, seeds=seeds), block=_block(seeds))
    for rec in recs:
        assert rec["block_score_wall_s"] == pytest.approx(6.0)  # 2 metrics x 3.0s
        assert rec["score_s_per_image"] == pytest.approx(1.5)  # 6.0 / 4 seeds


def test_metric_batch_failure_records_all_cells_as_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A dead metric-batch process degrades to N failed cells — it never drops them.

    The batch is the unit of EXECUTION; the cell stays the unit of RECORD. A scorer
    process that dies must cost the block's cells their scores, not their existence.
    """
    seeds = (0, 1, 2, 3, 4, 5, 6, 7)
    monkeypatch.setattr(exp, "score_block", _stub_score_block(fail_metrics=("vqascore", "hpsv2")))
    recs = _run(_stub_gen(True, seeds=seeds), block=_block(seeds))
    assert len(recs) == len(seeds)  # all N cells still recorded
    assert [r["seed"] for r in recs] == list(seeds)
    for rec in recs:
        assert rec["status"] == "failed"
        assert rec["verified"] is False
        # The per-cell error names the metric AND survives from the batch failure.
        assert "vqascore" in rec["score_errors"]
        assert "backbone missing" in rec["score_errors"]["vqascore"]


def test_one_metric_batch_failure_leaves_other_metrics_scored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One metric's process dying must not cost the block its OTHER metrics."""
    monkeypatch.setattr(
        exp,
        "score_block",
        _stub_score_block({"vqascore": 0.7, "pickscore": 0.4}, fail_metrics=("hpsv2",)),
    )
    recs = _run(_stub_gen(True), metrics=("vqascore", "hpsv2", "pickscore"))
    for rec in recs:
        assert rec["scores"]["vqascore"] == 0.7  # unaffected by hpsv2's failure
        assert rec["scores"]["pickscore"] == 0.4
        assert "hpsv2" in rec["score_errors"]


def test_batched_cell_values_equal_per_image_values(monkeypatch: pytest.MonkeyPatch) -> None:
    """Batched scoring must record EXACTLY what per-image scoring would have.

    The reference arm mimics the old path (one scorer call per (image, metric), scores
    keyed off the image path); the batched arm gets the same values through the id
    round-trip. Every recorded field must match — batching is execution-only.
    """

    # A per-(image, metric) score function: the old contract, keyed by image path.
    def _per_image(metric: str, image_path: Path) -> float:
        return {"vqascore": 0.9, "hpsv2": 0.2}[metric] + 0.01 * int(image_path.stem[-1])

    seeds = (0, 1, 2, 3)

    # Batched arm: score_block returns the SAME per-image values, keyed by seed id.
    def _batched(*, metric: str, items: list[ScoreItem], env: object, **_kw: object) -> BlockScores:
        return BlockScores(
            scores={
                it.id: ScoreOutcome(
                    metric=metric,
                    version="v",
                    axis="a",
                    value=_per_image(metric, it.image_path),
                )
                for it in items
            }
        )

    monkeypatch.setattr(exp, "score_block", _batched)
    recs = _run(_stub_gen(True, seeds=seeds), block=_block(seeds))

    # Reference: what the per-image path would have recorded for each cell.
    expected = [
        {m: _per_image(m, Path(f"/tmp/x{s}.png")) for m in ("vqascore", "hpsv2")} for s in seeds
    ]
    assert [r["scores"] for r in recs] == expected
    # Each seed keeps its OWN image's score — no cross-attribution through the batch.
    assert [r["scores"]["vqascore"] for r in recs] == [0.9, 0.91, 0.92, 0.93]
    assert all(r["status"] == "ok" and r["verified"] for r in recs)
    assert [r["sha"] for r in recs] == [f"sha{s}" for s in seeds]


# --- per-seed timing attribution -------------------------------------------


def test_run_block_attributes_batched_and_load_excluded_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """s_per_image = block wall / N; s_per_image_generate = the load-excluded time.

    The gap between them IS the amortized model load — the whole reason batching wins.
    """
    monkeypatch.setattr(exp, "score_block", _stub_score_block({"vqascore": 0.7, "hpsv2": 0.7}))
    seeds = (0, 1, 2, 3, 4, 5, 6, 7)
    # 8 seeds, 160s block wall, 12s of actual sampling each → 64s of load amortized.
    recs = _run(_stub_gen(True, seeds=seeds, wall_s=160.0, per_seed_s=12.0), block=_block(seeds))
    assert len(recs) == 8
    for rec in recs:
        assert rec["s_per_image"] == pytest.approx(20.0)  # 160 / 8
        assert rec["s_per_image_batched"] == pytest.approx(20.0)
        assert rec["s_per_image_generate"] == pytest.approx(12.0)
        assert rec["block_wall_s"] == pytest.approx(160.0)
        assert rec["block_n_seeds"] == 8
    # Same block at 1 seed would have paid the whole 160s for one image.
    single = _run(_stub_gen(True, seeds=(0,), wall_s=76.0, per_seed_s=12.0), block=_block((0,)))
    assert single[0]["s_per_image"] == pytest.approx(76.0)
    assert single[0]["s_per_image_generate"] == pytest.approx(12.0)


def test_run_block_omits_generate_time_when_worker_reports_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An older worker reports no per-seed timing → the key is absent, not faked."""
    monkeypatch.setattr(exp, "score_block", _stub_score_block({"vqascore": 0.7, "hpsv2": 0.7}))
    recs = _run(_stub_gen(True, per_seed_s=None))
    for rec in recs:
        assert "s_per_image_generate" not in rec
        assert rec["s_per_image"] == pytest.approx(0.75)  # 1.5 / 2


# --- aggregation -----------------------------------------------------------


def test_aggregate_per_model() -> None:
    records = []
    for seed in range(8):
        records.append(
            {
                "model": "z-image-turbo",
                "task_slug": "id-0",
                "category": "single_object",
                "seed": seed,
                "status": "ok",
                "aligned": True,
                "s_per_image": 2.0,
                "peak_vram_mb": 9000,
                "scores": {"vqascore": 0.8, "hpsv2": 0.4},
            }
        )
    records.append({"model": "z-image-turbo", "task_slug": "id-1", "status": "failed", "seed": 0})
    summary = exp._aggregate(records, n_boot=100, seed=1)
    m = summary["models"]["z-image-turbo"]
    assert m["n_scored"] == 8
    assert m["n_failed"] == 1
    assert m["metrics"]["vqascore"]["point"] == pytest.approx(0.8)
    assert m["s_per_image"]["point"] == pytest.approx(2.0)
    assert m["peak_vram_mb_max"] == 9000
    assert m["aligned_pass_k"]["8"] == pytest.approx(1.0)
