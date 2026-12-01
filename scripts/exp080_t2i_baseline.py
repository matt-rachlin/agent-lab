#!/usr/bin/env python3
"""EXP-080 — local text-to-image baseline: quality x latency x VRAM (plan EXP-D1).

Measures the four adopt-now local T2I families that fit the RTX 3080 Ti (12 GB) at
1024² — **Z-Image-Turbo**, **SDXL-base**, **FLUX.1-dev-INT4**, **Sana-Sprint 1.6B** —
on the ``lab-internal-100-v1`` suite, producing the lab's first *measured* on-box
s/image + peak-VRAM table and testing whether Z-Image-Turbo Pareto-dominates the
field (H1) at a quality floor (H2), with a real latency tiering (H3) and a card fit
(H4). Each model runs at its FROZEN scheduler+step config (not swept — EXP-D5 owns
that); the frozen config is pinned in the sweep YAML.

Cells = model x prompt x seed — 4 models x 100 prompts x 8 seeds = 3,200 cells, exactly
as pre-registered. The driver spawns ONE generation worker (ADR-076 rule 4) under
``.venv-diffusion`` per **BLOCK** = (model, prompt) x all its seeds, then scores the
block's images on the two-axis suite (``vqascore`` alignment + ``hpsv2`` preference,
plus secondary preference readouts) via ONE scorer subprocess **per (metric, block)**.
No LLM judge anywhere; grading is by the learned diffusion scorers.

**Score batching is an EXECUTION detail too** (2026-07-15). Scoring used to spawn one
process per (image, metric), so each image cold-loaded all 5 scorer backbones: measured
in the smoke, scoring was 430 s of an 860 s run (~36 s/image) — half the sweep. Batching
by (metric, block) loads each backbone once per block: 5 loads per 32 images at an
8-seed block, not 160. Scores are re-attributed to cells by seed id, so every recorded
metric value and ``gen_scores`` row is identical — only the process count changed. VRAM
is unchanged (one scorer process at a time → ONE resident backbone; ADR-076-compatible).

**Seed batching is an EXECUTION detail, not a design change** (2026-07-15). A cold model
load dominates a 1024² image (measured one-seed-per-process: 73.7 s/img z-image-turbo,
20.1 sdxl-base, 18.7 sana-sprint-1.6b → 27-66 h of card time for the full matrix). The
worker already accepts a seed LIST and loops it inside ONE lease + ONE load, so a block
pays the load once and amortizes it over N seeds. The cell matrix, N, the seeds used and
every recorded metric are byte-identical to the pre-reg's design; only the number of
processes changed. ``--seeds-per-batch`` (default: all seeds in the arm) tunes it.

**s/image attribution — read this before citing the headline.** The pre-reg reports
wall-clock s/image as a headline metric (H3 latency tiering). Under batching a block's
wall-clock contains ONE load amortized over N seeds, so the driver records BOTH, per
cell, and neither is hidden:

* ``s_per_image`` / ``s_per_image_batched`` — block wall / N. **This is the pre-reg's
  headline**: it is what the sweep actually costs per image at N-seed batching, and it
  is the honest number for "generate a batch of N images". It is NOT comparable to the
  pre-batch one-image-per-process figures, which each carried a full cold load.
* ``s_per_image_generate`` — the worker-reported, load-EXCLUDED sampling time for that
  specific seed. This is the marginal cost of one more image on a warm model.

``peak_vram_mb`` is **block-level** (``peak_vram_scope="block"``): the sampler polls the
whole subprocess, so every seed in a block shares the block's peak. That is the right
reading for H4 (card fit) — the peak is a property of the model+resolution, not a seed.

Blocks run SERIALLY (each worker acquires the ``gpu_lease``; the diffusion tenant
yields). A worker failure records ALL of that block's seeds as ``failed`` cells and the
sweep continues (graceful-skip invariant — a failed block never silently loses cells); a
scorer failure fails just its cell. The whole sweep is wrapped in ``ExpRun``, which owns
the persistence (incremental trace + checkpoint + MLflow) AND the labjobs card (ADR-077:
one card per run — never hand-wire a second ``Job``) — enforced by the dispatch-gate lints.

Dispatched detached under ``.venv-diffusion`` (torch/diffusers; never ``.venv`` /
lab-dispatch, which hardcodes the torch-less venv):

    systemd-run --user -p MemoryMax=40G -p MemorySwapMax=0 --collect --unit exp080 \
      .venv-diffusion/bin/python scripts/exp080_t2i_baseline.py \
        --config conf/sweep/exp-080-t2i-baseline.yaml [--smoke] [--limit N] [--dry-run]
"""

