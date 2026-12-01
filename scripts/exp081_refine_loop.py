#!/usr/bin/env python3
"""EXP-081 — does the VLM-critique refinement loop pay? (plan EXP-D2).

Compares two **compute-matched** arms on the ``geneval-compositional-v1`` 48-prompt
battery, both driving the same generator (SDXL-base, frozen EXP-080 config) with the
same total image-generation budget per (prompt, seed):

* **refine** — ``lab.diffusion.refine.refine(...)``: generate → local Qwen2.5-VL
  critique → regenerate on the critic's ``revised_prompt``; stop on the VQAScore gate
  or when the budget (3 generations) is spent.
* **best-of-N** — draw N=3 independent SDXL samples of the *original* prompt (no
  critique, no rewrite); keep the best by the **same** VQAScore gate.

The headline is the paired all-correct delta (refine - BoN): a GenEval-style
all-correct is scored by gating **every** required element of the prompt's
``Expectation`` on ``vqascore(element-caption) ≥ τ`` (τ=0.5). ``hpsv2`` rides along as
the pre-registered reward-hacking guard (H2). The critic is a VLM-in-the-loop
(``LLM-judged``); the stop gate + the all-correct grade are the learned VQAScore
verifier, not the critic's self-score (feedback/gate separation).

Compute matching: both arms use the SAME deterministic triplet of sub-seeds derived
from the cell's base seed, so they compare identical initial noise AND spend equal
generations (refine may early-stop, which only makes the comparison conservative in
its favour; actual generations consumed is reported per arm, H3).

Cells run SERIALLY (SDXL holds the ``gpu_lease``; the ~7 GB Qwen2.5-VL critic on the
Ollama lane competes for the same 12 GB, so generate/critique are serialised).
Wrapped in ``ExpRun``, which owns both the persistence and the labjobs card
(ADR-077: one card per run — never hand-wire a second ``Job``). A worker/critic
failure records the cell as ``failed`` and the sweep continues.

    systemd-run --user -p MemoryMax=40G -p MemorySwapMax=0 --collect --unit exp081 \
      .venv-diffusion/bin/python scripts/exp081_refine_loop.py \
        --config conf/sweep/exp-081-refine-loop.yaml [--smoke] [--limit N] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _diffusion_sweep import (  # type: ignore[import-not-found]  # sibling script module
    BlockOutcome,
    GenOutcome,
    ScorerError,
    WorkerError,
    load_sweep_config,
    paired_delta_ci,
    pass_hat_k,
    pooled_sd,
    prompt_hash,
    run_worker,
    run_worker_multiseed,
    score_image,
    subprocess_env,
    write_gen_score,
)
from lab.diffusion.refine import (
    Critic,
    Critique,
    GeneratedImage,
    LitellmVLMCritic,
    RefineResult,
    RefineStep,
    refine,
)

from lab.platform.exp_persistence import ExpRun, completed_cell_keys
from lab.tasks.diffusion import (
    GENEVAL_SUITE,
    DiffusionPromptTask,
    Expectation,
    load_geneval_compositional,
)

REPO = Path(__file__).resolve().parents[1]
EXP_SLUG = "EXP-081-REFINE-LOOP"

DEFAULT_GENERATOR = "sdxl-base"
DEFAULT_CRITIC = "qwen2.5-vl-7b-local"  # the on-box Qwen2.5-VL; module default (3b) 404s
DEFAULT_BUDGET = 3
DEFAULT_TAU = 0.5  # per-element vqascore gate midpoint (pinned)
DEFAULT_GATE_THRESHOLD = 0.8  # refine stop threshold on the vqascore verifier
VQASCORE_JUDGE = "qwen2.5-vl-3b"

ARMS = ("refine", "bon")


@dataclass(frozen=True)
class Cell:
    """One (arm, prompt, base-seed) unit."""

    arm: str
    prompt_id: str
    category: str
    seed: int


def build_cells(tasks: list[DiffusionPromptTask], seeds: list[int]) -> list[Cell]:
    """arm x prompt x seed matrix (pure). Refine cells first, then BoN."""
    cells: list[Cell] = []
    for arm in ARMS:
        for task in tasks:
            for seed in seeds:
                cells.append(
                    Cell(arm=arm, prompt_id=task.prompt_id, category=task.category.value, seed=seed)
                )
    return cells


def arm_subseeds(base_seed: int, budget: int) -> list[int]:
    """A deterministic sub-seed triplet from a cell's base seed.

    BoN needs ``budget`` *distinct* samples (identical seeds would give identical
    images), so a single base seed expands to a fixed triplet; both arms use the
    SAME triplet, keeping the initial-noise comparison paired while giving BoN its
    required diversity. Spacing keeps the sub-seeds well-separated integers.
    """
    return [base_seed + 1000 * j for j in range(budget)]


# --------------------------------------------------------------------------- #
# all-correct grading (element captions x vqascore gate)
# --------------------------------------------------------------------------- #

_RELATION_PHRASE = {
    "left_of": "to the left of",
    "right_of": "to the right of",
    "above": "above",
    "below": "below",
}


def element_captions(expect: Expectation) -> list[tuple[str, str]]:
    """``(element_key, caption)`` pairs to gate for a GenEval-style all-correct.

    One caption per required element (object / count / color / attribute / relation /
    text); the all-correct metric passes iff EVERY caption clears the vqascore gate.
    """
    out: list[tuple[str, str]] = []
    counted = set(expect.counts)
    for obj in expect.objects:
        if obj in expect.counts or obj in expect.colors or obj in expect.attributes:
            continue  # a more specific caption is emitted below
        out.append((f"object:{obj}", f"a photo of a {obj}"))
    for obj, n in expect.counts.items():
        out.append((f"count:{obj}", f"a photo of {n} {obj}"))
    for obj, color in expect.colors.items():
        out.append((f"color:{obj}", f"a photo of a {color} {obj}"))
    for obj, attr in expect.attributes.items():
        if obj in counted:
            continue
        out.append((f"attr:{obj}", f"a photo of a {attr} {obj}"))
    if expect.relation and len(expect.relation_args) == 2:
        subj, ref = expect.relation_args
        phrase = _RELATION_PHRASE.get(expect.relation, expect.relation.replace("_", " "))
        out.append((f"relation:{expect.relation}", f"a photo of a {subj} {phrase} a {ref}"))
    if expect.text:
        out.append(("text", f'a photo with the text "{expect.text}"'))
    return out


def grade_all_correct(
    image_path: Path,
    expect: Expectation,
    *,
    tau: float,
    env: dict[str, str],
    score_fn: Callable[..., Any] = score_image,
) -> dict[str, Any]:
    """VQAScore-gate every required element; all-correct iff all pass ≥ ``tau``."""
    caps = element_captions(expect)
    if not caps:
        return {"all_correct": None, "n_elements": 0, "element_scores": {}}
    element_scores: dict[str, float] = {}
    for key, caption in caps:
        sc = score_fn(metric="vqascore", image_path=image_path, prompt=caption, env=env)
        element_scores[key] = float(sc.value)
    all_correct = all(v >= tau for v in element_scores.values())
    return {
        "all_correct": all_correct,
        "n_elements": len(caps),
        "element_scores": element_scores,
        "min_element": min(element_scores.values()),
    }


# --------------------------------------------------------------------------- #
# generation + gate seams
# --------------------------------------------------------------------------- #


@dataclass(slots=True)
class GenContext:
    """Everything a cell needs to generate + gate + critique (test-injectable)."""

    model_id: str
    width: int
    height: int
    steps: int | None
    gpu_wait_sec: float
    env: dict[str, str]
    critic: Critic
    persist_scores: bool


def _make_generate(ctx: GenContext) -> Callable[[str, int | None], GeneratedImage]:
    """A ``refine`` GenerateFn over the worker subprocess (raises on failure)."""

    def _generate(prompt: str, seed: int | None) -> GeneratedImage:
        gen: GenOutcome = run_worker(
            prompt=prompt,
            model_id=ctx.model_id,
            seed=int(seed) if seed is not None else 0,
            steps=ctx.steps,
            width=ctx.width,
            height=ctx.height,
            gpu_wait_sec=ctx.gpu_wait_sec,
            env=ctx.env,
        )
        if not gen.ok:
            raise WorkerError(gen.error or "generation failed")
        return GeneratedImage(
            sha=gen.shas[0], image_path=gen.first_path, seed=seed, metadata={"wall_s": gen.wall_s}
        )

    return _generate


def _generate_block(ctx: GenContext, prompt: str, seeds: list[int]) -> list[GeneratedImage]:
    """Generate one image per seed for ``prompt`` in a SINGLE worker load (BoN).

    The best-of-N arm draws ``budget`` independent samples of the *same* original
    prompt at a distinct sub-seed triplet — exactly :func:`run_worker_multiseed`'s
    one-load-per-block case (the proven EXP-080/082 execution path). This is a pure
    *execution* change, byte-identical to the old per-seed :func:`run_worker` loop:
    the local backend re-seeds a fresh ``torch.Generator(device="cpu")`` per image,
    so an image is a pure function of ``(seed, prompt, steps, model)`` and does NOT
    depend on how many seeds share the process or on the one-time model load (see
    ``_diffusion_sweep`` "Seed batching"). The returned images are in ``seeds`` order,
    so the caller's ``max``-selection tie-breaking is unchanged.

    Preserves the cell's all-or-nothing failure contract: any missing artifact
    raises :class:`WorkerError`, so :func:`run_cell` records the whole cell as
    failed exactly as the old loop did when a single ``generate`` raised.
    """
    block: BlockOutcome = run_worker_multiseed(
        prompt=prompt,
        model_id=ctx.model_id,
        seeds=list(seeds),
        steps=ctx.steps,
        width=ctx.width,
        height=ctx.height,
        gpu_wait_sec=ctx.gpu_wait_sec,
        env=ctx.env,
    )
    if not block.ok:
        raise WorkerError(block.error or "generation failed")
    images: list[GeneratedImage] = []
    for seed in seeds:
        sr = block.by_seed(seed)
        if sr is None or not sr.ok:
            raise WorkerError((sr.error if sr else None) or "generation produced no image")
        assert sr.sha is not None  # sr.ok proved it
        assert sr.image_path is not None  # sr.ok proved it
        images.append(
            GeneratedImage(
                sha=sr.sha,
                image_path=sr.image_path,
                seed=seed,
                metadata={"wall_s": block.wall_s, "generate_s": sr.generate_s},
            )
        )
    return images


def _make_gate(ctx: GenContext) -> Callable[[GeneratedImage, str], float]:
    """The VQAScore verifier that gates the stop decision + selects BoN's best."""

    def _gate(image: GeneratedImage, prompt: str) -> float:
        path = image.image_path
        if path is None:
            return 0.0
        sc = score_image(metric="vqascore", image_path=path, prompt=prompt, env=ctx.env)
        return float(sc.value)

    return _gate


