# CONTAINER_SPEC: conf/agents/with-lean.yaml
"""EXP-060 ULTRA-LOW-BIT QUALITY-VS-VRAM runner.

Compares four model variants on a subset of the EXP-046c paired
corpus (miniF2F-paired, contamination-checked by EXP-046c):

    S1 = microsoft/bitnet-b1.58-2B-4T   native 1.58-bit  ~1.2 GB GPU
    S2 = llama3.1-8b IQ1_S              post-training    ~2 GB GPU
    S3 = llama3.3-70b IQ1_S             post-training    ~19 GB CPU
    S4 = deepseek-r1-7b Q4_K_M          F-038 baseline   ~5 GB GPU

Pre-reg: ``docs/exp/EXP-060-ultra-low-bit-quality-vs-vram.md``.
Corpus: ``analysis/exp-046/probe-corpus.jsonl`` (n=400 paired rows);
this EXP takes a stratified n=40 subsample (10/stratum x 4 strata,
the `other` stratum excluded for parity with EXP-059).

H1 (primary gate) per the pre-reg::

    pass^k(S1) - pass^k(S2) > 0  AND  CI_lower(Δ) > 0
    on the orig arm at iso-VRAM (~2 GB)
    (B=5000 paired bootstrap, paired-by-row_id)

H2 (gate): S3 clears the F-038 deployable floor::

    pass^k(S3) > 0.55  AND  CI_lower(pass^k(S3)) > 0.50

H3-H5 observational: quality-vs-VRAM curve, inference speed by
system, paraphrase sensitivity by system.

All four systems are reached via the lab-litellm proxy under their
respective aliases (added in conf/serving/litellm-config.yaml
pre-flight). The agent container calls lab_completion + model_id
exactly as for any litellm-aliased model — no in-container
inference engine code.

Mandatory invariants (the lab-dispatch wrapper REFUSES otherwise):
    * ADR-039: ``# CONTAINER_SPEC:`` header at line 1 + spec file exists.
    * ExpRun: wrap cell loop, ``record_cell`` per cell.
    * labjobs: use ExpRun's card via ``run.job`` for progress.

Resume-from-trace + fast-bail guard lifted from
``scripts/exp059_iterated_debate.py``.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from exp046_theorem_prover import (
    DEFAULT_LITELLM_URL,
    DEFAULT_RETRIES,
    LEAN_TIMEOUT_SEC,
    PARALLELISM,
    RETRIEVAL_TOP_K,
    TEMPERATURE,
    Task,
    _assemble_for_lean,
    _bootstrap_paired_ci,
    _build_prompt,
    _call_model,
    _extract_proof_block,
    _retrieve_mathlib_context,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
CORPUS_PATH = REPO_ROOT / "analysis" / "exp-046" / "probe-corpus.jsonl"
OUT_DIR = REPO_ROOT / "analysis" / "exp-060"
OUT_PATH = OUT_DIR / "probe-result.json"

# Per pre-reg §Setup §Systems — model aliases as configured in litellm.
SYSTEM_S1_BITNET = "bitnet-1.58-2b"
SYSTEM_S2_LLAMA8B_IQ1 = "llama3.1-8b-iq1"
SYSTEM_S3_LLAMA70B_IQ1 = "llama3.3-70b-iq1"
SYSTEM_S4_BASELINE = "deepseek-r1-7b"
ALL_SYSTEMS: tuple[str, ...] = (
    SYSTEM_S1_BITNET,
    SYSTEM_S2_LLAMA8B_IQ1,
    SYSTEM_S3_LLAMA70B_IQ1,
    SYSTEM_S4_BASELINE,
)

ARM_ORIG = "orig"
ARM_PARAPHRASE = "paraphrase_informal"
ALL_ARMS: tuple[str, ...] = (ARM_ORIG, ARM_PARAPHRASE)

# Per pre-reg §Setup §Matrix
DEFAULT_STRATA: tuple[str, ...] = ("algebra", "competition", "induction", "numbertheory")
DEFAULT_PER_STRATUM = 10
DEFAULT_N_SEEDS = 4
DEFAULT_BOOTSTRAP_B = 5000
SUBSAMPLE_SEED = 20260625

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


@dataclass(frozen=True)
class Pair:
    row_id: str
    task_slug: str
    category: str
    orig: Task
    paraphrase: Task


@dataclass
class CellResult:
    """One (row, system, arm, seed) outcome."""

    row_id: str
    task_slug: str
    seed: int
    category: str
    system: str
    arm: str
    verified: bool
    status: str
    elapsed_ms: int
    proof: str = ""
    error: str | None = None
    lm_calls: int = 0


def _load_prior_cells(
    paths: list[Path], *, valid_systems: set[str], valid_arms: set[str]
) -> tuple[list[CellResult], set[tuple[str, str, str, int]]]:
    """Read prior trace JSONL(s); dedup by ``(row_id, system, arm, seed)``.

    First-write-wins. Legacy traces lacking ``row_id`` or ``system`` are
    rejected — EXP-060 traces always carry both.
    """
    done: dict[tuple[str, str, str, int], CellResult] = {}
    dup_count = 0
    legacy_skipped = 0
    for path in paths:
        if not path.exists():
            raise SystemExit(f"--resume-from-trace: file not found: {path}")
        with path.open(encoding="utf-8") as f:
            for raw in f:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    obj = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if obj.get("_event"):
                    continue
                row_id = obj.get("row_id")
                system = obj.get("system")
                arm = obj.get("arm")
                seed = obj.get("seed")
                if not isinstance(row_id, str) or not isinstance(system, str):
                    legacy_skipped += 1
                    continue
                if (
                    system not in valid_systems
                    or arm not in valid_arms
                    or not isinstance(seed, int)
                ):
                    continue
                key = (row_id, system, arm, seed)
                if key in done:
                    dup_count += 1
                    continue
                done[key] = CellResult(
                    row_id=row_id,
                    task_slug=str(obj.get("task_slug", "?")),
                    seed=seed,
                    category=str(obj.get("category", "?")),
                    system=system,
                    arm=arm,
                    verified=bool(obj.get("verified", False)),
                    status=str(obj.get("status", "unknown")),
                    elapsed_ms=int(obj.get("elapsed_ms", 0)),
                    proof=str(obj.get("proof", "")),
                    error=obj.get("error"),
                    lm_calls=int(obj.get("lm_calls", 0)),
                )
    if legacy_skipped:
        raise SystemExit(
            f"--resume-from-trace: {legacy_skipped} record(s) lacked 'row_id'/'system'"
        )
    if dup_count:
        print(
            f"[exp060] resume: dropped {dup_count} duplicate cell record(s) (first-write-wins)",
            file=sys.stderr,
        )
    return list(done.values()), set(done.keys())


def _task_from_corpus_entry(slug: str, category: str, blob: dict[str, Any]) -> Task:
    return Task(
        slug=slug,
        category=category,
        formal_statement=str(blob.get("formal_statement", "")),
        header=str(blob.get("header", "")),
        informal_stmt=str(blob.get("informal", "")),
        informal_proof="",
    )


def _load_corpus(path: Path) -> list[Pair]:
    pairs: list[Pair] = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"corpus parse error at {path}:{line_no}: {exc}") from exc
        slug = str(row.get("task_slug") or row.get("slug") or f"row-{line_no}")
        category = str(row.get("category") or row.get("stratum") or "?")
        row_id = f"row{len(pairs):04d}"
        orig_blob = row.get("orig") or {}
        perturbed = row.get("perturbed") or {}
        para_blob = perturbed.get("paraphrase_informal") or {}
        pairs.append(
            Pair(
                row_id=row_id,
                task_slug=slug,
                category=category,
                orig=_task_from_corpus_entry(slug, category, orig_blob),
                paraphrase=_task_from_corpus_entry(slug, category, para_blob),
            )
        )
    return pairs


def _stratified_subsample(
    pairs: list[Pair], *, per_stratum: int, strata: tuple[str, ...], seed: int
) -> list[Pair]:
    """Deterministic stratified subsample: ``per_stratum`` rows per stratum."""
    by_cat: dict[str, list[Pair]] = {}
    for p in pairs:
        by_cat.setdefault(p.category, []).append(p)
    rng = random.Random(seed)
    out: list[Pair] = []
    for cat in strata:
        pool = by_cat.get(cat, [])
        if len(pool) < per_stratum:
            logger.warning(
                "stratum %s has %d rows; asked for %d. Using all available.",
                cat,
                len(pool),
                per_stratum,
            )
            out.extend(pool)
            continue
        pool_sorted = sorted(pool, key=lambda p: p.row_id)
        rng.shuffle(pool_sorted)
        out.extend(pool_sorted[:per_stratum])
    return out


def _run_cell(
    *,
    url: str,
    key: str,
    system_model: str,
    row_id: str,
    task: Task,
    arm: str,
    seed: int,
    context: list[str],
    retries: int,
) -> CellResult:
    """Single (row, system, arm, seed) cell. Same shape across all four
    systems — only ``system_model`` differs (litellm-routed). Mirrors
    F-038 / EXP-046c's cell shape so per-system pass^k is apples-to-
    apples-comparable."""
    from lab.agent.tools.lean_check import lean_check

    t0 = time.monotonic()
    proof_response, model_err = _call_model(
        url=url,
        key=key,
        model=system_model,
        prompt=_build_prompt(task, context),
        seed=seed,
        retries=retries,
    )
    if model_err:
        return CellResult(
            row_id=row_id,
            task_slug=task.slug,
            seed=seed,
            category=task.category,
            system=system_model,
            arm=arm,
            verified=False,
            status="model_error",
            elapsed_ms=int(1000 * (time.monotonic() - t0)),
            error=model_err,
            lm_calls=1,
        )
    proof = _extract_proof_block(proof_response)
    full_theorem = _assemble_for_lean(task=task, model_emit=proof)
    result = lean_check(theorem=full_theorem, proof="", timeout_sec=LEAN_TIMEOUT_SEC)
    return CellResult(
        row_id=row_id,
        task_slug=task.slug,
        seed=seed,
        category=task.category,
        system=system_model,
        arm=arm,
        verified=bool(result.get("verified")),
        status=str(result.get("status", "unknown")),
        elapsed_ms=int(1000 * (time.monotonic() - t0)),
        proof=proof,
        error=result.get("reason"),
        lm_calls=1,
    )


def _pass_at_k_per_row_per_system(
    cells: list[CellResult], *, system: str, arm: str
) -> dict[str, float]:
    """pass^k = OR-over-seeds per row, restricted to one (system, arm)."""
    by_row: dict[str, list[bool]] = {}
    for c in cells:
        if c.system != system or c.arm != arm:
            continue
        by_row.setdefault(c.row_id, []).append(c.verified)
    return {row: (1.0 if any(v) else 0.0) for row, v in by_row.items()}


def _h1_verdict(delta_mean: float, ci_lo: float) -> str:
    """H1 PASS iff Δ > 0 AND CI_lower(Δ) > 0; the sign IS the gate.
    INCONCLUSIVE if Δ > 0 but CI brackets 0; FAIL otherwise."""
    import math

    if math.isnan(delta_mean) or math.isnan(ci_lo):
        return "INCONCLUSIVE"
    if delta_mean > 0.0 and ci_lo > 0.0:
        return "PASS"
    if delta_mean > 0.0 and ci_lo <= 0.0:
        return "INCONCLUSIVE"
    return "FAIL"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--corpus", type=Path, default=CORPUS_PATH)
    p.add_argument("--out", type=Path, default=OUT_PATH)
    p.add_argument(
        "--systems",
        nargs="+",
        default=list(ALL_SYSTEMS),
        help=(
            "Which litellm model aliases to run. Defaults to S1-S4 per the "
            "pre-reg. Override to skip systems (e.g. drop S3 if 70B CPU is "
            "too slow)."
        ),
    )
    p.add_argument("--n-seeds", type=int, default=DEFAULT_N_SEEDS)
    p.add_argument("--per-stratum", type=int, default=DEFAULT_PER_STRATUM)
    p.add_argument("--strata", nargs="+", default=list(DEFAULT_STRATA))
    p.add_argument("--bootstrap-B", type=int, default=DEFAULT_BOOTSTRAP_B)
    p.add_argument("--parallelism", type=int, default=PARALLELISM)
    p.add_argument("--retries", type=int, default=DEFAULT_RETRIES)
    p.add_argument(
        "--smoke",
        action="store_true",
        help="2 rows x 2 seeds x all systems x all arms for end-to-end validation",
    )
    p.add_argument(
        "--resume-from-trace",
        type=Path,
        action="append",
        default=None,
        dest="resume_traces",
        help="prior trace JSONL to merge; repeat to chain multiple relays",
    )
    p.add_argument(
        "--fast-bail-error-threshold",
        type=int,
        default=50,
        help="halt if >=N cells share the same error prefix (first 80 chars). 0 disables.",
    )
    args = p.parse_args(argv)

    key = os.environ.get("LAB_LITELLM_KEY", "").strip()
    if not key:
        print("ERROR: LAB_LITELLM_KEY env var not set", file=sys.stderr)
        return 2
    url = os.environ.get("LAB_LITELLM_URL", DEFAULT_LITELLM_URL)

    if not args.corpus.exists():
        print(f"ERROR: corpus not found at {args.corpus}", file=sys.stderr)
        return 2

    pairs_all = _load_corpus(args.corpus)
    if args.smoke:
        pairs = pairs_all[:2]
        seeds = [0, 1]
    else:
        pairs = _stratified_subsample(
            pairs_all,
            per_stratum=args.per_stratum,
            strata=tuple(args.strata),
            seed=SUBSAMPLE_SEED,
        )
        seeds = list(range(args.n_seeds))

    systems = list(args.systems)
    total_cells = len(pairs) * len(ALL_ARMS) * len(systems) * len(seeds)
    print(
        f"[exp060] systems={systems} rows={len(pairs)} arms={list(ALL_ARMS)} "
        f"seeds={seeds} cells={total_cells}",
        file=sys.stderr,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)

    prior_cells: list[CellResult] = []
    done_keys: set[tuple[str, str, str, int]] = set()
    if args.resume_traces:
        prior_cells, done_keys = _load_prior_cells(
            args.resume_traces, valid_systems=set(systems), valid_arms=set(ALL_ARMS)
        )
        print(
            f"[exp060] resume: loaded {len(prior_cells)} prior cells; "
            f"{total_cells - len(done_keys)} new cells to run",
            file=sys.stderr,
        )

    # Pre-fetch retrieval context once per pair (invariant across arms).
    contexts: dict[str, list[str]] = {}
    for pair in pairs:
        contexts[pair.task_slug] = _retrieve_mathlib_context(
            pair.orig.formal_statement[:500] or pair.task_slug,
            top_k=RETRIEVAL_TOP_K,
        )

    from lab.platform.exp_persistence import ExpRun

    exp_run = ExpRun(
        exp_slug="EXP-060",
        out_dir=args.out.parent,
        run_label=f"systems={systems} rows={len(pairs)} seeds={seeds}",
        params={
            "systems": systems,
            "n_rows": len(pairs),
            "n_seeds": len(seeds),
            "k_implied": len(seeds),
            "arms": list(ALL_ARMS),
            "parallelism": args.parallelism,
            "retries": args.retries,
            "bootstrap_b": args.bootstrap_B,
            "temperature": TEMPERATURE,
            "lean_timeout_sec": LEAN_TIMEOUT_SEC,
            "retrieval_top_k": RETRIEVAL_TOP_K,
            "subsample_seed": SUBSAMPLE_SEED,
            "per_stratum": args.per_stratum,
            "strata": list(args.strata),
            "corpus_path": str(args.corpus),
            "pre_reg": "docs/exp/EXP-060-ultra-low-bit-quality-vs-vram.md",
        },
    )

    t0 = time.monotonic()
    cells: list[CellResult] = list(prior_cells)
    cell_idx = len(prior_cells)
    # Fast-bail guard (lifted from exp059_iterated_debate).
    error_prefix_counter: Counter[str] = Counter()
    bail_threshold = args.fast_bail_error_threshold
    bail_triggered_prefix: str | None = None

    with exp_run:
        job = exp_run.job
        bar = job.bar("cells", total=total_cells) if job is not None else None
        if cell_idx and bar is not None:
            bar.update(cell_idx, message=f"resumed +{cell_idx}")
        with ThreadPoolExecutor(max_workers=args.parallelism, thread_name_prefix="exp060") as ex:
            futs: dict[Any, tuple[str, str, str, str, int]] = {}
            for pair in pairs:
                for arm_name in ALL_ARMS:
                    task = pair.orig if arm_name == ARM_ORIG else pair.paraphrase
                    for sys_name in systems:
                        for s in seeds:
                            if (pair.row_id, sys_name, arm_name, s) in done_keys:
                                continue
                            fut = ex.submit(
                                _run_cell,
                                url=url,
                                key=key,
                                system_model=sys_name,
                                row_id=pair.row_id,
                                task=task,
                                arm=arm_name,
                                seed=s,
                                context=contexts[pair.task_slug],
                                retries=args.retries,
                            )
                            futs[fut] = (pair.row_id, pair.task_slug, sys_name, arm_name, s)
            for fut in as_completed(futs):
                row_id_, slug, sys_name, arm_name, seed_val = futs[fut]
                try:
                    cell = fut.result()
                except Exception as exc:
                    cell = CellResult(
                        row_id=row_id_,
                        task_slug=slug,
                        seed=seed_val,
                        category="?",
                        system=sys_name,
                        arm=arm_name,
                        verified=False,
                        status="future_error",
                        elapsed_ms=0,
                        error=f"{type(exc).__name__}: {exc}",
                    )
                cells.append(cell)
                exp_run.record_cell(
                    {
                        "row_id": cell.row_id,
                        "task_slug": cell.task_slug,
                        "seed": cell.seed,
                        "system": cell.system,
                        "arm": cell.arm,
                        "category": cell.category,
                        "verified": cell.verified,
                        "status": cell.status,
                        "elapsed_ms": cell.elapsed_ms,
                        "error": cell.error,
                        "proof": cell.proof,
                        "lm_calls": cell.lm_calls,
                    }
                )
                cell_idx += 1
                if bar is not None and (cell_idx % 5 == 0 or cell_idx == total_cells):
                    bar.update(cell_idx, message=f"{cell.system}/{cell.arm}/{cell.row_id}")
                if cell_idx % 50 == 0:
                    elapsed = time.monotonic() - t0
                    print(
                        f"[exp060] {cell_idx}/{total_cells} elapsed={elapsed:.0f}s",
                        file=sys.stderr,
                    )
                if bail_threshold > 0 and cell.error and not cell.verified:
                    prefix = cell.error[:80]
                    error_prefix_counter[prefix] += 1
                    if error_prefix_counter[prefix] >= bail_threshold:
                        bail_triggered_prefix = prefix
                        print(
                            f"[exp060] FAST-BAIL: {error_prefix_counter[prefix]} cells share "
                            f"error prefix {prefix!r}; cancelling remaining work.",
                            file=sys.stderr,
                        )
                        cancelled = sum(1 for f in futs if f.cancel())
                        print(f"[exp060] cancelled {cancelled} pending futures", file=sys.stderr)
                        break
        wall = time.monotonic() - t0

        # Per-(system, arm) pass^k.
        pk: dict[tuple[str, str], dict[str, float]] = {}
        for sys_name in systems:
            for arm_name in ALL_ARMS:
                pk[(sys_name, arm_name)] = _pass_at_k_per_row_per_system(
                    cells, system=sys_name, arm=arm_name
                )

        def _arm_summary(pk_map: dict[str, float]) -> dict[str, float]:
            vals = list(pk_map.values())
            m, lo, hi = _bootstrap_paired_ci(vals, b=args.bootstrap_B)
            return {"n_rows": float(len(vals)), "pass_at_k": m, "ci_lo": lo, "ci_hi": hi}

        arm_summary: dict[str, dict[str, dict[str, float]]] = {}
        for sys_name in systems:
            arm_summary[sys_name] = {arm: _arm_summary(pk[(sys_name, arm)]) for arm in ALL_ARMS}

        # H1 (primary): S1 vs S2 on orig.
        h1: dict[str, Any] = {}
        if SYSTEM_S1_BITNET in systems and SYSTEM_S2_LLAMA8B_IQ1 in systems:
            common = sorted(
                set(pk[(SYSTEM_S1_BITNET, ARM_ORIG)]) & set(pk[(SYSTEM_S2_LLAMA8B_IQ1, ARM_ORIG)])
            )
            if common:
                deltas = [
                    pk[(SYSTEM_S1_BITNET, ARM_ORIG)][r] - pk[(SYSTEM_S2_LLAMA8B_IQ1, ARM_ORIG)][r]
                    for r in common
                ]
                n = len(deltas)
                import statistics

                mean = statistics.mean(deltas)
                rng = random.Random(20260625)
                boots = sorted(
                    statistics.mean([deltas[rng.randrange(n)] for _ in range(n)])
                    for _ in range(args.bootstrap_B)
                )
                lo_idx = int(0.025 * args.bootstrap_B)
                hi_idx = int(0.975 * args.bootstrap_B) - 1
                h1 = {
                    "n_paired_rows": n,
                    "delta_mean": mean,
                    "delta_ci_lo": boots[lo_idx],
                    "delta_ci_hi": boots[hi_idx],
                    "verdict": _h1_verdict(mean, boots[lo_idx]),
                }

        # H2: S3 pass^k on orig with single-arm CI.
        h2: dict[str, Any] = {}
        if SYSTEM_S3_LLAMA70B_IQ1 in systems:
            vals = list(pk[(SYSTEM_S3_LLAMA70B_IQ1, ARM_ORIG)].values())
            if vals:
                m, lo, hi = _bootstrap_paired_ci(vals, b=args.bootstrap_B)
                h2 = {
                    "n_rows": len(vals),
                    "pass_at_k": m,
                    "ci_lo": lo,
                    "ci_hi": hi,
                    "f038_floor": 0.55,
                    "ci_lower_floor": 0.50,
                    "verdict": ("PASS" if (m > 0.55 and lo > 0.50) else "FAIL"),
                }

        # H5: paraphrase sensitivity per system.
        h5: dict[str, Any] = {}
        for sys_name in systems:
            orig_pk = pk[(sys_name, ARM_ORIG)]
            para_pk = pk[(sys_name, ARM_PARAPHRASE)]
            if not orig_pk or not para_pk:
                continue
            orig_mean = sum(orig_pk.values()) / len(orig_pk)
            para_mean = sum(para_pk.values()) / len(para_pk)
            h5[sys_name] = {
                "orig_pass_at_k": orig_mean,
                "paraphrase_pass_at_k": para_mean,
                "paraphrase_drop": orig_mean - para_mean,
            }

        # Per-system cost + speed (H4).
        h4: dict[str, Any] = {}
        for sys_name in systems:
            sys_cells = [c for c in cells if c.system == sys_name]
            if not sys_cells:
                continue
            elapsed_ms_list = [c.elapsed_ms for c in sys_cells]
            import statistics

            h4[sys_name] = {
                "n_cells": len(sys_cells),
                "mean_elapsed_ms": (statistics.mean(elapsed_ms_list) if elapsed_ms_list else 0.0),
                "median_elapsed_ms": (
                    statistics.median(elapsed_ms_list) if elapsed_ms_list else 0.0
                ),
            }

        payload: dict[str, Any] = {
            "pre_reg": "docs/exp/EXP-060-ultra-low-bit-quality-vs-vram.md",
            "systems": systems,
            "n_rows": len(pairs),
            "n_seeds": len(seeds),
            "arms": list(ALL_ARMS),
            "bootstrap_B": args.bootstrap_B,
            "wall_seconds": wall,
            "run_id": exp_run.run_id,
            "trace_path": str(exp_run.trace_path),
            "corpus_path": str(args.corpus),
            "arm_pass_at_k_by_system": arm_summary,
            "h1_primary_s1_vs_s2_orig": h1,
            "h2_s3_clears_f038_floor": h2,
            "h4_per_system_elapsed": h4,
            "h5_paraphrase_sensitivity_by_system": h5,
            "fast_bail": (
                {
                    "triggered": True,
                    "error_prefix": bail_triggered_prefix,
                    "n_cells_at_bail": cell_idx,
                    "total_target": total_cells,
                    "top_error_counts": dict(error_prefix_counter.most_common(5)),
                }
                if bail_triggered_prefix is not None
                else {"triggered": False}
            ),
            "cells": [
                {
                    "row_id": c.row_id,
                    "task_slug": c.task_slug,
                    "seed": c.seed,
                    "system": c.system,
                    "arm": c.arm,
                    "category": c.category,
                    "verified": c.verified,
                    "status": c.status,
                    "elapsed_ms": c.elapsed_ms,
                    "error": c.error,
                    "lm_calls": c.lm_calls,
                }
                for c in cells
            ],
        }

        exp_run.write_final_to(args.out, payload)
        if h1:
            exp_run.log_metric("h1_delta_mean", h1["delta_mean"])
            exp_run.log_metric("h1_delta_ci_lo", h1["delta_ci_lo"])
            exp_run.set_tag("h1_verdict", h1["verdict"])
        if h2:
            exp_run.log_metric("h2_s3_pass_at_k", h2["pass_at_k"])
            exp_run.set_tag("h2_verdict", h2["verdict"])
        exp_run.set_tag("exp_slug", "EXP-060")
        if bail_triggered_prefix is not None:
            exp_run.set_tag("fast_bail", "true")
        if job is not None:
            job.log(f"h1={h1.get('verdict', '?')} h2={h2.get('verdict', '?')}")

        print(
            f"[exp060] done wall={wall:.0f}s "
            f"h1_verdict={h1.get('verdict', '?')} "
            f"h2_verdict={h2.get('verdict', '?')}",
            file=sys.stderr,
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