from __future__ import annotations

import argparse
import itertools
import json

# Ensure the sibling helper is importable regardless of CWD.
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _diffusion_sweep import (  # type: ignore[import-not-found]  # sibling script module
    BlockOutcome,
    BlockScores,
    ScoreItem,
    ScorerError,
    cluster_mean_ci,
    load_sweep_config,
    mean_ci,
    pass_hat_k,
    prompt_hash,
    run_worker_multiseed,
    score_block,
    subprocess_env,
    write_gen_score,
)

from lab.platform.exp_persistence import ExpRun, completed_cell_keys
from lab.tasks.diffusion import INTERNAL_SUITE, DiffusionPromptTask, load_internal_100

REPO = Path(__file__).resolve().parents[1]
EXP_SLUG = "EXP-080-LOCAL-T2I-BASELINE"

#: Alignment axis (required), preference axis (required), then secondary readouts.
PRIMARY_METRICS = ("vqascore", "hpsv2")
SECONDARY_METRICS = ("imagereward", "pickscore", "aesthetic_v2_5")
#: H2 gate reads this — the vqascore judge id, recorded on every gen_scores row.
VQASCORE_JUDGE = "qwen2.5-vl-3b"


@dataclass(frozen=True)
class ModelArm:
    """One local model at its frozen decode surface (scheduler is family-fixed)."""

    model_id: str
    steps: int | None


@dataclass(frozen=True)
class Cell:
    """One unit of work: (model, prompt, seed)."""

    model_id: str
    steps: int | None
    prompt_id: str
    category: str
    seed: int


def parse_models(config: dict[str, Any]) -> list[ModelArm]:
    """The frozen per-model arms from the sweep YAML (pure — unit-testable)."""
    arms: list[ModelArm] = []
    for entry in config.get("models") or []:
        if isinstance(entry, str):
            arms.append(ModelArm(model_id=entry, steps=None))
            continue
        if not isinstance(entry, dict) or "id" not in entry:
            raise ValueError(f"each model must be a str or a mapping with `id`: {entry!r}")
        steps = entry.get("steps")
        arms.append(ModelArm(model_id=str(entry["id"]), steps=int(steps) if steps else None))
    if not arms:
        raise ValueError("config.models is empty")
    return arms


def build_cells(
    arms: list[ModelArm], tasks: list[DiffusionPromptTask], seeds: list[int]
) -> list[Cell]:
    """The full model x prompt x seed matrix (pure)."""
    cells: list[Cell] = []
    for arm in arms:
        for task in tasks:
            for seed in seeds:
                cells.append(
                    Cell(
                        model_id=arm.model_id,
                        steps=arm.steps,
                        prompt_id=task.prompt_id,
                        category=task.category.value,
                        seed=seed,
                    )
                )
    return cells


@dataclass(frozen=True)
class Block:
    """One worker invocation: (model, prompt) x N seeds — the unit of EXECUTION."""

    model_id: str
    steps: int | None
    prompt_id: str
    category: str
    seeds: tuple[int, ...]

    @property
    def cells(self) -> list[Cell]:
        """The cells this block is responsible for recording — the unit of RECORD."""
        return [
            Cell(
                model_id=self.model_id,
                steps=self.steps,
                prompt_id=self.prompt_id,
                category=self.category,
                seed=seed,
            )
            for seed in self.seeds
        ]


