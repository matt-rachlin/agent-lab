#!/usr/bin/env python3
"""EXP-084 — dLLM as a draft/infill sub-engine (plan EXP-D4, Phase 7).

Evaluates language-diffusion models against a same-size autoregressive coder on
the ``fim-infill-v1`` code-infilling suite (``lab.tasks.fim_infill``), testing the
"Bitter Lesson" boundary: does a diffusion coder beat AR on native FIM at ≤2x
latency? (The tool-calling half of the boundary is a separate suite — see the
pre-reg.)

Lanes (models):
  * ``llada-8b-instruct-q4``   — LLaDA-8B-Instruct GGUF Q4 via llama-diffusion-cli
  * ``dream-coder-7b-q4``      — Dream-Coder-7B GGUF Q4 via llama-diffusion-cli
  * ``qwen2.5-coder:7b-instruct-q8_0`` — AR baseline (ALREADY on box, ollama)

The two dLLM lanes fail **gracefully**: if the llama.cpp diffusion binary is
absent / lacks diffusion support or the GGUF weights are not downloaded, their
cells are recorded as ``status="skipped"`` with a clear reason rather than
crashing the sweep (plan Phase 7 deliverable 3). The AR lane skips the same way
if ollama is unreachable.

Cells = model x decode-config x task x seed/temperature-resample. Per-cell we
record correctness (objective grader), tok/s, and step count; the analysis
computes pass^k (k=1,4,8) with a task-level bootstrap CI and a step-count x
latency Pareto readout for the dLLM lanes.

Invariants: wrapped in ``lab.platform.exp_persistence.ExpRun`` (incremental
trace + checkpoint + MLflow) and ``lab.platform.labjobs.Job`` (progress bar) —
enforced by the dispatch-gate lints. NO torch / diffusers imported here; the
dLLM path is a subprocess to a native binary, the AR path is an HTTP call, so
this driver imports clean in the gate venv.

  .venv/bin/python scripts/exp084_dllm_infill.py [--limit N] [--resamples 8] \
      [--gguf-dir DIR] [--steps 32,64,128] [--out analysis/exp-084] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import math
import random
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lab.diffusion.dllm import (
    PLAIN_TEMPLATE,
    DllmParams,
    DllmUnavailable,
    InfillResult,
    LlamaDiffusionCli,
    RemaskAlg,
    find_gguf,
    truncate_fill,
)

from lab.core.settings import get_settings
from lab.platform.exp_persistence import ExpRun, completed_cell_keys
from lab.tasks.fim_infill import FimTask, grade_candidate, load_fim_infill

REPO = Path(__file__).resolve().parents[1]
EXP_SLUG = "EXP-084"
AR_MODEL = "qwen2.5-coder:7b-instruct-q8_0"  # pinned AR baseline (already on box)


# --- AR baseline engine (ollama FIM) ---------------------------------------


@dataclass
class OllamaFimEngine:
    """AR baseline over ollama's native FIM (``/api/generate`` with ``suffix``).

    Implements the same ``SupportsInfill`` shape as the dLLM adapters so the
    driver treats every lane uniformly. Skips gracefully if ollama is unreachable
    or the pinned model is not pulled.
    """

    model_id: str = AR_MODEL
    base_url: str | None = None
    timeout_s: float = 300.0

    def _url(self, path: str) -> str:
        base = self.base_url or get_settings().ollama_local_url
        return base.rstrip("/") + path

    def available(self) -> str | None:
        try:
            req = urllib.request.Request(self._url("/api/tags"))  # local lab endpoint
            with urllib.request.urlopen(req, timeout=10.0) as resp:
                tags = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
            return f"ollama unreachable at {self._url('')}: {exc}"
        names = {m.get("name", "") for m in tags.get("models", [])}
        if self.model_id not in names and f"{self.model_id}:latest" not in names:
            return f"AR baseline '{self.model_id}' not pulled in ollama (run `ollama pull`)"
        return None

    def fill(self, prefix: str, suffix: str, *, params: DllmParams | None = None) -> InfillResult:
        p = params or DllmParams()
        body = json.dumps(
            {
                "model": self.model_id,
                "prompt": prefix,
                "suffix": suffix,
                "stream": False,
                "options": {
                    "temperature": p.temperature,
                    "num_predict": p.n_predict,
                    **({"seed": p.seed} if p.seed is not None else {}),
                },
            }
        ).encode("utf-8")
        req = urllib.request.Request(  # local lab endpoint
            self._url("/api/generate"), data=body, headers={"Content-Type": "application/json"}
        )
        t0 = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
            raise DllmUnavailable(f"ollama request failed for '{self.model_id}': {exc}") from exc
        wall_s = time.monotonic() - t0
        text = str(payload.get("response", ""))
        toks = int(payload.get("eval_count", len(text.split())))
        eval_ns = float(payload.get("eval_duration", 0.0))
        tok_s = (toks / (eval_ns / 1e9)) if eval_ns > 0 else (toks / wall_s if wall_s > 0 else 0.0)
        return InfillResult(
            text=text,
            raw_stdout=json.dumps(payload)[:2000],
            tokens_out=toks,
            wall_s=wall_s,
            tok_per_s=tok_s,
            steps=0,  # AR: no denoising steps
            backend="ollama",
            model=self.model_id,
        )

    def draft(self, prompt: str, *, params: DllmParams | None = None) -> InfillResult:
        return self.fill(prompt, "", params=params)


# --- lane / cell matrix ----------------------------------------------------


@dataclass
class Lane:
    """One (model, decode-config) arm with its engine and skip status."""

    model_id: str
    kind: str  # "dllm" | "ar"
    config_name: str
    params: DllmParams
    engine: Any  # SupportsInfill (dLLM adapter or OllamaFimEngine)
    skip_reason: str | None = None


@dataclass(frozen=True)
class Cell:
    """One unit of work: a lane x task x resample seed."""

    model_id: str
    kind: str
    config_name: str
    task_id: str
    seed: int
    steps: int


def _step_configs(steps_list: list[int]) -> list[tuple[str, int]]:
    """Named decode configs for the dLLM step-count Pareto sweep."""
    return [(f"steps{n}", n) for n in steps_list]


def build_lanes(
    gguf_dir: Path,
    steps_list: list[int],
    *,
    temperature: float,
    block_length: int,
    max_length: int = 32,
    probe: bool = True,
) -> list[Lane]:
    """Construct every (model, config) lane with its engine + skip status.

    dLLM lanes get one config per step count (the Pareto sweep). The AR lane is a
    single config (no denoising steps). ``probe`` runs the one-time binary
    diffusion-support check for the dLLM lanes; disable it in unit tests.
    """
    lanes: list[Lane] = []

    # Template choice is EMPIRICAL, not from docs (see dllm.PLAIN_TEMPLATE):
    # Dream-Coder-v0-Instruct carries the Qwen FIM sentinels in its vocab but is
    # not FIM-sentinel-trained — a sentinel prompt yields markdown prose, while
    # plain prefix continuation reproduces the hole exactly. LLaDA keeps its
    # (unverifiable) template because its only on-box GGUF cannot load at all.
    dllm_specs = [
        # llada-8b-instruct-q4 DROPPED (2026-07-23, deviation from the pre-reg's 2-dLLM
        # design): its only on-box GGUF declares arch "diffuse" and fails llama_model_load
        # (rc=1) at generation time — NOT caught by engine.available()'s probe, so its 50+
        # consecutive load-failures fast-bail the whole sweep before the working lanes run.
        # Dream-Coder is the loadable dLLM lane; the dLLM-vs-AR comparison runs on it alone.
        ("dream-coder-7b-q4", PLAIN_TEMPLATE, ("*Dream*Coder*Q4*.gguf", "*dream*coder*q4*.gguf")),
    ]
    for model_id, template, patterns in dllm_specs:
        model_path = find_gguf(gguf_dir, *patterns)
        for cfg_name, n_steps in _step_configs(steps_list):
            params = DllmParams(
                steps=n_steps,
                block_length=block_length,
                max_length=max_length,
                algorithm=RemaskAlg.LOW_CONFIDENCE,
                temperature=temperature,
            )
            engine = LlamaDiffusionCli(
                model_id=model_id,
                model_path=model_path,
                fim_template=template,
                default_params=params,
            )
            reason = engine.available(probe_binary=probe)
            lanes.append(
                Lane(
                    model_id=model_id,
                    kind="dllm",
                    config_name=cfg_name,
                    params=params,
                    engine=engine,
                    skip_reason=reason,
                )
            )

    ar_engine = OllamaFimEngine()
    ar_params = DllmParams(steps=0, temperature=temperature)
    lanes.append(
        Lane(
            model_id=AR_MODEL,
            kind="ar",
            config_name="ar-fim",
            params=ar_params,
            engine=ar_engine,
            skip_reason=ar_engine.available(),
        )
    )
    return lanes


def build_cells(lanes: list[Lane], tasks: list[FimTask], seeds: list[int]) -> list[Cell]:
    """The full model x config x task x seed matrix (pure — unit-testable)."""
    cells: list[Cell] = []
    for lane in lanes:
        for task in tasks:
            for seed in seeds:
                cells.append(
                    Cell(
                        model_id=lane.model_id,
                        kind=lane.kind,
                        config_name=lane.config_name,
                        task_id=task.task_id,
                        seed=seed,
                        steps=lane.params.steps,
                    )
                )
    return cells


# --- pass^k + bootstrap ----------------------------------------------------


def pass_hat_k(correct: int, total: int, k: int) -> float:
    """Unbiased pass^k = P(k samples drawn w/o replacement are ALL correct).

    = C(correct, k) / C(total, k). Reliability semantics (ADR-004): all k
    attempts must succeed. pass^1 reduces to correct/total.
    """
    if total < k or correct < k:
        return 0.0
    return math.comb(correct, k) / math.comb(total, k)


def _bootstrap_pass_k(
    per_task: dict[str, tuple[int, int]], k: int, *, n_resamples: int, seed: int
) -> dict[str, float | None]:
    """Task-level percentile bootstrap of mean pass^k over tasks."""
    task_ids = list(per_task)
    if not task_ids:
        return {"point": None, "lo": None, "hi": None}
    point = sum(pass_hat_k(*per_task[t], k) for t in task_ids) / len(task_ids)
    rng = random.Random(seed)
    vals: list[float] = []
    m = len(task_ids)
    for _ in range(n_resamples):
        sample = rng.choices(task_ids, k=m)
        vals.append(sum(pass_hat_k(*per_task[t], k) for t in sample) / m)
    vals.sort()
    return {
        "point": point,
        "lo": vals[int(0.025 * (len(vals) - 1))],
        "hi": vals[int(0.975 * (len(vals) - 1))],
    }


# --- main sweep ------------------------------------------------------------


def _run_cell(
    lane_by_key: dict[tuple[str, str], Lane], cell: Cell, task: FimTask
) -> dict[str, Any]:
    """Execute one cell (or record its skip); returns the trace record."""
    lane = lane_by_key[(cell.model_id, cell.config_name)]
    base: dict[str, Any] = {
        "task_slug": cell.task_id,
        "category": task.category.value,
        "seed": cell.seed,
        "model": cell.model_id,
        "config": cell.config_name,
        "kind": cell.kind,
        "steps": cell.steps,
    }
    if lane.skip_reason is not None:
        base.update(status="skipped", verified=False, error=lane.skip_reason)
        return base
    params = lane.params.with_(seed=cell.seed)
    t0 = time.monotonic()
    try:
        res: InfillResult = lane.engine.fill(task.prefix, task.suffix, params=params)
    except DllmUnavailable as exc:
        base.update(status="skipped", verified=False, error=str(exc))
        return base
    except Exception as exc:  # a bad cell must not kill the sweep
        base.update(
            status="error",
            verified=False,
            error=f"{type(exc).__name__}: {exc}"[:300],
            wall_s=round(time.monotonic() - t0, 3),
        )
        return base
    # A dLLM fills a fixed-length trailing mask span, so it over-runs the hole and
    # keeps generating to spend its budget (verified on-box). Grade the trimmed
    # span, but keep the raw generation in the trace so a human can audit it.
    fill = truncate_fill(res.text, task.suffix) if lane.kind == "dllm" else res.text
    grade = grade_candidate(task, fill)
    base.update(
        status="ok",
        verified=grade.passed,
        correct=grade.passed,
        grade_reason=grade.reason[:200],
        tok_per_s=round(res.tok_per_s, 2),
        tokens_out=res.tokens_out,
        wall_s=round(res.wall_s, 3),
        fill_preview=fill[:120],
        raw_preview=res.text[:200],
    )
    return base


def _aggregate(records: list[dict[str, Any]], *, n_resamples: int, seed: int) -> dict[str, Any]:
    """pass^k + tok/s + Pareto readout per (model, config) arm."""
    arms: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in records:
        arms.setdefault((r["model"], r["config"]), []).append(r)

    out: dict[str, Any] = {"arms": {}}
    for (model, config), rs in arms.items():
        scored = [r for r in rs if r.get("status") == "ok"]
        skipped = sum(1 for r in rs if r.get("status") == "skipped")
        per_task: dict[str, tuple[int, int]] = {}
        for r in scored:
            c, n = per_task.get(r["task_slug"], (0, 0))
            per_task[r["task_slug"]] = (c + (1 if r.get("correct") else 0), n + 1)
        tok_s = [r["tok_per_s"] for r in scored if "tok_per_s" in r]
        wall = [r["wall_s"] for r in scored if "wall_s" in r]
        arm = {
            "n_cells": len(rs),
            "n_scored": len(scored),
            "n_skipped": skipped,
            "n_tasks": len(per_task),
            "steps": rs[0].get("steps"),
            "kind": rs[0].get("kind"),
            "pass_k": {
                str(k): _bootstrap_pass_k(per_task, k, n_resamples=n_resamples, seed=seed)
                for k in (1, 4, 8)
            },
            "tok_per_s_mean": round(sum(tok_s) / len(tok_s), 2) if tok_s else None,
            "latency_s_mean": round(sum(wall) / len(wall), 3) if wall else None,
        }
        out["arms"][f"{model}::{config}"] = arm
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int, default=None, help="cap tasks (smoke)")
    ap.add_argument("--resamples", type=int, default=8, help="seeds/temperature resamples per task")
    ap.add_argument("--temperature", type=float, default=0.2, help="resample temperature (>0)")
    ap.add_argument("--block-length", type=int, default=32, help="LLaDA block length")
    ap.add_argument(
        "--max-length",
        type=int,
        default=32,
        help=(
            "total sequence length (-ub): the CLI masks [n_input, max_length), so the "
            "generated span is max_length - n_input. Must be a multiple of --block-length "
            "and divide --steps evenly (GGML_ASSERTs)"
        ),
    )
    ap.add_argument(
        "--steps",
        type=str,
        default="32,64,128,256",
        help="comma-separated dLLM step counts for the Pareto sweep",
    )
    ap.add_argument("--boot", type=int, default=1000, help="bootstrap resamples")
    ap.add_argument("--seed", type=int, default=42, help="bootstrap RNG seed")
    ap.add_argument(
        "--gguf-dir",
        type=Path,
        default=None,
        help="dir to discover LLaDA/Dream-Coder GGUFs (default: settings.diffusion_hf_cache)",
    )
    ap.add_argument("--out", type=Path, default=REPO / "analysis" / "exp-084")
    ap.add_argument(
        "--no-resume",
        action="store_true",
        help="re-run every cell even if --out holds completed ones",
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="build the matrix + report lane availability without generating (preflight)",
    )
    args = ap.parse_args()

    steps_list = [int(s) for s in args.steps.split(",") if s.strip()]
    gguf_dir = args.gguf_dir or get_settings().diffusion_hf_cache
    tasks = load_fim_infill()
    if args.limit:
        tasks = tasks[: args.limit]
    seeds = list(range(args.resamples))

    lanes = build_lanes(
        gguf_dir,
        steps_list,
        temperature=args.temperature,
        block_length=args.block_length,
        max_length=args.max_length,
    )
    lane_by_key = {(la.model_id, la.config_name): la for la in lanes}
    cells = build_cells(lanes, tasks, seeds)
    if not args.no_resume:
        _done = completed_cell_keys(args.out, ("model", "config", "task_slug", "seed"))
        if _done:
            _n = len(cells)
            cells = [
                c
                for c in cells
                if (str(c.model_id), str(c.config_name), str(c.task_id), str(c.seed)) not in _done
            ]
            print(
                f"  resume: {_n - len(cells)} cells complete — {len(cells)} remaining", flush=True
            )

    print(
        f"EXP-084 preflight: {len(tasks)} tasks x {len(lanes)} lanes x {len(seeds)} seeds "
        f"= {len(cells)} cells",
        flush=True,
    )
    for la in lanes:
        state = "SKIP" if la.skip_reason else "ready"
        print(
            f"  [{state}] {la.model_id}::{la.config_name}"
            f"{' — ' + la.skip_reason if la.skip_reason else ''}",
            flush=True,
        )

    if args.dry_run:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "preflight.json").write_text(
            json.dumps(
                {
                    "n_tasks": len(tasks),
                    "n_cells": len(cells),
                    "lanes": [
                        {"model": la.model_id, "config": la.config_name, "skip": la.skip_reason}
                        for la in lanes
                    ],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return 0

    task_by_id = {t.task_id: t for t in tasks}
    records: list[dict[str, Any]] = []
    args.out.mkdir(parents=True, exist_ok=True)

    with ExpRun(
        total_cells=len(cells),
        exp_slug=EXP_SLUG,
        out_dir=args.out,
        run_label=(f"dllm-infill lanes={len(lanes)} tasks={len(tasks)} seeds={len(seeds)}"),
        params={
            "suite": "fim-infill-v1",
            "ar_baseline": AR_MODEL,
            "steps_sweep": steps_list,
            "resamples": args.resamples,
            "temperature": args.temperature,
            "block_length": args.block_length,
            "max_length": args.max_length,
            "gguf_dir": str(gguf_dir),
            "pre_reg": "docs/exp/EXP-084-dllm-draft-infill.md",
        },
        mlflow_experiment_name=EXP_SLUG,
    ) as run:
        run.set_tag("tier", "L1-local")
        run.set_tag("family", "language-diffusion")
        for cell in cells:
            rec = _run_cell(lane_by_key, cell, task_by_id[cell.task_id])
            run.record_cell(rec)
            records.append(rec)

        summary = _aggregate(records, n_resamples=args.boot, seed=args.seed)
        summary["exp"] = EXP_SLUG
        summary["n_cells"] = len(cells)
        for key, arm in summary["arms"].items():
            p1 = arm["pass_k"]["1"]["point"]
            if p1 is not None:
                run.log_metric(f"pass1::{key}", float(p1))
        run.write_final(summary)
        (args.out / "summary.json").write_text(
            json.dumps(summary, indent=2, default=str), encoding="utf-8"
        )

    _print_report(summary)
    return 0


def _print_report(summary: dict[str, Any]) -> None:
    print("\n" + "=" * 64, flush=True)
    print(f"{EXP_SLUG} results — {summary.get('n_cells')} cells", flush=True)
    for key, arm in summary["arms"].items():
        p1 = arm["pass_k"]["1"]
        pt = f"{p1['point']:.3f}" if p1["point"] is not None else "n/a"
        print(
            f"  {key:44s} pass^1={pt} tok/s={arm['tok_per_s_mean']} "
            f"lat={arm['latency_s_mean']} skipped={arm['n_skipped']}",
            flush=True,
        )
    print("=" * 64, flush=True)


# Keep a module-level reference so the lint's loop-scan + the analysis path are
# both statically discoverable; also silences "unused" for helper closures.
_HELPERS: tuple[Callable[..., Any], ...] = (pass_hat_k, build_cells, build_lanes)

if __name__ == "__main__":
    raise SystemExit(main())
