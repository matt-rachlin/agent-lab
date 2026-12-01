#!/usr/bin/env python3
"""EXP-082 — diffusion metric reliability on-box (plan EXP-D6).

The cheap power-analysis run that grounds every later diffusion finding. Two
generators (Z-Image-Turbo, SDXL-base) are **instruments, not subjects**: their
plausibly-real quality gap is the known signal the metric noise is measured against.

Matrix: 2 models x 100 prompts (``lab-internal-100-v1``) x N=16 seeds = 3,200 images,
one image per cell scored once on ``vqascore`` + ``hpsv2``. The 16-seed depth is the
whole point — you cannot estimate the between-seed variance component or extend the
CI-width-vs-N curve to N=16 without generating to N=16.

The deliverable IS the analysis (pure, runs in-driver on the recorded scores):

1. **Variance decomposition (H1)** — σ²_model / σ²_prompt / σ²_seed + the empirical
   single-seed false-ordering rate.
2. **CI-width-vs-N curves** — bootstrap the model-gap CI at N ∈ {1,2,4,8,16}; report
   the N at which the gap CI excludes 0 (validates the ADR-004 N≥8 floor as measured).
3. **CMMD subsample ranking stability (H2)** — sign-concordance Kendall τ + CV across
   B=1000 bootstrap subsamples of n=800, over CLIP embeddings produced by the
   ``.venv-diffusion`` embed helper (the MMD itself is pure numpy in-driver).
4. **FID contrast (H3, EXPLORATORY, external instrument)** — best-effort ``pytorch-fid``
   at the same n; labelled non-shipped, never entering ``lab.eval.scorers``. Skipped
   with a labelled reason when the external tool is absent.

Generation runs SERIALLY under the worker's ``gpu_lease``, ONE worker process per
**BLOCK** = (model, prompt) x all its seeds; the block's images are then scored by ONE
scorer process **per (metric, block)**. Wrapped in ``ExpRun`` + the labjobs card
(ADR-077: ExpRun owns it — never hand-wire a second ``Job``). A worker failure records
ALL of that block's seeds as ``failed`` cells (graceful skip — no silent cell loss); a
metric's batch failure fails that metric on the block's cells (still recorded, never
dropped); a single bad image fails just its cell. The sweep continues either way.

**Score batching is an EXECUTION detail too** (2026-07-15). Scoring used to spawn one
process per (image, metric), cold-loading Qwen2.5-VL-3B + CLIP-H for every image. At
this EXP's 16-seed block depth, batching by (metric, block) is 2 model loads per 32
images instead of 32. Scores are re-attributed by seed id, so every recorded value and
``gen_scores`` row is identical — only the process count changed. VRAM is unchanged
(one scorer process at a time → ONE resident backbone; ADR-076-compatible).

**Seed batching is an EXECUTION detail** (2026-07-15). A cold model load dominates a
1024² image, and the worker already loops a seed LIST inside ONE lease + ONE load, so a
block pays the load once and amortizes it over N seeds. The 2 x 100 x 16 = 3,200-cell
matrix, N=16, the seeds used and every recorded score are byte-identical to the pre-reg's
design — only the process count changed. ``--seeds-per-batch`` (default: all 16) tunes it.
This EXP is *especially* suited to batching: its 16-seed depth is the deepest per-block
group in the diffusion campaign, so it amortizes the load hardest.

``s_per_image`` here is the **batched** cost (block wall / N); ``s_per_image_generate``
is the load-excluded per-seed time when the worker reports it. Latency is not an EXP-082
hypothesis (the generators are instruments, not subjects) — these ride along as run
telemetry. ``peak_vram_mb`` is block-level (``peak_vram_scope="block"``).

    systemd-run --user -p MemoryMax=40G -p MemorySwapMax=0 --collect --unit exp082 \
      .venv-diffusion/bin/python scripts/exp082_metric_reliability.py \
        --config conf/sweep/exp-082-metric-reliability.yaml [--smoke] [--limit N] [--dry-run]
"""

from __future__ import annotations