def build_blocks(cells: list[Cell], seeds_per_batch: int | None = None) -> list[Block]:
    """Group the cell matrix into worker blocks (pure) — matrix-preserving by design.

    Consecutive cells sharing (model, steps, prompt) collapse into one block of seeds,
    chunked at ``seeds_per_batch`` (``None`` → the whole group in one block). The
    invariant this exists to guarantee, pinned by a unit test:

        [c for b in build_blocks(cells, k) for c in b.cells] == cells

    for every ``k`` — same (model, prompt, seed) tuples, same count, same order. So
    batching cannot change what gets recorded, only how many processes produce it.
    """
    if seeds_per_batch is not None and seeds_per_batch < 1:
        raise ValueError(f"--seeds-per-batch must be >= 1, got {seeds_per_batch}")
    blocks: list[Block] = []
    keyfn = lambda c: (c.model_id, c.steps, c.prompt_id, c.category)  # noqa: E731
    for (model_id, steps, prompt_id, category), group in itertools.groupby(cells, key=keyfn):
        seeds = [c.seed for c in group]
        size = seeds_per_batch or len(seeds)
        for i in range(0, len(seeds), size):
            blocks.append(
                Block(
                    model_id=model_id,
                    steps=steps,
                    prompt_id=prompt_id,
                    category=category,
                    seeds=tuple(seeds[i : i + size]),
                )
            )
    return blocks


# --------------------------------------------------------------------------- #
# Block execution
# --------------------------------------------------------------------------- #

#: The generation callable seam (monkeypatched in unit tests). Mirrors
#: ``_diffusion_sweep.run_worker_multiseed``'s keyword contract.
GenerateFn = Callable[..., BlockOutcome]


def _run_block(
    block: Block,
    task: DiffusionPromptTask,
    *,
    width: int,
    height: int,
    gpu_wait_sec: float,
    gen_fn: GenerateFn,
    env: dict[str, str],
    metrics: tuple[str, ...],
    persist_scores: bool,
) -> list[dict[str, Any]]:
    """Generate a block in ONE worker, score each seed; return N records (never raises).

    Returns exactly ``len(block.seeds)`` trace records — one per (model, prompt, seed)
    cell — whether the block succeeded or failed. A failed block yields N ``failed``
    cells carrying the block's error (graceful skip, no silent cell loss).
    """
    gen: BlockOutcome = gen_fn(
        prompt=task.prompt,
        model_id=block.model_id,
        seeds=list(block.seeds),
        steps=block.steps,
        width=width,
        height=height,
        gpu_wait_sec=gpu_wait_sec,
        env=env,
    )
    ph = prompt_hash(task.prompt)
    block_scores = _score_block_images(gen, task, env=env, metrics=metrics)
    # Scoring was HALF this sweep's wall-clock before batching; record its cost per block
    # rather than leaving it to be inferred by subtracting generation from the total.
    score_wall = round(sum(bs.wall_s for bs in block_scores.values()), 3)
    return [
        _score_cell(
            cell,
            gen=gen,
            prompt_hash_=ph,
            block_scores=block_scores,
            metrics=metrics,
            persist_scores=persist_scores,
            block_score_wall_s=score_wall,
        )
        for cell in block.cells
    ]