# --------------------------------------------------------------------------- #
# cell execution
# --------------------------------------------------------------------------- #


def _score_headline(
    image: GeneratedImage,
    task: DiffusionPromptTask,
    ctx: GenContext,
    *,
    tau: float,
) -> dict[str, Any]:
    """all-correct + secondary vqascore + hpsv2 on the selected image."""
    path = image.image_path
    assert path is not None
    # Pass score_fn explicitly (module-global lookup at call time) so the loop's
    # grading honours a monkeypatched scorer in tests, not the def-time default.
    graded = grade_all_correct(path, task.expect, tau=tau, env=ctx.env, score_fn=score_image)
    ph = prompt_hash(task.prompt)
    out: dict[str, Any] = {"all_correct": graded["all_correct"], "grade": graded}
    for metric in ("vqascore", "hpsv2"):
        try:
            sc = score_image(metric=metric, image_path=path, prompt=task.prompt, env=ctx.env)
        except (ScorerError, OSError, ValueError) as exc:
            out.setdefault("score_errors", {})[metric] = f"{type(exc).__name__}: {exc}"[:200]
            continue
        out[metric] = sc.value
        if ctx.persist_scores and image.sha:
            write_gen_score(
                sha256=image.sha,
                metric=metric,
                value=sc.value,
                metric_version=sc.version,
                judge_model=VQASCORE_JUDGE if metric == "vqascore" else None,
                prompt_hash_=ph,
            )
    return out


