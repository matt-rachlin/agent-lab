"""Shared runtime helpers for the Phase-3b diffusion sweep drivers.

Consumed by ``scripts/exp080_t2i_baseline.py``, ``scripts/exp081_refine_loop.py``
and ``scripts/exp082_metric_reliability.py``. Pure orchestration — **torch-free**,
so it imports clean in the gate ``.venv``. Every piece of GPU work is a subprocess
under ``.venv-diffusion`` (ADR-076 process-per-job), so this module never touches
CUDA:

* **generation** → ``.venv-diffusion/bin/python -m lab.diffusion.worker`` (one
  process per *block* of seeds; VRAM release is provable on exit).
* **scoring** → ``.venv-diffusion/bin/python -m lab.eval.scorers.diffusion`` (one
  process per (metric, BLOCK) via :func:`score_block`; the ADR-017
  lab.eval-above-lab.diffusion edge is a process boundary, not an import).
  :func:`score_image` remains the per-image entry point for EXP-081, whose refine loop
  scores once per iteration by construction.
* **CMMD embedding** → ``.venv-diffusion/bin/python scripts/_diffusion_cmmd_embed.py``
  (batch CLIP embed → ``.npy``; the MMD itself is pure numpy in-driver).

Not matched by the ``scripts/exp*.py`` dispatch-gate globs (leading underscore), so
it is a plain library: the ExpRun / labjobs invariants live in the three drivers
that import it.

**Seed batching (2026-07-15).** ``run_worker_multiseed`` carries a whole block of
seeds into ONE worker invocation, because a cold model load dominates a 1024² image
(measured: 73.7 s/img for z-image-turbo at one-seed-per-process vs a few seconds of
actual sampling). ``GenerationRequest.seeds`` was always a list and the local backend
already loops seeds inside ONE lease + ONE load, so this is a pure *execution* change:
the caller still records one cell per (model, prompt, seed) and the seeds themselves
are unchanged. ADR-076 is preserved — the process is still per-BLOCK (fresh process,
exits after → provable VRAM release, no fragmentation carryover), still memory-capped
via ``capped_argv``, still lease-held inside the worker. ``run_worker`` remains as the
single-seed entry point (EXP-081's refine loop is inherently per-seed sequential).

**Score batching (2026-07-15).** The same argument, applied to the other half of the
run: ``score_block`` carries a whole block of images into ONE scorer process per metric,
because the scorer's cold model load dominates too. Measured in the EXP-080 smoke,
per-(image, metric) processes made scoring 430 s of an 860 s run — ~36 s/image, since
every image re-loaded Qwen2.5-VL-3B (vqascore), two CLIP-H backbones (hpsv2, pickscore)
and SigLIP (aesthetic). At an 8-seed block that is 5 loads per 32 images instead of 160.
Pure *execution* change: the recorded cells, their metric values and their gen_scores
rows are identical — the id echoed through the batch protocol re-attributes each score
to its own cell. ADR-076 holds and VRAM is unchanged (metrics stay separate processes →
still ONE scorer resident at a time), and ``capped_argv`` still caps every process.
"""

from __future__ import annotations

import json
import math
import os
import random
import shutil
import subprocess
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from lab.diffusion.artifacts import ArtifactStore
from lab.diffusion.request import GenerationRequest, GenerationResult, Intent, JobState

REPO = Path(__file__).resolve().parents[1]
#: The torch/diffusers venv every GPU subprocess runs under (never ``.venv``).
DIFFUSION_PYTHON = REPO / ".venv-diffusion" / "bin" / "python"
CMMD_EMBED_HELPER = REPO / "scripts" / "_diffusion_cmmd_embed.py"

WORKER_RESULT_PREFIX = "RESULT:"


class WorkerError(RuntimeError):
    """A generation subprocess failed in a way the cell should record + skip past."""


class ScorerError(RuntimeError):
    """A scorer subprocess failed (non-zero exit / unparseable output)."""


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


def load_dotenv(path: Path | None = None) -> dict[str, str]:
    """Parse ``KEY=VALUE`` lines from the lab ``.env`` (best-effort, no expansion).

    The generation worker needs ``LAB_REDIS_URL`` (the ``gpu_lease`` mutex) and the
    HF cache pins from the lab ``.env``; this surfaces them so the subprocess env
    carries them even when the parent was launched without sourcing it.
    """
    env_path = path or (REPO / ".env")
    out: dict[str, str] = {}
    if not env_path.exists():
        return out
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key:
            out[key] = val
    return out