def _score_block_images(
    gen: BlockOutcome,
    task: DiffusionPromptTask,
    *,
    env: dict[str, str],
    metrics: tuple[str, ...],
) -> dict[str, BlockScores]:
    """Score the block's images with ONE scorer process per metric → metric → verdicts.

    This is the scoring half of the batching story (see ``_diffusion_sweep.score_block``):
    5 metrics x a 8-seed block is 5 model loads instead of 40. Scores are re-attributed
    to cells by seed id, so the recorded per-cell values are identical to the old
    per-(image, metric) process.

    **Graceful degrade, no cell loss.** A metric whose batch process dies marks every
    image in the block as failed on THAT metric only — the cells are still recorded (as
    failed), and the block's other metrics still run. Never raises.
    """
    items = [
        ScoreItem(id=str(r.seed), image_path=r.image_path, prompt=task.prompt)
        for r in gen.results
        if r.ok and r.image_path is not None
    ]
    out: dict[str, BlockScores] = {}
    for metric in metrics:
        if not items:
            out[metric] = BlockScores()
            continue
        try:
            out[metric] = score_block(metric=metric, items=items, env=env)
        except (ScorerError, OSError, ValueError) as exc:
            msg = f"{type(exc).__name__}: {exc}"[:200]
            out[metric] = BlockScores(errors={it.id: msg for it in items})
    return out


def _score_cell(
    cell: Cell,
    *,
    gen: BlockOutcome,
    prompt_hash_: str,
    block_scores: dict[str, BlockScores],
    metrics: tuple[str, ...],
    persist_scores: bool,
    block_score_wall_s: float = 0.0,
) -> dict[str, Any]:
    """Assemble ONE seed's trace record from the block's generation + batched scores.

    Pure bookkeeping — the scoring subprocesses already ran, once per metric for the
    whole block (:func:`_score_block_images`); this only re-attributes ``block_scores``
    to this cell by seed id and applies the primary-axis rule.
    """
    base: dict[str, Any] = {
        "task_slug": cell.prompt_id,
        "category": cell.category,
        "seed": cell.seed,
        "model": cell.model_id,
        "steps": cell.steps,
    }
    # Timing attribution (see the module docstring). The headline `s_per_image` is the
    # amortized block cost; the load-excluded per-seed time rides alongside it.
    base["s_per_image"] = gen.s_per_image_batched
    base["s_per_image_batched"] = gen.s_per_image_batched
    base["block_wall_s"] = gen.wall_s
    base["block_n_seeds"] = gen.n_seeds
    # Peak VRAM is sampled across the whole block subprocess — a block-level number
    # recorded on every seed in the block, labelled as such rather than implied per-seed.
    base["peak_vram_mb"] = gen.peak_vram_mb
    base["peak_vram_scope"] = "block"
    # Block-level, like block_wall_s: ALL metrics' scorer processes for this block.
    base["block_score_wall_s"] = block_score_wall_s
    base["score_s_per_image"] = round(block_score_wall_s / (gen.n_seeds or 1), 3)

    seed_res = gen.by_seed(cell.seed)
    if seed_res is not None and seed_res.generate_s is not None:
        base["s_per_image_generate"] = seed_res.generate_s

    if not gen.ok or seed_res is None or not seed_res.ok:
        err = gen.error or (seed_res.error if seed_res is not None else None) or "generation failed"
        base.update(status="failed", verified=False, error=err)
        return base

    sha = seed_res.sha
    assert seed_res.image_path is not None
    scores: dict[str, float] = {}
    score_errors: dict[str, str] = {}
    for metric in metrics:
        bs = block_scores.get(metric) or BlockScores()
        sc = bs.scores.get(str(cell.seed))
        if sc is None:
            score_errors[metric] = bs.errors.get(
                str(cell.seed), f"scorer {metric!r} returned no value for this image"
            )
            continue
        scores[metric] = sc.value
        if persist_scores and sha is not None:
            write_gen_score(
                sha256=sha,
                metric=metric,
                value=sc.value,
                metric_version=sc.version,
                judge_model=VQASCORE_JUDGE if metric == "vqascore" else None,
                prompt_hash_=prompt_hash_,
            )

    # A cell is "ok" once the two primary axes both scored; missing a secondary
    # metric is tolerated (recorded), missing a primary axis is a failure.
    primary_ok = all(m in scores for m in PRIMARY_METRICS)
    base.update(
        status="ok" if primary_ok else "failed",
        verified=primary_ok,
        sha=sha,
        scores=scores,
        aligned=bool(scores.get("vqascore", 0.0) >= 0.5),
    )
    if score_errors:
        base["score_errors"] = score_errors
    if not primary_ok:
        base["error"] = f"missing primary metric(s): {sorted(set(PRIMARY_METRICS) - set(scores))}"
    return base