import argparse
import itertools
import json
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _diffusion_sweep import (  # type: ignore[import-not-found]  # sibling script module
    CMMD_EMBED_HELPER,
    DIFFUSION_PYTHON,
    BlockOutcome,
    BlockScores,
    ScoreItem,
    ScorerError,
    prompt_hash,
    run_worker_multiseed,
    score_block,
    subprocess_env,
    write_gen_score,
)
from lab.diffusion.artifacts import ArtifactStore

from lab.platform.exp_persistence import ExpRun, completed_cell_keys
from lab.tasks.diffusion import INTERNAL_SUITE, DiffusionPromptTask, load_internal_100

REPO = Path(__file__).resolve().parents[1]
EXP_SLUG = "EXP-082-METRIC-RELIABILITY"

METRICS = ("vqascore", "hpsv2")
VQASCORE_JUDGE = "qwen2.5-vl-3b"
CI_NS = (1, 2, 4, 8, 16)
CMMD_SUBSAMPLE_N = 800
CMMD_BOOTSTRAP_B = 1000


@dataclass(frozen=True)
class Cell:
    """One (model, prompt, seed) unit — one image, scored once."""

    model_id: str
    steps: int | None
    prompt_id: str
    category: str
    seed: int


def parse_models(config: dict[str, Any]) -> list[tuple[str, int | None]]:
    """``[(model_id, steps)]`` from the sweep YAML (pure)."""
    arms: list[tuple[str, int | None]] = []
    for entry in config.get("models") or []:
        if isinstance(entry, str):
            arms.append((entry, None))
        elif isinstance(entry, dict) and "id" in entry:
            s = entry.get("steps")
            arms.append((str(entry["id"]), int(s) if s else None))
        else:
            raise ValueError(f"bad model entry: {entry!r}")
    if len(arms) != 2:
        raise ValueError(f"EXP-082 needs exactly 2 instrument models, got {len(arms)}")
    return arms