def _run_refine_cell(
    cell: Cell, task: DiffusionPromptTask, ctx: GenContext, *, budget: int, tau: float
) -> dict[str, Any]:
    subseeds = arm_subseeds(cell.seed, budget)
    gate = _make_gate(ctx)

    lineage_shas: list[str] = []

    def _on_step(step: RefineStep) -> None:
        if step.image.sha:
            lineage_shas.append(step.image.sha)

    result: RefineResult = refine(
        task.prompt,
        _make_generate(ctx),
        critic=ctx.critic,
        score_fn=gate,
        budget=budget,
        score_threshold=DEFAULT_GATE_THRESHOLD,
        seeds=subseeds,
        on_step=_on_step,
    )
    best = result.best
    headline = _score_headline(best.image, task, ctx, tau=tau)
    critique: Critique = best.critique
    return {
        "generations_consumed": result.iterations,
        "stop_reason": result.stop_reason.value,
        "gate_score": best.gate_score,
        "critic_score": critique.score,
        "critic_all_passed": critique.all_passed,
        "n_lineage": len(lineage_shas),
        **headline,
    }


def _run_bon_cell(
    cell: Cell, task: DiffusionPromptTask, ctx: GenContext, *, budget: int, tau: float
) -> dict[str, Any]:
    subseeds = arm_subseeds(cell.seed, budget)
    gate = _make_gate(ctx)
    # ONE worker load for the whole triplet (was one cold SDXL load per sub-seed).
    # Images are byte-identical to the per-seed path and returned in sub-seed order,
    # so gating each against the original prompt and taking the max is unchanged.
    images = _generate_block(ctx, task.prompt, subseeds)  # original prompt only — no critique
    candidates: list[tuple[float, GeneratedImage]] = [
        (gate(image, task.prompt), image) for image in images
    ]
    best_score, best_image = max(candidates, key=lambda pair: pair[0])
    headline = _score_headline(best_image, task, ctx, tau=tau)
    return {
        "generations_consumed": len(candidates),
        "gate_score": best_score,
        **headline,
    }


