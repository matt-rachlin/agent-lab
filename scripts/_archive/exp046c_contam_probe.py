# CONTAINER_SPEC: conf/agents/with-lean.yaml
"""EXP-046c L1-CONTAMINATION-PROBE runner.

Probes ``deepseek-r1-7b + lean_check`` (the F-038 measured shape — no
``mathlib_retrieve`` body call, no tactic-search loop, single-shot proof
generation against the Mathlib smoke retrieval context) on a paired
orig/perturbed twin of miniF2F-valid.

Pre-reg: ``docs/exp/EXP-046c-l1-contamination-probe.md``.
Corpus: ``analysis/exp-046/probe-corpus.jsonl`` (n=400 paired entries
emitted offline by ``scripts/minif2f_perturbed_twin.py``).

H1 (only gate)::

    |pass^k_orig - pass^k_perturbed| < 0.10  (k = n_seeds)

with 95% paired-bootstrap CI_upper(|Δ|) < 0.10 over B=5000 resamples on
the (task_id, seed) paired grid. PASS lifts F-038's contamination
caveat and promotes importance 5 → 7.

Cells: 400 pairs x 2 arms (orig, paraphrase_informal) x n_seeds seeds.
With ``--include-rename`` (default), a third observational arm
(variable_rename) is also scored; rename is reported as a secondary
delta but does NOT gate H1.

Reuses ``_extract_proof_block``, ``_assemble_for_lean``, and
``_call_model`` from ``exp046_theorem_prover.py`` so the proof-attempt-
and-verify cell shape is identical to F-038's measurement.

Mandatory invariants (the lab-dispatch wrapper REFUSES otherwise):
    * ADR-039: ``# CONTAINER_SPEC:`` header at line 1 + spec file exists.
    * ExpRun: wrap cell loop, ``record_cell`` per cell (trace + ckpt + MLflow).
    * labjobs: ``Job`` + ``bar.update`` inside the cell loop.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Reuse the wired primitives from the EXP-046 driver so we measure the
# same shape F-038 measured (assembly + extraction + retries identical).
sys.path.insert(0, str(Path(__file__).resolve().parent))
from exp046_theorem_prover import (  # type: ignore[import-not-found]
    DEFAULT_LITELLM_URL,
    DEFAULT_RETRIES,
    LEAN_TIMEOUT_SEC,
    MAX_TOKENS,
    PARALLELISM,
    RETRIEVAL_TOP_K,
    SEEDS_DEFAULT,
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
OUT_DIR = REPO_ROOT / "analysis" / "exp-046c"
OUT_PATH = OUT_DIR / "probe-result.json"

DEFAULT_MODEL = "deepseek-r1-7b"  # matches F-038 exactly
DEFAULT_BOOTSTRAP_B = 5000
ARM_ORIG = "orig"
ARM_PARAPHRASE = "paraphrase_informal"
ARM_RENAME = "variable_rename"

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


@dataclass(frozen=True)
class Pair:
    """One paired entry from the probe corpus.

    ``row_id`` is the canonical cell-row identifier (``row<NNNN>`` zero-
    padded by corpus position). The corpus generator pads small strata by
    sampling slugs WITH REPLACEMENT, so ``task_slug`` is NOT unique across
    rows — each repeat has a different paraphrase text. Pass^k aggregation
    and paired bootstrap MUST key off ``row_id``, not ``task_slug``, to
    honor the pre-reg's n=400 paired-row design.
    """

    row_id: str
    task_slug: str
    category: str
    orig: Task
    paraphrase: Task
    rename: Task


@dataclass
class CellResult:
    """One (pair, arm, seed) outcome."""

    row_id: str
    task_slug: str
    seed: int
    category: str
    arm: str
    verified: bool
    status: str
    elapsed_ms: int
    proof: str = ""
    error: str | None = None


def _load_prior_cells(
    paths: list[Path], *, valid_arms: set[str]
) -> tuple[list[CellResult], set[tuple[str, str, int]]]:
    """Read prior trace JSONL(s) and return (CellResult list, done-key set).

    A trace line counts as a completed cell iff:
      - It has no ``_event`` key.
      - It carries ``row_id`` (str), ``arm`` ∈ ``valid_arms``, ``seed`` (int).

    Done-key tuples are ``(row_id, arm, seed)`` — the row-level identity
    required by the n=400 paired-row design (``task_slug`` alone is NOT
    unique across rows since the corpus pads small strata via
    re-perturbation; see ``Pair``). Legacy traces lacking ``row_id`` cannot
    be resumed correctly and are rejected.

    Duplicate keys are dropped first-write-wins; a dup in a healthy trace
    indicates a prior crash/restart anomaly worth surfacing.
    """
    done: dict[tuple[str, str, int], CellResult] = {}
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
                slug = obj.get("task_slug")
                arm = obj.get("arm")
                seed = obj.get("seed")
                if not isinstance(row_id, str):
                    legacy_skipped += 1
                    continue
                if slug is None or arm not in valid_arms or not isinstance(seed, int):
                    continue
                key = (row_id, arm, seed)
                if key in done:
                    dup_count += 1
                    continue
                done[key] = CellResult(
                    row_id=row_id,
                    task_slug=slug,
                    seed=seed,
                    category=obj.get("category", "?"),
                    arm=arm,
                    verified=bool(obj.get("verified", False)),
                    status=str(obj.get("status", "unknown")),
                    elapsed_ms=int(obj.get("elapsed_ms", 0)),
                    proof=str(obj.get("proof", "")),
                    error=obj.get("error"),
                )
    if legacy_skipped:
        raise SystemExit(
            f"--resume-from-trace: {legacy_skipped} record(s) lacked 'row_id' "
            "(pre-row-level trace). Resume from legacy traces is not supported; "
            "start a fresh row-level run."
        )
    if dup_count:
        print(
            f"[exp046c] resume: dropped {dup_count} duplicate cell record(s) (first-write-wins)",
            file=sys.stderr,
        )
    return list(done.values()), set(done.keys())


def _task_from_corpus_entry(slug: str, category: str, blob: dict[str, Any]) -> Task:
    """Coerce a corpus-entry dict (``{formal_statement, header, informal}``)
    into the ``Task`` dataclass that ``_build_prompt`` + ``_assemble_for_lean``
    expect. ``informal_proof`` is not present in the corpus and isn't used
    by the prompt builder, so we set it empty."""
    return Task(
        slug=slug,
        category=category,
        formal_statement=str(blob.get("formal_statement", "")),
        header=str(blob.get("header", "")),
        informal_stmt=str(blob.get("informal", "")),
        informal_proof="",
    )


def _load_corpus(path: Path) -> list[Pair]:
    """Parse the paired corpus JSONL. Each line is::

    {
      "task_slug": "...",
      "category": "...",
      "orig": {"formal_statement","header","informal"},
      "perturbed": {
        "paraphrase_informal": {"formal_statement","header","informal"},
        "variable_rename":     {"formal_statement","header","informal","rename_pair"}
      },
      ...
    }
    """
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
        rename_blob = perturbed.get("variable_rename") or {}
        pairs.append(
            Pair(
                row_id=row_id,
                task_slug=slug,
                category=category,
                orig=_task_from_corpus_entry(slug, category, orig_blob),
                paraphrase=_task_from_corpus_entry(slug, category, para_blob),
                rename=_task_from_corpus_entry(slug, category, rename_blob),
            )
        )
    return pairs


def _run_cell(
    *,
    url: str,
    key: str,
    model: str,
    row_id: str,
    task: Task,
    arm: str,
    seed: int,
    context: list[str],
    retries: int,
) -> CellResult:
    """Single (row, arm, seed) cell. Mirrors exp046_theorem_prover._run_cell
    line-for-line, with the arm label and row_id tracked through for
    paired row-level aggregation."""
    from lab.agent.tools.lean_check import lean_check

    t0 = time.monotonic()
    proof_response, model_err = _call_model(
        url=url,
        key=key,
        model=model,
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
            arm=arm,
            verified=False,
            status="model_error",
            elapsed_ms=int(1000 * (time.monotonic() - t0)),
            error=model_err,
        )
    proof = _extract_proof_block(proof_response)
    full_theorem = _assemble_for_lean(task=task, model_emit=proof)
    result = lean_check(theorem=full_theorem, proof="", timeout_sec=LEAN_TIMEOUT_SEC)
    return CellResult(
        row_id=row_id,
        task_slug=task.slug,
        seed=seed,
        category=task.category,
        arm=arm,
        verified=bool(result.get("verified")),
        status=str(result.get("status", "unknown")),
        elapsed_ms=int(1000 * (time.monotonic() - t0)),
        proof=proof,
        error=result.get("reason"),
    )


def _pass_at_k_per_row(cells: list[CellResult], arm: str) -> dict[str, float]:
    """For one arm, collapse the per-seed cells into per-row pass^k =
    OR-over-seeds. Keyed by ``row_id`` (NOT ``task_slug``) so the n=400
    paired-row design is honored — the corpus pads small strata via
    re-perturbation so a slug can appear in multiple rows with different
    paraphrase texts. Each row is a distinct paired observation."""
    by_row: dict[str, list[bool]] = {}
    for c in cells:
        if c.arm != arm:
            continue
        by_row.setdefault(c.row_id, []).append(c.verified)
    return {row_id: (1.0 if any(v) else 0.0) for row_id, v in by_row.items()}


def _paired_delta_bootstrap(
    pass_orig: dict[str, float],
    pass_perturbed: dict[str, float],
    *,
    seed: int = 20260622,
    b: int = DEFAULT_BOOTSTRAP_B,
) -> dict[str, float]:
    """Paired bootstrap on the per-task delta (orig - perturbed).

    Only tasks present in BOTH dicts are scored — that's the paired
    constraint. Returns mean, ci_lo, ci_hi of the signed delta and the
    matching CI of |Δ| (the H1 gate is on |Δ|).
    """
    shared = sorted(set(pass_orig) & set(pass_perturbed))
    if not shared:
        return {
            "n_paired": 0,
            "delta_mean": float("nan"),
            "delta_ci_lo": float("nan"),
            "delta_ci_hi": float("nan"),
            "abs_delta_mean": float("nan"),
            "abs_delta_ci_lo": float("nan"),
            "abs_delta_ci_hi": float("nan"),
        }
    deltas = [pass_orig[s] - pass_perturbed[s] for s in shared]
    n = len(deltas)
    rng = random.Random(seed)
    mean = statistics.mean(deltas)
    abs_mean = abs(mean)
    signed_boots: list[float] = []
    abs_boots: list[float] = []
    for _ in range(b):
        sample = [deltas[rng.randrange(n)] for _ in range(n)]
        m = statistics.mean(sample)
        signed_boots.append(m)
        abs_boots.append(abs(m))
    signed_boots.sort()
    abs_boots.sort()
    lo_idx = int(0.025 * b)
    hi_idx = int(0.975 * b) - 1
    return {
        "n_paired": n,
        "delta_mean": mean,
        "delta_ci_lo": signed_boots[lo_idx],
        "delta_ci_hi": signed_boots[hi_idx],
        "abs_delta_mean": abs_mean,
        "abs_delta_ci_lo": abs_boots[lo_idx],
        "abs_delta_ci_hi": abs_boots[hi_idx],
    }


def _verdict(abs_delta_mean: float, abs_delta_ci_hi: float, ceiling: float = 0.10) -> str:
    """H1 verdict per the pre-reg table:

    PASS         |Δ| < ceiling AND CI_upper(|Δ|) < ceiling
    INCONCLUSIVE point < ceiling but CI_upper(|Δ|) ≥ ceiling
    FAIL         |Δ| ≥ ceiling OR CI_upper(|Δ|) ≥ ceiling with point ≥ ceiling
    """
    if abs_delta_mean < ceiling and abs_delta_ci_hi < ceiling:
        return "PASS"
    if abs_delta_mean < ceiling and abs_delta_ci_hi >= ceiling:
        return "INCONCLUSIVE"
    return "FAIL"


def _per_stratum_delta(
    cells: list[CellResult], arm_a: str, arm_b: str
) -> dict[str, dict[str, float]]:
    """Per-category delta breakdown, paired by ``row_id``. Observational
    only — not a gate."""
    pa = _pass_at_k_per_row(cells, arm_a)
    pb = _pass_at_k_per_row(cells, arm_b)
    cat_by_row: dict[str, str] = {}
    for c in cells:
        cat_by_row.setdefault(c.row_id, c.category)
    by_cat: dict[str, dict[str, list[float]]] = {}
    for row_id in set(pa) & set(pb):
        cat = cat_by_row.get(row_id, "?")
        slot = by_cat.setdefault(cat, {"a": [], "b": []})
        slot["a"].append(pa[row_id])
        slot["b"].append(pb[row_id])
    out: dict[str, dict[str, float]] = {}
    for cat, vals in by_cat.items():
        n = len(vals["a"])
        rate_a = statistics.mean(vals["a"]) if n else 0.0
        rate_b = statistics.mean(vals["b"]) if n else 0.0
        out[cat] = {
            "n_rows": float(n),
            "rate_a": rate_a,
            "rate_b": rate_b,
            "delta": rate_a - rate_b,
            "abs_delta": abs(rate_a - rate_b),
        }
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--corpus",
        type=Path,
        default=CORPUS_PATH,
        help=f"paired corpus JSONL (default {CORPUS_PATH.relative_to(REPO_ROOT)})",
    )
    p.add_argument(
        "--out",
        type=Path,
        default=OUT_PATH,
        help=f"output JSON (default {OUT_PATH.relative_to(REPO_ROOT)})",
    )
    p.add_argument("--model", type=str, default=DEFAULT_MODEL, help="litellm model id")
    p.add_argument(
        "--n-seeds",
        type=int,
        default=SEEDS_DEFAULT,
        help=f"per-arm seed count (default {SEEDS_DEFAULT}; matches F-038)",
    )
    p.add_argument(
        "--n-tasks",
        type=int,
        default=None,
        help="cap pair count for partial dispatch (default = all corpus rows)",
    )
    p.add_argument(
        "--bootstrap-B",
        type=int,
        default=DEFAULT_BOOTSTRAP_B,
        help=f"paired bootstrap resamples (default {DEFAULT_BOOTSTRAP_B})",
    )
    p.add_argument(
        "--include-rename",
        dest="include_rename",
        action="store_true",
        default=True,
        help="score the variable_rename arm (default: include, secondary)",
    )
    p.add_argument(
        "--no-include-rename",
        dest="include_rename",
        action="store_false",
        help="skip the variable_rename arm (paraphrase-only run)",
    )
    p.add_argument(
        "--parallelism",
        type=int,
        default=PARALLELISM,
        help=f"thread pool size (default {PARALLELISM}; 4+ caused CUDA OOM on 3080 Ti)",
    )
    p.add_argument(
        "--retries",
        type=int,
        default=DEFAULT_RETRIES,
        help=f"per-cell retry attempts on transient errors (default {DEFAULT_RETRIES})",
    )
    p.add_argument(
        "--smoke",
        action="store_true",
        help="2 pairs × 2 seeds × all arms for end-to-end validation",
    )
    p.add_argument(
        "--resume-from-trace",
        type=Path,
        action="append",
        default=None,
        dest="resume_traces",
        help=(
            "Resume from a prior trace JSONL (skip already-recorded "
            "(task_slug, arm, seed) cells; seed aggregation with prior "
            "CellResults). Repeat to merge multiple traces."
        ),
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

    pairs = _load_corpus(args.corpus)
    if args.smoke:
        pairs = pairs[:2]
        seeds = [0, 1]
    else:
        if args.n_tasks is not None:
            pairs = pairs[: args.n_tasks]
        seeds = list(range(args.n_seeds))

    arms = [ARM_ORIG, ARM_PARAPHRASE]
    if args.include_rename:
        arms.append(ARM_RENAME)

    total_cells = len(pairs) * len(arms) * len(seeds)

    prior_cells: list[CellResult] = []
    done_keys: set[tuple[str, str, int]] = set()
    if args.resume_traces:
        prior_cells, done_keys = _load_prior_cells(args.resume_traces, valid_arms=set(arms))
        print(
            f"[exp046c] resume: loaded {len(prior_cells)} prior cells "
            f"from {len(args.resume_traces)} trace(s); "
            f"{total_cells - len(done_keys)} new cells to run",
            file=sys.stderr,
        )

    print(
        f"[exp046c] model={args.model} pairs={len(pairs)} arms={arms} "
        f"seeds={seeds} cells={total_cells}",
        file=sys.stderr,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)

    # Pre-fetch retrieval context once per (pair, arm). Per the pre-reg
    # confounder note: retrieval is run against the FORMAL statement
    # (invariant across arms by construction), not the informal text.
    # That keeps the retrieved context identical across arms for the
    # same pair, so the arm-delta isolates "did the informal text
    # change confuse the model" rather than "did retrieval change."
    contexts: dict[str, list[str]] = {}
    for pair in pairs:
        contexts[pair.task_slug] = _retrieve_mathlib_context(
            pair.orig.formal_statement[:500] or pair.task_slug,
            top_k=RETRIEVAL_TOP_K,
        )

    # labjobs visibility — required by lint.
    from lab.platform.labjobs import Job

    job_label = (
        f"EXP-046c contam-probe: {args.model} "
        f"{len(pairs)} pairs × {len(arms)} arms × {len(seeds)} seeds"
    )
    job = Job(job_label)
    job.__enter__()
    bar = job.bar("cells", total=total_cells)

    # Experiment-run persistence — required by lint + the ExpRun invariant.
    from lab.platform.exp_persistence import ExpRun

    exp_run = ExpRun(
        exp_slug="EXP-046c",
        out_dir=args.out.parent,
        run_label=(f"{args.model} {len(pairs)} pairs × {len(arms)} arms × {len(seeds)} seeds"),
        params={
            "model": args.model,
            "n_pairs": len(pairs),
            "n_seeds": len(seeds),
            "k_implied": len(seeds),
            "arms": arms,
            "parallelism": args.parallelism,
            "retries": args.retries,
            "bootstrap_b": args.bootstrap_B,
            "temperature": TEMPERATURE,
            "max_tokens": MAX_TOKENS,
            "lean_timeout_sec": LEAN_TIMEOUT_SEC,
            "retrieval_top_k": RETRIEVAL_TOP_K,
            "corpus_path": str(args.corpus),
            "pre_reg": "docs/exp/EXP-046c-l1-contamination-probe.md",
        },
    )

    t0 = time.monotonic()
    cells: list[CellResult] = list(prior_cells)
    cell_idx = len(prior_cells)
    if cell_idx:
        bar.update(cell_idx, message=f"resumed +{cell_idx}")

    with exp_run:
        with ThreadPoolExecutor(max_workers=args.parallelism, thread_name_prefix="exp046c") as ex:
            futs: dict[Any, tuple[str, str, str, int]] = {}
            for pair in pairs:
                for arm_name in arms:
                    if arm_name == ARM_ORIG:
                        task = pair.orig
                    elif arm_name == ARM_PARAPHRASE:
                        task = pair.paraphrase
                    else:
                        task = pair.rename
                    for s in seeds:
                        if (pair.row_id, arm_name, s) in done_keys:
                            continue
                        fut = ex.submit(
                            _run_cell,
                            url=url,
                            key=key,
                            model=args.model,
                            row_id=pair.row_id,
                            task=task,
                            arm=arm_name,
                            seed=s,
                            context=contexts[pair.task_slug],
                            retries=args.retries,
                        )
                        futs[fut] = (pair.row_id, pair.task_slug, arm_name, s)
            for fut in as_completed(futs):
                row_id_, slug, arm_name, seed_val = futs[fut]
                try:
                    cell = fut.result()
                except Exception as exc:
                    cell = CellResult(
                        row_id=row_id_,
                        task_slug=slug,
                        seed=seed_val,
                        category="?",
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
                        "arm": cell.arm,
                        "category": cell.category,
                        "verified": cell.verified,
                        "status": cell.status,
                        "elapsed_ms": cell.elapsed_ms,
                        "error": cell.error,
                        "proof": cell.proof,
                    }
                )
                cell_idx += 1
                if cell_idx % 5 == 0 or cell_idx == total_cells:
                    bar.update(cell_idx, message=f"{cell.arm}/{cell.row_id}")
                if cell_idx % 50 == 0:
                    elapsed = time.monotonic() - t0
                    print(
                        f"[exp046c] {cell_idx}/{total_cells} elapsed={elapsed:.0f}s",
                        file=sys.stderr,
                    )
        wall = time.monotonic() - t0

        # Per-arm aggregation: pass^k per ROW = OR over seeds. Keyed by
        # row_id so the n=400 paired-row design is preserved (a slug can
        # appear in multiple rows with different paraphrase texts).
        pk_orig = _pass_at_k_per_row(cells, ARM_ORIG)
        pk_para = _pass_at_k_per_row(cells, ARM_PARAPHRASE)
        pk_rename = _pass_at_k_per_row(cells, ARM_RENAME) if args.include_rename else {}

        # Marginal per-arm pass^k (with single-arm bootstrap CIs, for
        # diagnostic context — H1 is on the paired delta, not these).
        def _arm_summary(pk_map: dict[str, float]) -> dict[str, float]:
            vals = list(pk_map.values())
            m, lo, hi = _bootstrap_paired_ci(vals, b=args.bootstrap_B)
            return {"n_rows": float(len(vals)), "pass_at_k": m, "ci_lo": lo, "ci_hi": hi}

        arm_summary = {
            ARM_ORIG: _arm_summary(pk_orig),
            ARM_PARAPHRASE: _arm_summary(pk_para),
        }
        if args.include_rename:
            arm_summary[ARM_RENAME] = _arm_summary(pk_rename)

        # H1 gate — paired bootstrap on the delta, on |Δ|.
        primary = _paired_delta_bootstrap(pk_orig, pk_para, b=args.bootstrap_B)
        primary_verdict = _verdict(primary["abs_delta_mean"], primary["abs_delta_ci_hi"])

        # Secondary observational: variable_rename delta. Reported but
        # does NOT gate H1 per the pre-reg.
        secondary: dict[str, Any] | None = None
        if args.include_rename:
            sec = _paired_delta_bootstrap(pk_orig, pk_rename, b=args.bootstrap_B)
            secondary = dict(sec)
            secondary["verdict_observational"] = _verdict(
                sec["abs_delta_mean"], sec["abs_delta_ci_hi"]
            )

        per_stratum_para = _per_stratum_delta(cells, ARM_ORIG, ARM_PARAPHRASE)
        per_stratum_rename = (
            _per_stratum_delta(cells, ARM_ORIG, ARM_RENAME) if args.include_rename else {}
        )

        payload: dict[str, Any] = {
            "pre_reg": "docs/exp/EXP-046c-l1-contamination-probe.md",
            "model": args.model,
            "n_pairs": len(pairs),
            "n_seeds": len(seeds),
            "k_implied": len(seeds),
            "arms": arms,
            "bootstrap_B": args.bootstrap_B,
            "wall_seconds": wall,
            "run_id": exp_run.run_id,
            "trace_path": str(exp_run.trace_path),
            "corpus_path": str(args.corpus),
            "arm_pass_at_k": arm_summary,
            "h1_primary_orig_vs_paraphrase": {
                **primary,
                "h1_ceiling": 0.10,
                "verdict": primary_verdict,
            },
            "h2_secondary_orig_vs_rename": secondary,
            "per_stratum_orig_vs_paraphrase": per_stratum_para,
            "per_stratum_orig_vs_rename": per_stratum_rename,
            "cells": [
                {
                    "row_id": c.row_id,
                    "task_slug": c.task_slug,
                    "seed": c.seed,
                    "arm": c.arm,
                    "category": c.category,
                    "verified": c.verified,
                    "status": c.status,
                    "elapsed_ms": c.elapsed_ms,
                    "error": c.error,
                }
                for c in cells
            ],
        }

        exp_run.write_final_to(args.out, payload)
        exp_run.log_metric("h1_abs_delta_mean", primary["abs_delta_mean"])
        exp_run.log_metric("h1_abs_delta_ci_hi", primary["abs_delta_ci_hi"])
        exp_run.log_metric("arm_orig_pass_at_k", arm_summary[ARM_ORIG]["pass_at_k"])
        exp_run.log_metric("arm_paraphrase_pass_at_k", arm_summary[ARM_PARAPHRASE]["pass_at_k"])
        if args.include_rename:
            exp_run.log_metric("arm_rename_pass_at_k", arm_summary[ARM_RENAME]["pass_at_k"])
            assert secondary is not None
            exp_run.log_metric("h2_abs_delta_mean", secondary["abs_delta_mean"])
            exp_run.log_metric("h2_abs_delta_ci_hi", secondary["abs_delta_ci_hi"])
        exp_run.set_tag("h1_verdict", primary_verdict)
        exp_run.set_tag("exp_slug", "EXP-046c")

        print(
            f"[exp046c] done wall={wall:.0f}s "
            f"orig={arm_summary[ARM_ORIG]['pass_at_k']:.3f} "
            f"para={arm_summary[ARM_PARAPHRASE]['pass_at_k']:.3f} "
            f"|Δ|={primary['abs_delta_mean']:.4f} "
            f"CI=[{primary['abs_delta_ci_lo']:.4f},{primary['abs_delta_ci_hi']:.4f}] "
            f"verdict={primary_verdict}",
            file=sys.stderr,
        )

    job.log(
        f"|Δ|={primary['abs_delta_mean']:.4f} "
        f"CI_hi={primary['abs_delta_ci_hi']:.4f} verdict={primary_verdict}"
    )
    job.__exit__(None, None, None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