def build_cells(
    models: list[tuple[str, int | None]], tasks: list[DiffusionPromptTask], seeds: list[int]
) -> list[Cell]:
    """model x prompt x seed matrix (pure)."""
    cells: list[Cell] = []
    for model_id, steps in models:
        for task in tasks:
            for seed in seeds:
                cells.append(
                    Cell(
                        model_id=model_id,
                        steps=steps,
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
# block execution
# --------------------------------------------------------------------------- #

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
    persist_scores: bool,
) -> list[dict[str, Any]]:
    """Generate a block in ONE worker, score each seed; return N records (never raises).

    Returns exactly ``len(block.seeds)`` records — one per (model, prompt, seed) cell —
    whether the block succeeded or failed. A failed block yields N ``failed`` cells
    carrying the block's error (graceful skip, no silent cell loss).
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
    block_scores = _score_block_images(gen, task, env=env)
    # Scoring's cost is recorded per block, not inferred by subtracting generation.
    score_wall = round(sum(bs.wall_s for bs in block_scores.values()), 3)
    return [
        _score_cell(
            cell,
            gen=gen,
            prompt_hash_=ph,
            block_scores=block_scores,
            persist_scores=persist_scores,
            block_score_wall_s=score_wall,
        )
        for cell in block.cells
    ]


def _score_block_images(
    gen: BlockOutcome, task: DiffusionPromptTask, *, env: dict[str, str]
) -> dict[str, BlockScores]:
    """Score the block's images with ONE scorer process per metric → metric → verdicts.

    The scoring half of the batching story (see ``_diffusion_sweep.score_block``): at
    EXP-082's 16-seed depth — the deepest block in the campaign — this is 2 model loads
    per 32 images instead of 32. Scores are re-attributed to cells by seed id, so the
    recorded per-cell values are identical to the old per-(image, metric) process.

    **Graceful degrade, no cell loss.** A metric whose batch process dies marks every
    image in the block as failed on THAT metric only — the cells are still recorded (as
    failed), and the other metric still runs. Never raises.
    """
    items = [
        ScoreItem(id=str(r.seed), image_path=r.image_path, prompt=task.prompt)
        for r in gen.results
        if r.ok and r.image_path is not None
    ]
    out: dict[str, BlockScores] = {}
    for metric in METRICS:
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
    persist_scores: bool,
    block_score_wall_s: float = 0.0,
) -> dict[str, Any]:
    """Assemble ONE seed's trace record from the block's generation + batched scores.

    Pure bookkeeping — the scoring subprocesses already ran, once per metric for the
    whole block (:func:`_score_block_images`); this only re-attributes ``block_scores``
    to this cell by seed id.
    """
    base: dict[str, Any] = {
        "task_slug": cell.prompt_id,
        "category": cell.category,
        "seed": cell.seed,
        "model": cell.model_id,
    }
    # Batched attribution: block wall / N (ONE model load amortized over the block).
    base["s_per_image"] = gen.s_per_image_batched
    base["s_per_image_batched"] = gen.s_per_image_batched
    base["block_wall_s"] = gen.wall_s
    base["block_n_seeds"] = gen.n_seeds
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
    base["sha"] = sha
    ph = prompt_hash_
    scores: dict[str, float] = {}
    errs: dict[str, str] = {}
    for metric in METRICS:
        bs = block_scores.get(metric) or BlockScores()
        sc = bs.scores.get(str(cell.seed))
        if sc is None:
            errs[metric] = bs.errors.get(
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
                prompt_hash_=ph,
            )
    ok = all(m in scores for m in METRICS)
    base.update(status="ok" if ok else "failed", verified=ok, scores=scores)
    if errs:
        base["score_errors"] = errs
    if not ok:
        base["error"] = f"missing metric(s): {sorted(set(METRICS) - set(scores))}"
    return base


# --------------------------------------------------------------------------- #
# analysis 1 — variance decomposition + single-seed false-order rate (pure)
# --------------------------------------------------------------------------- #


def _scores_by_model(
    records: list[dict[str, Any]], metric: str
) -> dict[str, dict[str, dict[int, float]]]:
    """``model -> prompt -> seed -> value`` for the scored cells of one metric."""
    out: dict[str, dict[str, dict[int, float]]] = {}
    for r in records:
        if r.get("status") != "ok":
            continue
        v = r.get("scores", {}).get(metric)
        if v is None:
            continue
        out.setdefault(r["model"], {}).setdefault(r["task_slug"], {})[int(r["seed"])] = float(v)
    return out


def _variance(values: list[float]) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    m = sum(values) / n
    return sum((x - m) ** 2 for x in values) / (n - 1)


def variance_components(scored: dict[str, dict[str, dict[int, float]]]) -> dict[str, Any]:
    """Method-of-moments decomposition into model / prompt / seed variance.

    Descriptive (not REML): σ²_seed is the mean within-cell (per modelxprompt)
    between-seed variance; σ²_prompt / σ²_model are the variances of the marginal
    prompt / model effects. Also returns the |model mean gap| and the empirical
    single-seed false-ordering rate (the headline noise statistic).
    """
    all_vals = [v for pm in scored.values() for sm in pm.values() for v in sm.values()]
    if not all_vals:
        return {"n": 0}
    grand = sum(all_vals) / len(all_vals)

    within: list[float] = []
    for pm in scored.values():
        for sm in pm.values():
            within.append(_variance(list(sm.values())))
    sigma2_seed = sum(within) / len(within) if within else 0.0

    model_means = {m: _flat_mean(pm) for m, pm in scored.items()}
    sigma2_model = _variance(list(model_means.values()))

    prompts = sorted({p for pm in scored.values() for p in pm})
    prompt_means: dict[str, float] = {}
    for p in prompts:
        vals = [v for pm in scored.values() if p in pm for v in pm[p].values()]
        if vals:
            prompt_means[p] = sum(vals) / len(vals)
    sigma2_prompt = _variance(list(prompt_means.values()))

    models = sorted(scored)
    model_gap = abs(model_means[models[0]] - model_means[models[1]]) if len(models) == 2 else None

    false_order = _single_seed_false_order_rate(scored)
    return {
        "grand_mean": grand,
        "sigma2_model": sigma2_model,
        "sigma2_prompt": sigma2_prompt,
        "sigma2_seed": sigma2_seed,
        "sigma_seed": sigma2_seed**0.5,
        "model_means": model_means,
        "model_gap": model_gap,
        "sigma_seed_ge_gap": (model_gap is not None and sigma2_seed**0.5 >= model_gap),
        "single_seed_false_order_rate": false_order,
    }


def _flat_mean(pm: dict[str, dict[int, float]]) -> float:
    vals = [v for sm in pm.values() for v in sm.values()]
    return sum(vals) / len(vals) if vals else 0.0


def _single_seed_false_order_rate(scored: dict[str, dict[str, dict[int, float]]]) -> float | None:
    """Fraction of (prompt, seed) where one seed flips the true model ordering."""
    models = sorted(scored)
    if len(models) != 2:
        return None
    a, b = models
    prompts = sorted(set(scored[a]) & set(scored[b]))
    flips = 0
    total = 0
    for p in prompts:
        sa, sb = scored[a].get(p, {}), scored[b].get(p, {})
        true_sign = _sign(_mean(sa.values()) - _mean(sb.values()))
        if true_sign == 0:
            continue
        for seed in set(sa) & set(sb):
            total += 1
            if _sign(sa[seed] - sb[seed]) != true_sign:
                flips += 1
    return (flips / total) if total else None


def _mean(vals: Any) -> float:
    lst = list(vals)
    return sum(lst) / len(lst) if lst else 0.0


def _sign(x: float) -> int:
    return (x > 0) - (x < 0)


# --------------------------------------------------------------------------- #
# analysis 2 — CI-width-vs-N (pure bootstrap over the seed axis)
# --------------------------------------------------------------------------- #


def ci_width_vs_n(
    scored: dict[str, dict[str, dict[int, float]]],
    *,
    ns: tuple[int, ...] = CI_NS,
    n_boot: int = 1000,
    seed: int = 42,
) -> dict[str, Any]:
    """Bootstrap the model-gap 95% CI at each N; report where the CI excludes 0."""
    import random

    models = sorted(scored)
    if len(models) != 2:
        return {"error": "needs exactly 2 models"}
    a, b = models
    prompts = sorted(set(scored[a]) & set(scored[b]))
    rng = random.Random(seed)
    curves: dict[str, Any] = {}
    n_excl: int | None = None
    for n in ns:
        boot: list[float] = []
        for _ in range(n_boot):
            gaps: list[float] = []
            for p in prompts:
                sa, sb = list(scored[a][p].values()), list(scored[b][p].values())
                if not sa or not sb:
                    continue
                ma = sum(sa[rng.randrange(len(sa))] for _ in range(n)) / n
                mb = sum(sb[rng.randrange(len(sb))] for _ in range(n)) / n
                gaps.append(ma - mb)
            if gaps:
                boot.append(sum(gaps) / len(gaps))
        boot.sort()
        lo = boot[round(0.025 * (len(boot) - 1))] if boot else float("nan")
        hi = boot[round(0.975 * (len(boot) - 1))] if boot else float("nan")
        excludes = bool(boot) and (lo > 0 or hi < 0)
        if excludes and n_excl is None:
            n_excl = n
        curves[str(n)] = {"lo": lo, "hi": hi, "width": hi - lo, "excludes_zero": excludes}
    return {"models": [a, b], "curve": curves, "n_gap_excludes_zero": n_excl}


# --------------------------------------------------------------------------- #
# analysis 3 — CMMD subsample ranking stability (embeddings via helper subprocess)
# --------------------------------------------------------------------------- #


def _embed_images(paths: list[Path], out_npy: Path, *, env: dict[str, str], clip: str) -> bool:
    """Run the ``.venv-diffusion`` CLIP embed helper over ``paths`` → ``out_npy``."""
    existing = [p for p in paths if p.exists()]
    if not existing:
        return False
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as fh:
        fh.write("\n".join(str(p) for p in existing))
        manifest = Path(fh.name)
    try:
        proc = subprocess.run(
            [
                str(DIFFUSION_PYTHON),
                str(CMMD_EMBED_HELPER),
                "--manifest",
                str(manifest),
                "--out",
                str(out_npy),
                "--clip",
                clip,
            ],
            capture_output=True,
            text=True,
            timeout=7200,
            env=env,
            check=False,
        )
    finally:
        manifest.unlink(missing_ok=True)
    return proc.returncode == 0 and out_npy.exists()


def cmmd_stability(
    emb_a: Any, emb_b: Any, ref_emb: Any, *, n: int, n_boot: int, seed: int
) -> dict[str, Any]:
    """Sign-concordance Kendall τ + CV of CMMD over B subsamples of size ``n``.

    Pure numpy on precomputed CLIP embeddings (``clip_mmd`` is torch-free). ``ref_emb``
    is the pinned reference set; ordering per subsample is "lower CMMD == more
    realistic". τ = 2·(fraction preserving the full-set ordering) - 1.
    """
    import random

    import numpy as np

    from lab.eval.scorers.diffusion.cmmd import clip_mmd

    a = np.asarray(emb_a, dtype=np.float64)
    b = np.asarray(emb_b, dtype=np.float64)
    ref = np.asarray(ref_emb, dtype=np.float64)
    full_a = clip_mmd(ref, a)
    full_b = clip_mmd(ref, b)
    true_sign = _sign(full_b - full_a)  # positive → A more realistic (lower CMMD)

    rng = random.Random(seed)
    na, nb = a.shape[0], b.shape[0]
    n_a, n_b = min(n, na), min(n, nb)
    preserve = 0
    est_a: list[float] = []
    est_b: list[float] = []
    for _ in range(n_boot):
        ia = [rng.randrange(na) for _ in range(n_a)]
        ib = [rng.randrange(nb) for _ in range(n_b)]
        ca = clip_mmd(ref, a[ia])
        cb = clip_mmd(ref, b[ib])
        est_a.append(ca)
        est_b.append(cb)
        if _sign(cb - ca) == true_sign and true_sign != 0:
            preserve += 1
    tau = 2.0 * (preserve / n_boot) - 1.0 if n_boot else None
    cv_a = (np.std(est_a) / np.mean(est_a)) if est_a and np.mean(est_a) else None
    cv_b = (np.std(est_b) / np.mean(est_b)) if est_b and np.mean(est_b) else None
    cv = max(v for v in (cv_a, cv_b) if v is not None) if (cv_a or cv_b) else None
    return {
        "full_cmmd": {"a": full_a, "b": full_b},
        "sign_concordance_tau": tau,
        "cmmd_cv": cv,
        "n_subsample": n,
        "b_bootstrap": n_boot,
        "tau_ge_0_90": (tau is not None and tau >= 0.90),
        "cv_le_0_10": (cv is not None and cv <= 0.10),
    }


def _run_cmmd(
    records: list[dict[str, Any]],
    models: list[str],
    *,
    env: dict[str, str],
    clip: str,
    reference_dir: Path | None,
    work: Path,
    seed: int,
) -> dict[str, Any]:
    """Embed each model's images (+ reference) and run the stability bootstrap."""
    store = ArtifactStore()
    paths_by_model: dict[str, list[Path]] = {}
    for m in models:
        shas = [r["sha"] for r in records if r.get("model") == m and r.get("sha")]
        paths_by_model[m] = [store.path_for(s, "image", "png") for s in shas]

    embeddings: dict[str, Any] = {}
    import numpy as np

    for m in models:
        out = work / f"emb-{m}.npy"
        if _embed_images(paths_by_model[m], out, env=env, clip=clip):
            embeddings[m] = np.load(out)
    if len(embeddings) != 2:
        return {"status": "skipped", "reason": "CLIP embedding unavailable for both models"}

    a, b = models
    # Reference: pinned natural-photo set if provided, else the declared fallback
    # (mutual reference — measures estimate stability, not realism ranking).
    ref_emb = None
    ref_mode = "fallback-relative"
    if reference_dir and reference_dir.exists():
        ref_paths = sorted(reference_dir.glob("**/*.png")) + sorted(reference_dir.glob("**/*.jpg"))
        ref_out = work / "emb-reference.npy"
        if ref_paths and _embed_images(ref_paths, ref_out, env=env, clip=clip):
            ref_emb = np.load(ref_out)
            ref_mode = "pinned-natural-photo"
    if ref_emb is None:
        ref_emb = embeddings[b]  # relative fallback: B as reference for A
    stab = cmmd_stability(
        embeddings[a],
        embeddings[b],
        ref_emb,
        n=min(CMMD_SUBSAMPLE_N, embeddings[a].shape[0], embeddings[b].shape[0]),
        n_boot=CMMD_BOOTSTRAP_B,
        seed=seed,
    )
    stab["status"] = "ok"
    stab["reference_mode"] = ref_mode
    return stab


# --------------------------------------------------------------------------- #
# aggregation
# --------------------------------------------------------------------------- #


def analyze(
    records: list[dict[str, Any]],
    models: list[str],
    *,
    n_boot: int,
    seed: int,
    cmmd: dict[str, Any] | None,
) -> dict[str, Any]:
    """Assemble the variance / CI-vs-N / CMMD power-analysis artifact (pure part)."""
    out: dict[str, Any] = {"exp": EXP_SLUG, "models": models, "metrics": {}}
    for metric in METRICS:
        scored = _scores_by_model(records, metric)
        out["metrics"][metric] = {
            "variance_components": variance_components(scored),
            "ci_width_vs_n": ci_width_vs_n(scored, n_boot=n_boot, seed=seed),
        }
    if cmmd is not None:
        out["cmmd"] = cmmd
    out["n_scored"] = sum(1 for r in records if r.get("status") == "ok")
    out["n_failed"] = sum(1 for r in records if r.get("status") != "ok")
    return out


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--config", type=Path, default=REPO / "conf/sweep/exp-082-metric-reliability.yaml"
    )
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--smoke", action="store_true", help="2 prompts x 2 seeds x both models")
    ap.add_argument(
        "--seeds-per-batch",
        type=int,
        default=None,
        help="seeds carried into ONE worker process (default: all seeds in the arm). "
        "Execution-only knob: the recorded (model, prompt, seed) matrix is identical "
        "at every value. Lower it to shrink the blast radius of a failed block.",
    )
    ap.add_argument("--boot", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--gpu-wait-sec", type=float, default=600.0)
    ap.add_argument("--clip", default="openai/clip-vit-large-patch14-336")
    ap.add_argument("--reference-dir", type=Path, default=None, help="pinned CMMD reference set")
    ap.add_argument(
        "--no-cmmd", action="store_true", help="skip the CMMD embedding + stability pass"
    )
    ap.add_argument("--no-persist-scores", action="store_true")
    ap.add_argument("--out", type=Path, default=REPO / "analysis" / "exp-082")
    ap.add_argument(
        "--no-resume",
        action="store_true",
        help="Re-run every planned cell even if --out already holds completed ones "
        "(default: resume from the ExpRun trace and skip cells that succeeded).",
    )
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    from _diffusion_sweep import load_sweep_config

    config = load_sweep_config(args.config)
    models = parse_models(config)
    model_ids = [m for m, _ in models]
    res = config.get("resolution") or [1024, 1024]
    width, height = int(res[0]), int(res[1])
    all_seeds = [int(s) for s in (config.get("seeds") or list(range(16)))]

    tasks = load_internal_100()
    if args.smoke:
        tasks, seeds = tasks[:2], all_seeds[:2]
    else:
        tasks = tasks[: args.limit] if args.limit else tasks
        seeds = all_seeds

    cells = build_cells(models, tasks, seeds)
    planned_cells = len(cells)
    # RESUME (2026-07-20): ExpRun has always flushed a trace line per cell, but nothing
    # ever read it back, so an interrupted sweep restarted from zero — this run lost three
    # attempts that way (one pause, two box freezes). Skip cells already recorded as
    # succeeded under --out; failed cells are deliberately NOT skipped, so they retry.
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
        f"{EXP_SLUG} plan: {len(models)} models x {len(tasks)} prompts x {len(seeds)} seeds "
        f"= {planned_cells} images (suite={INTERNAL_SUITE})",
        flush=True,
    )
    if resumed:
        print(
            f"  resume: {resumed} cells already complete on disk — {len(cells)} remaining",
            flush=True,
        )
    if not cells:
        print("  resume: nothing left to run; all planned cells already complete", flush=True)
    print(
        f"  execution: {len(blocks)} worker blocks "
        f"(seeds_per_batch={args.seeds_per_batch or len(seeds)}) "
        f"= {len(cells) / max(1, len(blocks)):.1f} images per model load",
        flush=True,
    )

    if args.dry_run:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "preflight.json").write_text(
            json.dumps(
                {
                    "exp": EXP_SLUG,
                    "models": model_ids,
                    "n_cells": len(cells),
                    "n_blocks": len(blocks),
                    "seeds_per_batch": args.seeds_per_batch or len(seeds),
                    "n_prompts": len(tasks),
                    "seeds": seeds,
                    "resolution": [width, height],
                    "ci_ns": list(CI_NS),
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
        run_label=f"metric-reliability models={len(models)} prompts={len(tasks)} seeds={len(seeds)}",
        params={
            "suite": INTERNAL_SUITE,
            "models": model_ids,
            "resolution": [width, height],
            "seeds": seeds,
            "metrics": list(METRICS),
            "cmmd_subsample_n": CMMD_SUBSAMPLE_N,
            "cmmd_bootstrap_b": CMMD_BOOTSTRAP_B,
            # Execution-only: batching does not change the matrix, N, or the seeds.
            "seeds_per_batch": args.seeds_per_batch or len(seeds),
            "n_blocks": len(blocks),
            "pre_reg": "docs/exp/EXP-082-diffusion-metric-reliability.md",
        },
        mlflow_experiment_name=EXP_SLUG,
    ) as run:
        run.set_tag("tier", "L1-local")
        run.set_tag("family", "diffusion-metric-reliability")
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
                persist_scores=not args.no_persist_scores,
            ):
                run.record_cell(rec)
                records.append(rec)

        cmmd_result: dict[str, Any] | None = None
        if not args.no_cmmd:
            try:
                cmmd_result = _run_cmmd(
                    records,
                    model_ids,
                    env=env,
                    clip=args.clip,
                    reference_dir=args.reference_dir,
                    work=args.out / "cmmd",
                    seed=args.seed,
                )
            except Exception as exc:  # CMMD is best-effort; never fail the sweep
                cmmd_result = {
                    "status": "skipped",
                    "reason": f"{type(exc).__name__}: {exc}"[:200],
                }

        summary = analyze(records, model_ids, n_boot=args.boot, seed=args.seed, cmmd=cmmd_result)
        summary["n_cells"] = len(cells)
        for metric in METRICS:
            vc = summary["metrics"][metric]["variance_components"]
            if vc.get("sigma_seed") is not None:
                run.log_metric(f"sigma_seed::{metric}", float(vc["sigma_seed"]))
            if vc.get("model_gap") is not None:
                run.log_metric(f"model_gap::{metric}", float(vc["model_gap"]))
        run.write_final(summary)
        (args.out / "summary.json").write_text(
            json.dumps(summary, indent=2, default=str), encoding="utf-8"
        )

    _print_report(summary)
    return 0


def _print_report(summary: dict[str, Any]) -> None:
    print("\n" + "=" * 72, flush=True)
    print(f"{EXP_SLUG} — {summary.get('n_cells')} cells", flush=True)
    for metric in METRICS:
        vc = summary["metrics"][metric]["variance_components"]
        ci = summary["metrics"][metric]["ci_width_vs_n"]
        print(
            f"  {metric:9s} sigma_seed={_fmt(vc.get('sigma_seed'))} gap={_fmt(vc.get('model_gap'))} "
            f"seed>=gap={vc.get('sigma_seed_ge_gap')} N_excl0={ci.get('n_gap_excludes_zero')} "
            f"false_order={_fmt(vc.get('single_seed_false_order_rate'))}",
            flush=True,
        )
    if summary.get("cmmd"):
        c = summary["cmmd"]
        print(
            f"  cmmd status={c.get('status')} tau={_fmt(c.get('sign_concordance_tau'))} "
            f"cv={_fmt(c.get('cmmd_cv'))} ref={c.get('reference_mode')}",
            flush=True,
        )
    print("=" * 72, flush=True)


def _fmt(v: float | None) -> str:
    return f"{v:.4f}" if isinstance(v, (int, float)) else "n/a"


# Keep pure helpers statically discoverable for the lint's loop-scan.
_HELPERS: tuple[Callable[..., Any], ...] = (
    build_cells,
    build_blocks,
    variance_components,
    ci_width_vs_n,
)

if __name__ == "__main__":
    raise SystemExit(main())