def run_cell(
    cell: Cell, task: DiffusionPromptTask, ctx: GenContext, *, budget: int, tau: float
) -> dict[str, Any]:
    """Execute one cell (refine or BoN); return the trace record (never raises)."""
    base: dict[str, Any] = {
        "task_slug": cell.prompt_id,
        "category": cell.category,
        "seed": cell.seed,
        "arm": cell.arm,
    }
    try:
        if cell.arm == "refine":
            body = _run_refine_cell(cell, task, ctx, budget=budget, tau=tau)
        else:
            body = _run_bon_cell(cell, task, ctx, budget=budget, tau=tau)
    except (WorkerError, ScorerError, OSError, ValueError) as exc:
        base.update(status="failed", verified=False, error=f"{type(exc).__name__}: {exc}"[:300])
        return base
    base.update(body)
    base["status"] = "ok"
    base["verified"] = bool(body.get("all_correct"))
    return base


# --------------------------------------------------------------------------- #
# aggregation
# --------------------------------------------------------------------------- #


def _arm_clusters(records: list[dict[str, Any]], arm: str) -> dict[str, list[float]]:
    clusters: dict[str, list[float]] = {}
    for r in records:
        if r.get("arm") != arm or r.get("status") != "ok" or r.get("all_correct") is None:
            continue
        clusters.setdefault(r["task_slug"], []).append(1.0 if r["all_correct"] else 0.0)
    return clusters