# --------------------------------------------------------------------------- #
# Aggregation — per-model headline + CIs (pure)
# --------------------------------------------------------------------------- #


def _aggregate(records: list[dict[str, Any]], *, n_boot: int, seed: int) -> dict[str, Any]:
    """Per-model mean±CI on each metric axis + latency + peak VRAM + aligned-rate pass^k."""
    by_model: dict[str, list[dict[str, Any]]] = {}
    for r in records:
        by_model.setdefault(r["model"], []).append(r)

    out: dict[str, Any] = {"models": {}}
    all_metrics = (*PRIMARY_METRICS, *SECONDARY_METRICS)
    for model, rs in by_model.items():
        scored = [r for r in rs if r.get("status") == "ok"]
        failed = [r for r in rs if r.get("status") != "ok"]
        # cluster (prompt) → list of metric values for the CI resample
        metric_ci: dict[str, Any] = {}
        for metric in all_metrics:
            clusters: dict[str, list[float]] = {}
            for r in scored:
                v = r.get("scores", {}).get(metric)
                if v is not None:
                    clusters.setdefault(r["task_slug"], []).append(float(v))
            if clusters:
                metric_ci[metric] = cluster_mean_ci(clusters, n_boot=n_boot, seed=seed)

        # Two honest latency readouts (see the module docstring): the amortized cost
        # the sweep actually paid, and the load-excluded marginal cost per image.
        lat = [r["s_per_image"] for r in scored if r.get("s_per_image") is not None]
        gen_lat = [
            r["s_per_image_generate"] for r in scored if r.get("s_per_image_generate") is not None
        ]
        vram = [r["peak_vram_mb"] for r in scored if r.get("peak_vram_mb") is not None]

        # aligned-rate pass^k over the seed replicates per prompt (binary derived rate)
        per_prompt: dict[str, tuple[int, int]] = {}
        for r in scored:
            c, n = per_prompt.get(r["task_slug"], (0, 0))
            per_prompt[r["task_slug"]] = (c + (1 if r.get("aligned") else 0), n + 1)
        pass_k = {
            str(k): (
                sum(pass_hat_k(c, n, k) for c, n in per_prompt.values()) / len(per_prompt)
                if per_prompt
                else None
            )
            for k in (1, 4, 8)
        }

        out["models"][model] = {
            "n_cells": len(rs),
            "n_scored": len(scored),
            "n_failed": len(failed),
            "metrics": metric_ci,
            # Headline (pre-reg "wall-clock s/image") = batched cost: block wall / N.
            "s_per_image": mean_ci(lat, n_boot=n_boot, seed=seed) if lat else None,
            # Load-excluded marginal cost of one more image on a warm model.
            "s_per_image_generate": mean_ci(gen_lat, n_boot=n_boot, seed=seed) if gen_lat else None,
            "s_per_image_attribution": "batched: block wall-clock / seeds-in-block "
            "(ONE model load amortized over the block); s_per_image_generate excludes "
            "the load. Not comparable to one-image-per-process figures.",
            "peak_vram_mb_max": max(vram) if vram else None,
            "peak_vram_mb_mean": (sum(vram) / len(vram)) if vram else None,
            "peak_vram_scope": "block",
            "aligned_pass_k": pass_k,
        }
    return out


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #


def _select_tasks(limit: int | None) -> list[DiffusionPromptTask]:
    tasks = load_internal_100()
    return tasks[:limit] if limit else tasks


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", type=Path, default=REPO / "conf/sweep/exp-080-t2i-baseline.yaml")
    ap.add_argument("--limit", type=int, default=None, help="cap prompts (smoke)")
    ap.add_argument(
        "--smoke",
        action="store_true",
        help="tiny first block: 2 prompts x 2 seeds x all models (validate before overnight)",
    )
    ap.add_argument("--model", default=None, help="restrict to a single model id from the config")
    ap.add_argument(
        "--seeds-per-batch",
        type=int,
        default=None,
        help="seeds carried into ONE worker process (default: all seeds in the arm). "
        "Execution-only knob: the recorded (model, prompt, seed) matrix is identical "
        "at every value. Lower it to shrink the blast radius of a failed block.",
    )
    ap.add_argument("--boot", type=int, default=1000, help="bootstrap resamples")
    ap.add_argument("--seed", type=int, default=42, help="bootstrap RNG seed")
    ap.add_argument("--gpu-wait-sec", type=float, default=600.0)
    ap.add_argument("--no-persist-scores", action="store_true", help="skip gen_scores DB writes")
    ap.add_argument("--out", type=Path, default=REPO / "analysis" / "exp-080")
    ap.add_argument(
        "--no-resume",
        action="store_true",
        help="re-run every cell even if --out already holds completed ones "
        "(default: resume from the ExpRun trace, skipping succeeded cells).",
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="build the matrix + echo the plan WITHOUT generating (CPU preflight)",
    )
    args = ap.parse_args(argv)

    config = load_sweep_config(args.config)
    arms = parse_models(config)
    if args.model:
        arms = [a for a in arms if a.model_id == args.model]
        if not arms:
            raise SystemExit(f"--model {args.model!r} not in {args.config}")
    res = config.get("resolution") or [1024, 1024]
    width, height = int(res[0]), int(res[1])
    all_seeds = [int(s) for s in (config.get("seeds") or list(range(8)))]
    metrics = tuple(dict.fromkeys((*PRIMARY_METRICS, *SECONDARY_METRICS)))

    if args.smoke:
        tasks = _select_tasks(2)
        seeds = all_seeds[:2]
    else:
        tasks = _select_tasks(args.limit)
        seeds = all_seeds

    cells = build_cells(arms, tasks, seeds)
    planned_cells = len(cells)
    # Resume: skip cells already recorded as succeeded under --out (the two workhorse
    # arms ran to ~1567 good cells before the sweep fast-bailed on the unloadable FLUX
    # INT4 arm; this re-run should only do the swapped-in FLUX-GGUF arm + retry the
    # ~33 transient failures, not regenerate everything). Failed cells are not skipped.
    resumed = 0
    if not args.no_resume:
        done = completed_cell_keys(args.out, ("model", "task_slug", "seed"))
        if done:
            cells = [
                c for c in cells if (str(c.model_id), str(c.prompt_id), str(c.seed)) not in done
            ]
            resumed = planned_cells - len(cells)
    blocks = build_blocks(cells, args.seeds_per_batch)
    print(
        f"{EXP_SLUG} plan: {len(arms)} models x {len(tasks)} prompts x {len(seeds)} seeds "
        f"= {planned_cells} cells @ {width}x{height} (suite={INTERNAL_SUITE})",
        flush=True,
    )
    if resumed:
        print(
            f"  resume: {resumed} cells already complete on disk — {len(cells)} remaining",
            flush=True,
        )
    print(
        f"  execution: {len(blocks)} worker blocks "
        f"(seeds_per_batch={args.seeds_per_batch or len(seeds)}) "
        f"= {len(cells) / max(1, len(blocks)):.1f} images per model load",
        flush=True,
    )
    for a in arms:
        print(f"  model {a.model_id} steps={a.steps}", flush=True)

    if args.dry_run:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "preflight.json").write_text(
            json.dumps(
                {
                    "exp": EXP_SLUG,
                    "n_cells": len(cells),
                    "n_blocks": len(blocks),
                    "seeds_per_batch": args.seeds_per_batch or len(seeds),
                    "models": [a.model_id for a in arms],
                    "n_prompts": len(tasks),
                    "seeds": seeds,
                    "resolution": [width, height],
                    "metrics": list(metrics),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return 0

    env = subprocess_env()
    task_by_id = {t.prompt_id: t for t in tasks}
    records: list[dict[str, Any]] = []
    args.out.mkdir(parents=True, exist_ok=True)

    with ExpRun(
        total_cells=len(cells),
        exp_slug=EXP_SLUG,
        out_dir=args.out,
        run_label=f"t2i-baseline models={len(arms)} prompts={len(tasks)} seeds={len(seeds)}",
        params={
            "suite": INTERNAL_SUITE,
            "models": [a.model_id for a in arms],
            "resolution": [width, height],
            "seeds": seeds,
            "metrics": list(metrics),
            "primary_axes": list(PRIMARY_METRICS),
            # Execution-only: batching does not change the matrix, N, or the seeds.
            "seeds_per_batch": args.seeds_per_batch or len(seeds),
            "n_blocks": len(blocks),
            "pre_reg": "docs/exp/EXP-080-local-t2i-baseline.md",
        },
        mlflow_experiment_name=EXP_SLUG,
    ) as run:
        run.set_tag("tier", "L1-local")
        run.set_tag("family", "diffusion-t2i")
        run.set_tag("trust_ceiling", "validity_passed")
        for block in blocks:
            for rec in _run_block(
                block,
                task_by_id[block.prompt_id],
                width=width,
                height=height,
                gpu_wait_sec=args.gpu_wait_sec,
                gen_fn=run_worker_multiseed,
                env=env,
                metrics=metrics,
                persist_scores=not args.no_persist_scores,
            ):
                run.record_cell(rec)
                records.append(rec)

        summary = _aggregate(records, n_boot=args.boot, seed=args.seed)
        summary["exp"] = EXP_SLUG
        summary["n_cells"] = len(cells)
        for model, m in summary["models"].items():
            vq = m["metrics"].get("vqascore")
            if vq and vq.get("point") is not None:
                run.log_metric(f"vqascore::{model}", float(vq["point"]))
            if m["s_per_image"] and m["s_per_image"].get("point") is not None:
                run.log_metric(f"s_per_image::{model}", float(m["s_per_image"]["point"]))
        run.write_final(summary)
        (args.out / "summary.json").write_text(
            json.dumps(summary, indent=2, default=str), encoding="utf-8"
        )

    _print_report(summary)
    return 0


def _print_report(summary: dict[str, Any]) -> None:
    print("\n" + "=" * 72, flush=True)
    print(f"{EXP_SLUG} — {summary.get('n_cells')} cells", flush=True)
    for model, m in summary["models"].items():
        vq = m["metrics"].get("vqascore", {})
        hp = m["metrics"].get("hpsv2", {})
        lat = m.get("s_per_image") or {}
        gen_lat = m.get("s_per_image_generate") or {}
        print(
            f"  {model:20s} vqascore={_fmt(vq.get('point'))} hpsv2={_fmt(hp.get('point'))} "
            f"s/img={_fmt(lat.get('point'))} (gen-only={_fmt(gen_lat.get('point'))}) "
            f"peakVRAM={m.get('peak_vram_mb_max')} failed={m['n_failed']}",
            flush=True,
        )
    print(
        "  s/img = batched (block wall / seeds-in-block); gen-only excludes model load", flush=True
    )
    print("=" * 72, flush=True)


def _fmt(v: float | None) -> str:
    return f"{v:.3f}" if isinstance(v, (int, float)) else "n/a"


# Keep pure helpers statically discoverable for the lint's loop-scan.
_HELPERS: tuple[Callable[..., Any], ...] = (build_cells, build_blocks, parse_models, _aggregate)

if __name__ == "__main__":
    raise SystemExit(main())