def subprocess_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """The environment for a GPU subprocess: current env + ``.env`` (env wins)."""
    env = dict(load_dotenv())
    env.update(os.environ)  # a value already exported takes precedence
    if extra:
        env.update(extra)
    return env


# --------------------------------------------------------------------------- #
# Peak-VRAM sampling (ADR-076 rule 4)
# --------------------------------------------------------------------------- #


class PeakVramSampler:
    """Poll ``nvidia-smi`` in a background thread, tracking peak ``memory.used``.

    Wraps a generation subprocess so the driver captures the peak VRAM the worker
    reached (the worker itself does not report it). Degrades to ``peak_mb=None``
    when ``nvidia-smi`` is absent (e.g. the CPU gate) — never raises.
    """

    def __init__(self, *, interval_s: float = 0.25, enabled: bool = True) -> None:
        self.interval_s = interval_s
        self.enabled = enabled and shutil.which("nvidia-smi") is not None
        self._peak: int | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _poll_once(self) -> int | None:
        try:
            out = subprocess.run(
                ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=5.0,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if out.returncode != 0:
            return None
        vals = [int(v) for v in out.stdout.split() if v.strip().isdigit()]
        return max(vals) if vals else None

    def _run(self) -> None:
        while not self._stop.is_set():
            mb = self._poll_once()
            if mb is not None and (self._peak is None or mb > self._peak):
                self._peak = mb
            self._stop.wait(self.interval_s)

    def __enter__(self) -> PeakVramSampler:
        if self.enabled:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    @property
    def peak_mb(self) -> int | None:
        return self._peak


# --------------------------------------------------------------------------- #
# Generation
# --------------------------------------------------------------------------- #


@dataclass(slots=True)
class SeedResult:
    """What ONE seed of a batched block produced.

    ``generate_s`` is the worker-reported, **load-excluded** generate+persist time
    for this seed (``None`` when the worker did not report per-seed timing).
    """

    seed: int
    sha: str | None = None
    image_path: Path | None = None
    generate_s: float | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.sha is not None and self.image_path is not None


@dataclass(slots=True)
class BlockOutcome:
    """The parsed result of ONE generation subprocess carrying N seeds.

    The block is the unit of *execution*; the caller still records one cell per seed
    from :attr:`results`. Timing is reported two ways, both honest:

    * :attr:`s_per_image_batched` — ``wall_s / N``, the amortized cost the sweep
      actually pays (ONE cold model load spread across N seeds). This is what the
      pre-regs' "wall-clock s/image" headline now means.
    * ``SeedResult.generate_s`` — the load-EXCLUDED per-image sampling time, when the
      worker reports it.

    :attr:`peak_vram_mb` is inherently **block-level**: the sampler polls across the
    whole subprocess, so every seed in the block shares the block's peak.
    """

    status: str  # "succeeded" | "failed"
    model_id: str
    seeds: list[int] = field(default_factory=list)
    results: list[SeedResult] = field(default_factory=list)
    wall_s: float = 0.0
    peak_vram_mb: int | None = None
    gpu_lease_held_ms: int | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "succeeded"

    @property
    def n_seeds(self) -> int:
        return len(self.seeds)

    @property
    def s_per_image_batched(self) -> float:
        """Block wall-clock amortized over its seeds (the real per-image sweep cost)."""
        return round(self.wall_s / (len(self.seeds) or 1), 3)

    def by_seed(self, seed: int) -> SeedResult | None:
        return next((r for r in self.results if r.seed == seed), None)


@dataclass(slots=True)
class GenOutcome:
    """The parsed result of one SINGLE-seed generation subprocess (EXP-081 path)."""

    status: str  # "succeeded" | "failed"
    model_id: str
    seed: int
    shas: list[str] = field(default_factory=list)
    image_paths: list[Path] = field(default_factory=list)
    wall_s: float = 0.0
    peak_vram_mb: int | None = None
    gpu_lease_held_ms: int | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "succeeded" and bool(self.image_paths)

    @property
    def first_path(self) -> Path:
        if not self.image_paths:
            raise WorkerError("generation produced no image artifact")
        return self.image_paths[0]


def _parse_worker_stdout(stdout: str) -> GenerationResult | None:
    for line in reversed(stdout.splitlines()):
        if line.startswith(WORKER_RESULT_PREFIX):
            payload = line[len(WORKER_RESULT_PREFIX) :]
            return GenerationResult.model_validate_json(payload)
    return None


def default_block_timeout_s(n_seeds: int) -> float:
    """Wall-clock budget for a block of ``n_seeds`` (matches the old flat 1800s at N=1).

    The first seed pays the cold model load; every later seed is sampling only, so the
    budget grows sub-linearly in intent but we stay generous — a timeout costs the whole
    block, and the graceful-skip path then records N failed cells.
    """
    return 1800.0 + 600.0 * max(0, n_seeds - 1)


def _align_seed_shas(result: GenerationResult, seeds: list[int]) -> list[str | None]:
    """Map ``seeds`` → sha, tolerating a worker that predates per-seed reporting.

    ``artifact_shas`` is COMPACTED (a safety-dropped image leaves no entry), so it is
    only positionally alignable when its length matches the seed count. Prefer the
    worker's index-aligned ``per_seed_shas``; fall back to positional alignment; give
    up (all ``None``) rather than silently attribute an image to the wrong seed.
    """
    per_seed = list(result.per_seed_shas)
    if len(per_seed) == len(seeds):
        return per_seed
    shas = list(result.artifact_shas)
    if len(shas) == len(seeds):
        return list(shas)
    return [None] * len(seeds)


def run_worker_multiseed(
    *,
    prompt: str,
    model_id: str,
    seeds: list[int],
    steps: int | None = None,
    width: int = 1024,
    height: int = 1024,
    intent: Intent = Intent.INTERNAL,
    gpu_wait_sec: float = 600.0,
    timeout_s: float | None = None,
    python: Path = DIFFUSION_PYTHON,
    env: dict[str, str] | None = None,
    sample_vram: bool = True,
    store: ArtifactStore | None = None,
) -> BlockOutcome:
    """Generate ONE image per seed in ``seeds`` via a SINGLE worker subprocess.

    The whole point: one process → one GPU lease → one model load → N sampled seeds,
    which is what kills the cold-load-per-image tax. ADR-076 still holds — the process
    is per-block and exits, so VRAM release stays provable.

    Never raises on a *generation* failure. A failed block returns
    ``BlockOutcome(status="failed", ...)`` whose :attr:`~BlockOutcome.results` still
    carries one :class:`SeedResult` per requested seed (each with the block's error),
    so the caller can record all N cells as failed — no silent cell loss.
    """
    if not seeds:
        raise ValueError("run_worker_multiseed requires at least one seed")
    request = GenerationRequest(
        prompt=prompt,
        model_id=model_id,
        seeds=list(seeds),
        steps=steps,
        width=width,
        height=height,
        intent=intent,
        backend="diffusers_local",
    )
    from lab.diffusion.launch import capped_argv

    cmd = capped_argv(
        [
            str(python),
            "-m",
            "lab.diffusion.worker",
            "--request-json",
            request.model_dump_json(),
            "--gpu-wait-sec",
            str(gpu_wait_sec),
        ]
    )
    budget = timeout_s if timeout_s is not None else default_block_timeout_s(len(seeds))
    run_env = env if env is not None else subprocess_env()
    resolver = store or ArtifactStore()

    def _failed(wall: float, peak: int | None, error: str, lease_ms: int | None) -> BlockOutcome:
        # Graceful skip: every requested seed still comes back as a recordable cell.
        return BlockOutcome(
            status="failed",
            model_id=model_id,
            seeds=list(seeds),
            results=[SeedResult(seed=s, error=error) for s in seeds],
            wall_s=round(wall, 3),
            peak_vram_mb=peak,
            gpu_lease_held_ms=lease_ms,
            error=error,
        )

    with PeakVramSampler(enabled=sample_vram) as vram:
        t0 = time.monotonic()
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=budget,
                env=run_env,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return _failed(
                time.monotonic() - t0,
                vram.peak_mb,
                f"worker timeout after {budget:.0f}s ({len(seeds)} seeds)",
                None,
            )
        wall = time.monotonic() - t0

    result = _parse_worker_stdout(proc.stdout)
    if result is None:
        tail = (proc.stderr or proc.stdout or "").strip()[-400:]
        return _failed(wall, vram.peak_mb, f"no RESULT line (rc={proc.returncode}): {tail}", None)
    if result.status is not JobState.SUCCEEDED:
        return _failed(
            wall,
            vram.peak_mb,
            result.error or f"worker status={result.status.value}",
            result.gpu_lease_held_ms,
        )

    seed_shas = _align_seed_shas(result, list(seeds))
    per_seed_s = list(result.per_seed_seconds)
    results: list[SeedResult] = []
    for i, seed in enumerate(seeds):
        sha = seed_shas[i]
        results.append(
            SeedResult(
                seed=seed,
                sha=sha,
                image_path=resolver.path_for(sha, "image", "png") if sha else None,
                generate_s=per_seed_s[i] if i < len(per_seed_s) else None,
                error=None if sha else "worker returned no artifact for this seed",
            )
        )
    return BlockOutcome(
        status="succeeded",
        model_id=result.model_id or model_id,
        seeds=list(seeds),
        results=results,
        wall_s=round(wall, 3),
        peak_vram_mb=vram.peak_mb,
        gpu_lease_held_ms=result.gpu_lease_held_ms,
    )


def run_worker(
    *,
    prompt: str,
    model_id: str,
    seed: int,
    steps: int | None = None,
    width: int = 1024,
    height: int = 1024,
    intent: Intent = Intent.INTERNAL,
    gpu_wait_sec: float = 600.0,
    timeout_s: float = 1800.0,
    python: Path = DIFFUSION_PYTHON,
    env: dict[str, str] | None = None,
    sample_vram: bool = True,
    store: ArtifactStore | None = None,
) -> GenOutcome:
    """Generate one image via the process-per-job worker; return a parsed outcome.

    The single-seed entry point (EXP-081's refine loop is inherently per-seed
    sequential): a len-1 :func:`run_worker_multiseed` block, flattened back to the
    :class:`GenOutcome` shape callers have always consumed.

    Never raises on a *generation* failure — a bad cell returns
    ``GenOutcome(status="failed", ...)`` so the sweep records + continues (the
    graceful-skip invariant). Raises only on a programming error in request
    construction.
    """
    block = run_worker_multiseed(
        prompt=prompt,
        model_id=model_id,
        seeds=[seed],
        steps=steps,
        width=width,
        height=height,
        intent=intent,
        gpu_wait_sec=gpu_wait_sec,
        timeout_s=timeout_s,
        python=python,
        env=env,
        sample_vram=sample_vram,
        store=store,
    )
    sr = block.results[0] if block.results else SeedResult(seed=seed, error=block.error)
    if not block.ok or not sr.ok:
        return GenOutcome(
            status="failed",
            model_id=block.model_id,
            seed=seed,
            wall_s=block.wall_s,
            peak_vram_mb=block.peak_vram_mb,
            gpu_lease_held_ms=block.gpu_lease_held_ms,
            error=block.error or sr.error or "generation failed",
        )
    assert sr.sha is not None  # sr.ok proved it
    assert sr.image_path is not None  # sr.ok proved it
    return GenOutcome(
        status="succeeded",
        model_id=block.model_id,
        seed=seed,
        shas=[sr.sha],
        image_paths=[sr.image_path],
        wall_s=block.wall_s,
        peak_vram_mb=block.peak_vram_mb,
        gpu_lease_held_ms=block.gpu_lease_held_ms,
    )


# --------------------------------------------------------------------------- #
# Scoring
# --------------------------------------------------------------------------- #


@dataclass(slots=True)
class ScoreOutcome:
    metric: str
    version: str
    axis: str
    value: float
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ScoreItem:
    """One image to score in a batch. ``id`` is echoed back to re-attribute the score.

    The caller owns the id namespace (the drivers use the seed, unique within a block);
    scores are matched by id, never by output order.
    """

    id: str
    image_path: Path
    prompt: str


@dataclass(slots=True)
class BlockScores:
    """One metric's verdicts over a block of images: id → outcome, id → error.

    Both maps are keyed by :attr:`ScoreItem.id`. An id lands in exactly one of them:
    :attr:`scores` when the scorer produced a value, :attr:`errors` when that ONE image
    failed inside an otherwise-healthy process. A whole-process failure raises
    :class:`ScorerError` instead — the caller degrades every cell in the block.

    :attr:`wall_s` is the subprocess wall-clock (ONE load + N forward passes). Scoring
    was half of EXP-080's run before batching, so the drivers record it per block rather
    than leaving the cost to be inferred by subtracting generation from the total.
    """

    scores: dict[str, ScoreOutcome] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    wall_s: float = 0.0


def default_score_timeout_s(n_items: int) -> float:
    """Wall-clock budget for scoring ``n_items`` in ONE process (600s at N=1).

    The first item pays the cold backbone load (Qwen2.5-VL-3B is the worst case); every
    later item is a warm forward pass, so the budget grows far slower than linearly —
    but stays generous, since a timeout costs the whole metric-block.
    """
    return 600.0 + 60.0 * max(0, n_items - 1)


def _parse_score_obj(obj: dict[str, Any]) -> ScoreOutcome:
    return ScoreOutcome(
        metric=str(obj["metric"]),
        version=str(obj.get("version", "")),
        axis=str(obj.get("axis", "")),
        value=float(obj["value"]),
        extra=dict(obj.get("extra") or {}),
    )


def score_block(
    *,
    metric: str,
    items: Sequence[ScoreItem],
    python: Path = DIFFUSION_PYTHON,
    env: dict[str, str] | None = None,
    timeout_s: float | None = None,
) -> BlockScores:
    """Score a whole block of images on ONE metric via a SINGLE scorer subprocess.

    The scoring analogue of :func:`run_worker_multiseed`, and for the same reason: the
    cold backbone load dominates (5 metrics x per-image processes = 5 model loads *per
    image*; measured at ~36 s/image). One process per (metric, block) loads the model
    once and scores every image through it.

    ADR-076 still holds — the process is per-(metric, block), exits after, and is
    memory-capped via :func:`~lab.diffusion.launch.capped_argv` (the cap is MANDATORY:
    an uncapped model-load subprocess has OOM-killed this box). VRAM is unchanged: still
    ONE scorer resident at a time, since metrics remain separate processes.

    Raises :class:`ScorerError` if the *process* failed (bad rc, no parseable output) —
    the caller must then record every cell in the block as failed on this metric, never
    drop them. A single bad image inside a healthy process lands in
    :attr:`BlockScores.errors` and costs only its own cell.
    """
    if not items:
        return BlockScores()
    from lab.diffusion.launch import capped_argv

    manifest = [{"id": it.id, "image": str(it.image_path), "prompt": it.prompt} for it in items]
    cmd = capped_argv(
        [
            str(python),
            "-m",
            "lab.eval.scorers.diffusion",
            "--metric",
            metric,
            "--batch-json",
            "-",  # the manifest rides on stdin — no temp file, no arg-length limit
        ]
    )
    run_env = env if env is not None else subprocess_env()
    budget = timeout_s if timeout_s is not None else default_score_timeout_s(len(items))
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            cmd,
            input=json.dumps(manifest),
            capture_output=True,
            text=True,
            timeout=budget,
            env=run_env,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ScorerError(
            f"scorer {metric!r} batch timeout after {budget:.0f}s ({len(items)} images)"
        ) from exc
    wall = time.monotonic() - t0
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip()[-400:]
        raise ScorerError(f"scorer {metric!r} batch rc={proc.returncode}: {tail}")

    out = BlockScores(wall_s=round(wall, 3))
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        id_ = str(obj.get("id", ""))
        if not id_:
            continue
        if obj.get("error") is not None:
            out.errors[id_] = str(obj["error"])[:200]
            continue
        try:
            out.scores[id_] = _parse_score_obj(obj)
        except (KeyError, TypeError, ValueError) as exc:
            out.errors[id_] = f"unparseable score line: {type(exc).__name__}: {exc}"[:200]

    seen = set(out.scores) | set(out.errors)
    missing = [it.id for it in items if it.id not in seen]
    if len(missing) == len(items):
        # Not one line came back for any item: treat as a process-level failure so the
        # caller degrades the whole block explicitly rather than inferring it.
        tail = (proc.stderr or proc.stdout or "").strip()[-400:]
        raise ScorerError(f"scorer {metric!r} batch produced no scores for any image: {tail}")
    for id_ in missing:
        out.errors[id_] = f"scorer {metric!r} returned no line for this image"
    return out


def score_image(
    *,
    metric: str,
    image_path: Path,
    prompt: str,
    python: Path = DIFFUSION_PYTHON,
    env: dict[str, str] | None = None,
    timeout_s: float = 600.0,
) -> ScoreOutcome:
    """Score one image against ``prompt`` with ``metric`` via a scorer subprocess."""
    from lab.diffusion.launch import capped_argv

    cmd = capped_argv(
        [
            str(python),
            "-m",
            "lab.eval.scorers.diffusion",
            "--metric",
            metric,
            "--image",
            str(image_path),
            "--prompt",
            prompt,
        ]
    )
    run_env = env if env is not None else subprocess_env()
    proc = subprocess.run(
        cmd, capture_output=True, text=True, timeout=timeout_s, env=run_env, check=False
    )
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip()[-400:]
        raise ScorerError(f"scorer {metric!r} rc={proc.returncode}: {tail}")
    line = next((ln for ln in reversed(proc.stdout.splitlines()) if ln.strip().startswith("{")), "")
    if not line:
        raise ScorerError(f"scorer {metric!r} produced no JSON: {proc.stdout[-200:]!r}")
    obj = json.loads(line)
    return ScoreOutcome(
        metric=str(obj["metric"]),
        version=str(obj.get("version", "")),
        axis=str(obj.get("axis", "")),
        value=float(obj["value"]),
        extra=dict(obj.get("extra") or {}),
    )


# --------------------------------------------------------------------------- #
# gen_scores persistence (best-effort; DB optional)
# --------------------------------------------------------------------------- #


def prompt_hash(prompt: str) -> str:
    """The ``gen_scores.prompt_hash`` — sha1 of the prompt (matches _common)."""
    import hashlib

    return hashlib.sha1(prompt.encode("utf-8"), usedforsecurity=False).hexdigest()


def write_gen_score(
    *,
    sha256: str,
    metric: str,
    value: float,
    metric_version: str | None,
    judge_model: str | None,
    prompt_hash_: str | None,
) -> bool:
    """Insert a ``gen_scores`` row for the artifact identified by ``sha256``.

    Best-effort: resolves ``gen_artifacts.id`` from the content address (the worker
    inserted that row) and writes the score. Any DB failure (no Postgres, scoped-cred
    denial) is swallowed and returns ``False`` — scoring persistence never blocks a
    sweep. The trace.jsonl remains the durable record either way.
    """
    try:
        from lab.core.pg_pool import pg_connection

        with pg_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT id FROM gen_artifacts WHERE sha256 = %s", (sha256,))
            row = cur.fetchone()
            if row is None:
                return False
            cur.execute(
                "INSERT INTO gen_scores "
                "(artifact_id, metric, value, metric_version, judge_model, prompt_hash) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (int(row[0]), metric, float(value), metric_version, judge_model, prompt_hash_),
            )
            conn.commit()
        return True
    except Exception:  # DB optional — never block the sweep on a score row
        return False


# --------------------------------------------------------------------------- #
# Statistics — bootstrap CIs (pure; unit-tested on synthetic data)
# --------------------------------------------------------------------------- #


def _percentile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return float("nan")
    idx = round(q * (len(sorted_vals) - 1))
    idx = max(0, min(len(sorted_vals) - 1, idx))
    return sorted_vals[idx]


def mean_ci(
    values: Sequence[float], *, n_boot: int = 1000, seed: int = 42, alpha: float = 0.05
) -> dict[str, float | None]:
    """Percentile bootstrap of the mean of ``values`` (resample with replacement)."""
    vals = [float(v) for v in values]
    if not vals:
        return {"point": None, "lo": None, "hi": None, "n": 0}
    point = sum(vals) / len(vals)
    rng = random.Random(seed)
    m = len(vals)
    boot: list[float] = []
    for _ in range(n_boot):
        sample = [vals[rng.randrange(m)] for _ in range(m)]
        boot.append(sum(sample) / m)
    boot.sort()
    return {
        "point": point,
        "lo": _percentile(boot, alpha / 2),
        "hi": _percentile(boot, 1 - alpha / 2),
        "n": m,
    }


def cluster_mean_ci(
    clusters: dict[str, list[float]],
    *,
    n_boot: int = 1000,
    seed: int = 42,
    alpha: float = 0.05,
) -> dict[str, float | None]:
    """Bootstrap the grand mean resampling the *cluster* (prompt) as the unit.

    Each prompt contributes its within-prompt mean; the bootstrap resamples prompts
    with replacement (the ADR-004 primary-cluster resample). Matches the pre-regs'
    "resample prompts as the primary cluster" CI.
    """
    keys = list(clusters)
    if not keys:
        return {"point": None, "lo": None, "hi": None, "n_clusters": 0}
    cluster_means = {k: (sum(v) / len(v) if v else 0.0) for k, v in clusters.items()}
    point = sum(cluster_means.values()) / len(keys)
    rng = random.Random(seed)
    m = len(keys)
    boot: list[float] = []
    for _ in range(n_boot):
        sample = [cluster_means[keys[rng.randrange(m)]] for _ in range(m)]
        boot.append(sum(sample) / m)
    boot.sort()
    return {
        "point": point,
        "lo": _percentile(boot, alpha / 2),
        "hi": _percentile(boot, 1 - alpha / 2),
        "n_clusters": m,
    }


def paired_delta_ci(
    per_cluster_a: dict[str, list[float]],
    per_cluster_b: dict[str, list[float]],
    *,
    n_boot: int = 1000,
    seed: int = 42,
    alpha: float = 0.05,
) -> dict[str, float | None]:
    """Bootstrap the paired delta ``mean(A) - mean(B)`` over shared prompt clusters.

    Resamples the shared prompt set with replacement (paired: the same resampled
    prompt is used for both arms), the EXP-081 headline statistic.
    """
    keys = sorted(set(per_cluster_a) & set(per_cluster_b))
    if not keys:
        return {"point": None, "lo": None, "hi": None, "n_clusters": 0}
    mean_a = {
        k: (sum(per_cluster_a[k]) / len(per_cluster_a[k]) if per_cluster_a[k] else 0.0)
        for k in keys
    }
    mean_b = {
        k: (sum(per_cluster_b[k]) / len(per_cluster_b[k]) if per_cluster_b[k] else 0.0)
        for k in keys
    }
    delta = {k: mean_a[k] - mean_b[k] for k in keys}
    point = sum(delta.values()) / len(keys)
    rng = random.Random(seed)
    m = len(keys)
    boot: list[float] = []
    for _ in range(n_boot):
        sample = [delta[keys[rng.randrange(m)]] for _ in range(m)]
        boot.append(sum(sample) / m)
    boot.sort()
    return {
        "point": point,
        "lo": _percentile(boot, alpha / 2),
        "hi": _percentile(boot, 1 - alpha / 2),
        "n_clusters": m,
    }


def pass_hat_k(correct: int, total: int, k: int) -> float:
    """Unbiased pass^k = C(correct, k) / C(total, k) (ADR-004 reliability)."""
    if total < k or correct < k:
        return 0.0
    return math.comb(correct, k) / math.comb(total, k)


def pooled_sd(values_a: Sequence[float], values_b: Sequence[float]) -> float:
    """Pooled standard deviation of two samples (EXP-081 reward-hacking guard unit)."""
    a = [float(v) for v in values_a]
    b = [float(v) for v in values_b]
    na, nb = len(a), len(b)
    if na < 2 or nb < 2:
        return 0.0
    ma, mb = sum(a) / na, sum(b) / nb
    va = sum((x - ma) ** 2 for x in a) / (na - 1)
    vb = sum((x - mb) ** 2 for x in b) / (nb - 1)
    return math.sqrt(((na - 1) * va + (nb - 1) * vb) / (na + nb - 2))


# --------------------------------------------------------------------------- #
# Config
# --------------------------------------------------------------------------- #


def load_sweep_config(path: Path) -> dict[str, Any]:
    """Load + minimally validate a diffusion sweep YAML (``experiment.slug`` req'd)."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: expected a top-level mapping")
    exp = raw.get("experiment")
    if not isinstance(exp, dict) or not exp.get("slug"):
        raise ValueError(f"{path}: missing experiment.slug")
    return raw


__all__ = [
    "CMMD_EMBED_HELPER",
    "DIFFUSION_PYTHON",
    "REPO",
    "BlockOutcome",
    "BlockScores",
    "GenOutcome",
    "PeakVramSampler",
    "ScoreItem",
    "ScoreOutcome",
    "ScorerError",
    "SeedResult",
    "WorkerError",
    "cluster_mean_ci",
    "default_block_timeout_s",
    "default_score_timeout_s",
    "load_dotenv",
    "load_sweep_config",
    "mean_ci",
    "paired_delta_ci",
    "pass_hat_k",
    "pooled_sd",
    "prompt_hash",
    "run_worker",
    "run_worker_multiseed",
    "score_block",
    "score_image",
    "subprocess_env",
    "write_gen_score",
]