def _aggregate(records: list[dict[str, Any]], *, n_boot: int, seed: int) -> dict[str, Any]:
    """Paired all-correct delta (headline) + per-arm rates, guard, compute-match."""
    out: dict[str, Any] = {"arms": {}}
    hpsv2_by_arm: dict[str, list[float]] = {}
    for arm in ARMS:
        rs = [r for r in records if r.get("arm") == arm]
        scored = [r for r in rs if r.get("status") == "ok" and r.get("all_correct") is not None]
        n_ac = sum(1 for r in scored if r["all_correct"])
        gens = [r["generations_consumed"] for r in rs if r.get("generations_consumed") is not None]
        hps = [float(r["hpsv2"]) for r in rs if r.get("hpsv2") is not None]
        hpsv2_by_arm[arm] = hps
        # pass^k over the seed replicates per prompt on the binary all-correct
        per_prompt: dict[str, tuple[int, int]] = {}
        for r in scored:
            c, n = per_prompt.get(r["task_slug"], (0, 0))
            per_prompt[r["task_slug"]] = (c + (1 if r["all_correct"] else 0), n + 1)
        out["arms"][arm] = {
            "n_cells": len(rs),
            "n_scored": len(scored),
            "n_failed": sum(1 for r in rs if r.get("status") != "ok"),
            "all_correct_rate": (n_ac / len(scored)) if scored else None,
            "mean_generations": (sum(gens) / len(gens)) if gens else None,
            "hpsv2_mean": (sum(hps) / len(hps)) if hps else None,
            "pass_k": {
                str(k): (
                    sum(pass_hat_k(c, n, k) for c, n in per_prompt.values()) / len(per_prompt)
                    if per_prompt
                    else None
                )
                for k in (1, 4, 8)
            },
        }

    delta = paired_delta_ci(
        _arm_clusters(records, "refine"),
        _arm_clusters(records, "bon"),
        n_boot=n_boot,
        seed=seed,
    )
    out["all_correct_delta"] = delta  # H1 headline

    # H2 reward-hacking guard: hpsv2(refine) - hpsv2(bon) vs -1 pooled SD.
    hr, hb = hpsv2_by_arm.get("refine", []), hpsv2_by_arm.get("bon", [])
    sd = pooled_sd(hr, hb)
    hpsv2_delta = ((sum(hr) / len(hr)) - (sum(hb) / len(hb))) if hr and hb else None
    out["reward_hacking_guard"] = {
        "hpsv2_delta": hpsv2_delta,
        "pooled_sd": sd,
        "guard_ok": (hpsv2_delta is None or sd == 0.0 or hpsv2_delta > -sd),
    }

    # H4 exploratory: per-skill all-correct delta.
    cats = sorted({r["category"] for r in records if r.get("category")})
    per_skill: dict[str, float | None] = {}
    for cat in cats:
        rr = _arm_clusters([r for r in records if r.get("category") == cat], "refine")
        bb = _arm_clusters([r for r in records if r.get("category") == cat], "bon")
        d = paired_delta_ci(rr, bb, n_boot=max(200, n_boot // 5), seed=seed)
        per_skill[cat] = d.get("point")
    out["per_skill_delta"] = per_skill
    return out


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", type=Path, default=REPO / "conf/sweep/exp-081-refine-loop.yaml")
    ap.add_argument("--limit", type=int, default=None, help="cap prompts (smoke)")
    ap.add_argument("--smoke", action="store_true", help="2 prompts x 2 seeds x both arms")
    ap.add_argument("--budget", type=int, default=DEFAULT_BUDGET)
    ap.add_argument("--tau", type=float, default=DEFAULT_TAU)
    ap.add_argument("--critic-model", default=None, help="override the critic proxy alias")
    ap.add_argument("--boot", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--gpu-wait-sec", type=float, default=600.0)
    ap.add_argument("--no-persist-scores", action="store_true")
    ap.add_argument("--out", type=Path, default=REPO / "analysis" / "exp-081")
    ap.add_argument(
        "--no-resume",
        action="store_true",
        help="re-run every cell even if --out holds completed ones",
    )
    ap.add_argument("--dry-run", action="store_true", help="build matrix, no generation")
    args = ap.parse_args(argv)

    config = load_sweep_config(args.config)
    generator = str(config.get("generator", DEFAULT_GENERATOR))
    critic_model = args.critic_model or str(config.get("critic_model", DEFAULT_CRITIC))
    steps = config.get("steps")
    res = config.get("resolution") or [1024, 1024]
    width, height = int(res[0]), int(res[1])
    all_seeds = [int(s) for s in (config.get("seeds") or list(range(8)))]

    tasks = load_geneval_compositional()
    if args.smoke:
        tasks, seeds = tasks[:2], all_seeds[:2]
    else:
        tasks = tasks[: args.limit] if args.limit else tasks
        seeds = all_seeds

    cells = build_cells(tasks, seeds)
    if not args.no_resume:
        _done = completed_cell_keys(args.out, ("arm", "task_slug", "seed"))
        if _done:
            _n = len(cells)
            cells = [c for c in cells if (str(c.arm), str(c.prompt_id), str(c.seed)) not in _done]
            print(
                f"  resume: {_n - len(cells)} cells complete — {len(cells)} remaining", flush=True
            )
    print(
        f"{EXP_SLUG} plan: {len(ARMS)} arms x {len(tasks)} prompts x {len(seeds)} seeds "
        f"= {len(cells)} cells; generator={generator} critic={critic_model} budget={args.budget}",
        flush=True,
    )

    if args.dry_run:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "preflight.json").write_text(
            json.dumps(
                {
                    "exp": EXP_SLUG,
                    "arms": list(ARMS),
                    "n_cells": len(cells),
                    "n_prompts": len(tasks),
                    "seeds": seeds,
                    "generator": generator,
                    "critic_model": critic_model,
                    "budget": args.budget,
                    "tau": args.tau,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return 0

    env = subprocess_env()
    ctx = GenContext(
        model_id=generator,
        width=width,
        height=height,
        steps=int(steps) if steps else None,
        gpu_wait_sec=args.gpu_wait_sec,
        env=env,
        critic=LitellmVLMCritic(model=critic_model),
        persist_scores=not args.no_persist_scores,
    )
    task_by_id = {t.prompt_id: t for t in tasks}
    records: list[dict[str, Any]] = []
    args.out.mkdir(parents=True, exist_ok=True)

    with ExpRun(
        total_cells=len(cells),
        exp_slug=EXP_SLUG,
        out_dir=args.out,
        run_label=f"refine-loop prompts={len(tasks)} seeds={len(seeds)} budget={args.budget}",
        params={
            "suite": GENEVAL_SUITE,
            "generator": generator,
            "critic_model": critic_model,
            "budget": args.budget,
            "tau": args.tau,
            "resolution": [width, height],
            "seeds": seeds,
            "pre_reg": "docs/exp/EXP-081-vlm-critique-refine-loop.md",
        },
        mlflow_experiment_name=EXP_SLUG,
    ) as run:
        run.set_tag("tier", "L1-local")
        run.set_tag("family", "diffusion-refine")
        run.set_tag("judged", "LLM-judged")
        run.set_tag("trust_ceiling", "validity_passed")
        for cell in cells:
            rec = run_cell(cell, task_by_id[cell.prompt_id], ctx, budget=args.budget, tau=args.tau)
            run.record_cell(rec)
            records.append(rec)

        summary = _aggregate(records, n_boot=args.boot, seed=args.seed)
        summary["exp"] = EXP_SLUG
        summary["n_cells"] = len(cells)
        d = summary["all_correct_delta"]
        if d.get("point") is not None:
            run.log_metric("all_correct_delta", float(d["point"]))
        for arm, a in summary["arms"].items():
            if a["all_correct_rate"] is not None:
                run.log_metric(f"all_correct::{arm}", float(a["all_correct_rate"]))
        run.write_final(summary)
        (args.out / "summary.json").write_text(
            json.dumps(summary, indent=2, default=str), encoding="utf-8"
        )

    _print_report(summary)
    return 0


def _print_report(summary: dict[str, Any]) -> None:
    print("\n" + "=" * 72, flush=True)
    print(f"{EXP_SLUG} — {summary.get('n_cells')} cells", flush=True)
    for arm, a in summary["arms"].items():
        rate = a["all_correct_rate"]
        print(
            f"  {arm:8s} all-correct={rate if rate is None else round(rate, 3)} "
            f"gens={a['mean_generations']} hpsv2={a['hpsv2_mean']} failed={a['n_failed']}",
            flush=True,
        )
    d = summary["all_correct_delta"]
    print(f"  delta(refine-BoN)={d.get('point')} CI=[{d.get('lo')}, {d.get('hi')}]", flush=True)
    g = summary["reward_hacking_guard"]
    print(f"  reward-hacking guard ok={g['guard_ok']} hpsv2_delta={g['hpsv2_delta']}", flush=True)
    print("=" * 72, flush=True)


# Keep pure helpers statically discoverable for the lint's loop-scan.
_HELPERS: tuple[Callable[..., Any], ...] = (build_cells, element_captions, _aggregate)

if __name__ == "__main__":
    raise SystemExit(main())
