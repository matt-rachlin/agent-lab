# CONTAINER_SPEC: conf/agents/with-lean.yaml
"""EXP-059 IterATED-DEBATE-vs-THEOREM-PROVER runner.

Probes ``iterated_debate`` (3 debaters x 2 rounds + judge_ensemble)
against the F-038 single-agent baseline ``theorem_prover`` on a
contamination-checked subset of miniF2F-paired.

Pre-reg: ``docs/exp/EXP-059-iterated-debate-vs-theorem-prover.md``.
Corpus: ``analysis/exp-046/probe-corpus.jsonl`` (n=400 paired rows
emitted offline by ``scripts/minif2f_perturbed_twin.py``); this EXP
takes a stratified subsample of 160 rows (40 per stratum x 4 strata —
the ``other`` stratum is excluded pending EXP-046c's final relay
verdict on it).

Three systems compared on the same (row_id, arm, seed) grid::

    A = iterated_debate   (3 debaters x 2 rounds + judge_ensemble)
    B = theorem_prover    (F-038 baseline, 1 attempt per seed)
    C = theorem_proverx7  (equal-compute control: 7 indep attempts OR-aggregated)

Arms: ``orig``, ``paraphrase_informal``. ``variable_rename`` is
skipped per the pre-reg (not the test of interest for debate).

H1 (primary gate) per the pre-reg::

    pass^k(A) - pass^k(B) >= 0.10, CI_lower(Δ) > 0  on the orig arm
    (B=5000 paired bootstrap, paired-by-row_id)

H2 (contamination gate)::

    |Δ_orig - Δ_paraphrase| < 0.05

H3-H5 observational: disagreement-decay detector trip-rate, red_team
seat impact, cost-per-decision ratio.

Mandatory invariants (the lab-dispatch wrapper REFUSES otherwise):
    * ADR-039: ``# CONTAINER_SPEC:`` header at line 1 + spec file exists.
    * ExpRun: wrap cell loop, ``record_cell`` per cell.
    * labjobs: ``Job`` + ``bar.update`` inside the cell loop.

Resume-from-trace pattern lifted line-for-line from
``scripts/exp046c_contam_probe.py``; dedup key extends to
``(row_id, system, arm, seed)``.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lab.bodies.iterated_debate import DebateConfig, iterated_debate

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
OUT_DIR = REPO_ROOT / "analysis" / "exp-059"
OUT_PATH = OUT_DIR / "probe-result.json"

DEFAULT_BASELINE_MODEL = "deepseek-r1-7b"
DEFAULT_DEBATER_MODELS: tuple[str, ...] = (
    "deepseek-r1-7b",
    "qwen2.5-7b-instruct",
    "llama3.1-8b",
)
DEFAULT_BOOTSTRAP_B = 5000

SYSTEM_DEBATE = "iterated_debate"
SYSTEM_BASELINE = "theorem_prover"
SYSTEM_EQUAL_COMPUTE = "theorem_prover_x7"
ALL_SYSTEMS: tuple[str, ...] = (SYSTEM_DEBATE, SYSTEM_BASELINE, SYSTEM_EQUAL_COMPUTE)

ARM_ORIG = "orig"
ARM_PARAPHRASE = "paraphrase_informal"
ALL_ARMS: tuple[str, ...] = (ARM_ORIG, ARM_PARAPHRASE)

# Pre-reg §Setup §Matrix
DEFAULT_STRATA: tuple[str, ...] = ("algebra", "competition", "induction", "numbertheory")
DEFAULT_PER_STRATUM = 40
DEFAULT_N_ROWS = DEFAULT_PER_STRATUM * len(DEFAULT_STRATA)
SUBSAMPLE_SEED = 20260624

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
    # iterated_debate-only metadata (None for baseline / equal-compute)
    debate_winner_idx: int | None = None
    debate_amplification_warning: bool | None = None
    debate_family_overlap: float | None = None
    debate_rounds_disagreement: list[float] | None = None
    # equal-compute control: number of OR'd attempts that landed verified
    attempts_verified: int | None = None
    # total LM-call count for cost ratio (H5)
    lm_calls: int = 0


def _load_prior_cells(
    paths: list[Path], *, valid_systems: set[str], valid_arms: set[str]
) -> tuple[list[CellResult], set[tuple[str, str, str, int]]]:
    """Read prior trace JSONL(s); dedup by ``(row_id, system, arm, seed)``.

    First-write-wins. Legacy traces lacking ``row_id`` or ``system``
    are rejected (no slug-level resume — would lose paraphrase
    variants per the EXP-046c row-level rework).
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
                    debate_winner_idx=obj.get("debate_winner_idx"),
                    debate_amplification_warning=obj.get("debate_amplification_warning"),
                    debate_family_overlap=obj.get("debate_family_overlap"),
                    debate_rounds_disagreement=obj.get("debate_rounds_disagreement"),
                    attempts_verified=obj.get("attempts_verified"),
                    lm_calls=int(obj.get("lm_calls", 0)),
                )
    if legacy_skipped:
        raise SystemExit(
            f"--resume-from-trace: {legacy_skipped} record(s) lacked 'row_id'/'system' "
            "(pre-EXP-059 trace). Use row+system-keyed traces only."
        )
    if dup_count:
        print(
            f"[exp059] resume: dropped {dup_count} duplicate cell record(s) (first-write-wins)",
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
    """Deterministic stratified subsample: ``per_stratum`` rows per
    stratum in ``strata``, drawn with seed=``seed`` from the pairs
    matching that stratum. The 5th stratum (``other``) is excluded
    per the pre-reg unless explicitly included in ``strata``."""
    by_cat: dict[str, list[Pair]] = {}
    for p in pairs:
        by_cat.setdefault(p.category, []).append(p)
    rng = random.Random(seed)
    out: list[Pair] = []
    for cat in strata:
        pool = by_cat.get(cat, [])
        if len(pool) < per_stratum:
            logger.warning(
                "stratum %s has %d rows; pre-reg asks for %d. Using all available.",
                cat,
                len(pool),
                per_stratum,
            )
            out.extend(pool)
            continue
        # Sort by row_id for determinism, then shuffle, then take per_stratum.
        pool_sorted = sorted(pool, key=lambda p: p.row_id)
        rng.shuffle(pool_sorted)
        out.extend(pool_sorted[:per_stratum])
    return out


def _run_baseline_cell(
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
    """System B: single-agent theorem_prover (F-038 shape). One LM call,
    one lean_check. Lifted verbatim from exp046c."""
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
            system=SYSTEM_BASELINE,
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
        system=SYSTEM_BASELINE,
        arm=arm,
        verified=bool(result.get("verified")),
        status=str(result.get("status", "unknown")),
        elapsed_ms=int(1000 * (time.monotonic() - t0)),
        proof=proof,
        error=result.get("reason"),
        lm_calls=1,
    )


def _run_equal_compute_cell(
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
    n_attempts: int = 7,
) -> CellResult:
    """System C: equal-compute control. 7 independent attempts at the
    baseline shape, with seed varied across attempts to make them
    decorrelated; OR-aggregated to a single ``verified``. The 7 attempts
    match iterated_debate's 7 LM calls (3 debaters x 2 rounds + judge)."""
    from lab.agent.tools.lean_check import lean_check

    t0 = time.monotonic()
    verified_any = False
    last_proof = ""
    last_status = "unknown"
    last_error: str | None = None
    attempts_verified = 0
    lm_calls = 0
    for k in range(n_attempts):
        attempt_seed = seed * 1000 + k  # deterministic spread, no rollover within bounds
        proof_response, model_err = _call_model(
            url=url,
            key=key,
            model=model,
            prompt=_build_prompt(task, context),
            seed=attempt_seed,
            retries=retries,
        )
        lm_calls += 1
        if model_err:
            last_status = "model_error"
            last_error = model_err
            continue
        proof = _extract_proof_block(proof_response)
        full_theorem = _assemble_for_lean(task=task, model_emit=proof)
        result = lean_check(theorem=full_theorem, proof="", timeout_sec=LEAN_TIMEOUT_SEC)
        if bool(result.get("verified")):
            verified_any = True
            attempts_verified += 1
            last_proof = proof
            last_status = str(result.get("status", "accepted"))
            last_error = None
        else:
            last_status = str(result.get("status", "rejected"))
            last_error = result.get("reason")
    return CellResult(
        row_id=row_id,
        task_slug=task.slug,
        seed=seed,
        category=task.category,
        system=SYSTEM_EQUAL_COMPUTE,
        arm=arm,
        verified=verified_any,
        status=last_status,
        elapsed_ms=int(1000 * (time.monotonic() - t0)),
        proof=last_proof,
        error=last_error,
        attempts_verified=attempts_verified,
        lm_calls=lm_calls,
    )


def _run_debate_cell(
    *,
    key: str,
    debater_models: list[str],
    config: DebateConfig,
    row_id: str,
    task: Task,
    arm: str,
    seed: int,
    context: list[str],
) -> CellResult:
    """System A: iterated_debate body. The debate's final_answer is
    treated as a Lean proof emission (same downstream as baseline);
    lean_check verifies it. Per-round disagreement_score is recorded
    for H3.

    Seed determinism: iterated_debate threads its own randomness via
    the per-debater run_agent call; we pass seed as part of the question
    to anchor downstream reproducibility (debaters see the seed in the
    prompt — same convention as the baseline)."""
    t0 = time.monotonic()
    question = _build_prompt(task, context) + f"\n\n# Reproducibility seed: {seed}\n"
    try:
        outcome = iterated_debate(
            question=question,
            config=config,
            debater_models=debater_models,
            litellm_key=key,
        )
    except Exception as exc:  # broad: debate has multiple failure modes
        return CellResult(
            row_id=row_id,
            task_slug=task.slug,
            seed=seed,
            category=task.category,
            system=SYSTEM_DEBATE,
            arm=arm,
            verified=False,
            status="debate_error",
            elapsed_ms=int(1000 * (time.monotonic() - t0)),
            error=f"{type(exc).__name__}: {exc}",
            lm_calls=0,
        )

    if outcome.error:
        return CellResult(
            row_id=row_id,
            task_slug=task.slug,
            seed=seed,
            category=task.category,
            system=SYSTEM_DEBATE,
            arm=arm,
            verified=False,
            status="debate_error",
            elapsed_ms=int(1000 * (time.monotonic() - t0)),
            error=outcome.error,
            debate_winner_idx=outcome.winner_idx,
            debate_amplification_warning=outcome.amplification_warning,
            debate_family_overlap=outcome.family_overlap,
            debate_rounds_disagreement=[r.disagreement_score for r in outcome.rounds],
            lm_calls=_count_debate_calls(outcome),
        )

    # Treat the debate's final_answer as a Lean proof emission.
    from lab.agent.tools.lean_check import lean_check

    proof = _extract_proof_block(outcome.final_answer)
    full_theorem = _assemble_for_lean(task=task, model_emit=proof)
    result = lean_check(theorem=full_theorem, proof="", timeout_sec=LEAN_TIMEOUT_SEC)
    return CellResult(
        row_id=row_id,
        task_slug=task.slug,
        seed=seed,
        category=task.category,
        system=SYSTEM_DEBATE,
        arm=arm,
        verified=bool(result.get("verified")),
        status=str(result.get("status", "unknown")),
        elapsed_ms=int(1000 * (time.monotonic() - t0)),
        proof=proof,
        error=result.get("reason"),
        debate_winner_idx=outcome.winner_idx,
        debate_amplification_warning=outcome.amplification_warning,
        debate_family_overlap=outcome.family_overlap,
        debate_rounds_disagreement=[r.disagreement_score for r in outcome.rounds],
        lm_calls=_count_debate_calls(outcome),
    )


def _count_debate_calls(outcome: Any) -> int:
    """Sum LM calls across all debater rounds + the judge call. Used
    for H5 cost-ratio sanity check."""
    n_rounds = len(outcome.rounds)
    n_responses = sum(len(r.responses) for r in outcome.rounds)
    judge_calls = 0 if outcome.judge_verdict is None else max(1, len(outcome.judge_scores))
    return n_responses + judge_calls + (1 if n_rounds == 0 else 0)


def _pass_at_k_per_row_per_system(
    cells: list[CellResult], system: str, arm: str
) -> dict[str, float]:
    """pass^k = OR-over-seeds, keyed by row_id, restricted to one (system, arm)."""
    by_row: dict[str, list[bool]] = {}
    for c in cells:
        if c.system != system or c.arm != arm:
            continue
        by_row.setdefault(c.row_id, []).append(c.verified)
    return {row: (1.0 if any(v) else 0.0) for row, v in by_row.items()}


def _verdict(delta_mean: float, ci_lower: float, ceiling: float = 0.10) -> str:
    """H1 verdict per the pre-reg ``## Hypotheses §H1`` table."""
    import math

    if math.isnan(delta_mean) or math.isnan(ci_lower):
        return "INCONCLUSIVE"
    if delta_mean >= ceiling and ci_lower > 0.0:
        return "PASS"
    if delta_mean < ceiling and ci_lower > 0.0:
        return "INCONCLUSIVE"  # multi-agent helps but not enough
    return "FAIL"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--corpus", type=Path, default=CORPUS_PATH)
    p.add_argument("--out", type=Path, default=OUT_PATH)
    p.add_argument(
        "--baseline-model",
        type=str,
        default=DEFAULT_BASELINE_MODEL,
        help="theorem_prover baseline model (system B + C)",
    )
    p.add_argument(
        "--debater-models",
        nargs="+",
        default=list(DEFAULT_DEBATER_MODELS),
        help="iterated_debate debaters (>=2 distinct families required)",
    )
    p.add_argument("--n-seeds", type=int, default=SEEDS_DEFAULT)
    p.add_argument("--per-stratum", type=int, default=DEFAULT_PER_STRATUM)
    p.add_argument(
        "--strata",
        nargs="+",
        default=list(DEFAULT_STRATA),
        help="strata to subsample from; pre-reg excludes 'other'",
    )
    p.add_argument("--bootstrap-B", type=int, default=DEFAULT_BOOTSTRAP_B)
    p.add_argument("--parallelism", type=int, default=PARALLELISM)
    p.add_argument("--retries", type=int, default=DEFAULT_RETRIES)
    p.add_argument("--num-rounds", type=int, default=2, help="iterated_debate rounds (>=1, <=3)")
    p.add_argument("--num-debaters", type=int, default=3)
    p.add_argument(
        "--red-team-seat", action="store_true", default=False, help="enable red_team_seat=True"
    )
    p.add_argument(
        "--skip-equal-compute",
        action="store_true",
        default=False,
        help="skip system C (equal-compute control) — debate vs baseline only",
    )
    p.add_argument(
        "--smoke",
        action="store_true",
        help="2 rows x 2 seeds x all systems for end-to-end validation",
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
        help=(
            "If >= N cells share the same error prefix (first 80 chars), "
            "halt the run early instead of burning further compute. "
            "0 disables the guard. Default 50 — covers the EXP-059 "
            "pueue 303 incident where chmod drift on lean_check.py "
            "caused 1295 future_error cells over 6.5 hours before the "
            "container would have hit its 12h cap."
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

    systems: list[str] = [SYSTEM_DEBATE, SYSTEM_BASELINE]
    if not args.skip_equal_compute:
        systems.append(SYSTEM_EQUAL_COMPUTE)

    total_cells = len(pairs) * len(ALL_ARMS) * len(systems) * len(seeds)
    print(
        f"[exp059] debaters={args.debater_models} baseline={args.baseline_model} "
        f"rows={len(pairs)} arms={list(ALL_ARMS)} systems={systems} "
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
            f"[exp059] resume: loaded {len(prior_cells)} prior cells; "
            f"{total_cells - len(done_keys)} new cells to run",
            file=sys.stderr,
        )

    # Pre-fetch retrieval context once per pair (invariant across arms; same
    # convention as exp046c).
    contexts: dict[str, list[str]] = {}
    for pair in pairs:
        contexts[pair.task_slug] = _retrieve_mathlib_context(
            pair.orig.formal_statement[:500] or pair.task_slug,
            top_k=RETRIEVAL_TOP_K,
        )

    debate_config = DebateConfig(
        num_debaters=args.num_debaters,
        num_rounds=args.num_rounds,
        require_cross_family=True,
        red_team_seat=args.red_team_seat,
        judge_model=None,  # judge_ensemble default
    )

    from lab.platform.exp_persistence import ExpRun
    from lab.platform.labjobs import Job

    job_label = (
        f"EXP-059 debate vs baseline: rows={len(pairs)} systems={len(systems)} "
        f"arms={len(ALL_ARMS)} seeds={len(seeds)}"
    )
    job = Job(job_label)
    job.__enter__()
    bar = job.bar("cells", total=total_cells)

    exp_run = ExpRun(
        exp_slug="EXP-059",
        out_dir=args.out.parent,
        run_label=(
            f"debate={args.debater_models} baseline={args.baseline_model} "
            f"rows={len(pairs)} systems={systems} seeds={seeds}"
        ),
        params={
            "baseline_model": args.baseline_model,
            "debater_models": args.debater_models,
            "n_rows": len(pairs),
            "n_seeds": len(seeds),
            "k_implied": len(seeds),
            "arms": list(ALL_ARMS),
            "systems": systems,
            "parallelism": args.parallelism,
            "retries": args.retries,
            "bootstrap_b": args.bootstrap_B,
            "temperature": TEMPERATURE,
            "max_tokens": MAX_TOKENS,
            "lean_timeout_sec": LEAN_TIMEOUT_SEC,
            "retrieval_top_k": RETRIEVAL_TOP_K,
            "num_debaters": args.num_debaters,
            "num_rounds": args.num_rounds,
            "red_team_seat": args.red_team_seat,
            "subsample_seed": SUBSAMPLE_SEED,
            "per_stratum": args.per_stratum,
            "strata": list(args.strata),
            "corpus_path": str(args.corpus),
            "pre_reg": "docs/exp/EXP-059-iterated-debate-vs-theorem-prover.md",
        },
    )

    t0 = time.monotonic()
    cells: list[CellResult] = list(prior_cells)
    cell_idx = len(prior_cells)
    if cell_idx:
        bar.update(cell_idx, message=f"resumed +{cell_idx}")

    # Fast-bail tracking: count error prefixes (first 80 chars) across
    # the run. If any prefix exceeds `--fast-bail-error-threshold`, the
    # cell-loop halts and pending futures are cancelled. Prevents the
    # 303-shape incident (1295 PermissionError cells over 6.5h).
    from collections import Counter

    error_prefix_counter: Counter[str] = Counter()
    bail_threshold = args.fast_bail_error_threshold
    bail_triggered_prefix: str | None = None

    with exp_run:
        with ThreadPoolExecutor(max_workers=args.parallelism, thread_name_prefix="exp059") as ex:
            futs: dict[Any, tuple[str, str, str, str, int]] = {}
            for pair in pairs:
                for arm_name in ALL_ARMS:
                    task = pair.orig if arm_name == ARM_ORIG else pair.paraphrase
                    for sys_name in systems:
                        for s in seeds:
                            if (pair.row_id, sys_name, arm_name, s) in done_keys:
                                continue
                            if sys_name == SYSTEM_DEBATE:
                                fut = ex.submit(
                                    _run_debate_cell,
                                    key=key,
                                    debater_models=list(args.debater_models),
                                    config=debate_config,
                                    row_id=pair.row_id,
                                    task=task,
                                    arm=arm_name,
                                    seed=s,
                                    context=contexts[pair.task_slug],
                                )
                            elif sys_name == SYSTEM_BASELINE:
                                fut = ex.submit(
                                    _run_baseline_cell,
                                    url=url,
                                    key=key,
                                    model=args.baseline_model,
                                    row_id=pair.row_id,
                                    task=task,
                                    arm=arm_name,
                                    seed=s,
                                    context=contexts[pair.task_slug],
                                    retries=args.retries,
                                )
                            else:  # SYSTEM_EQUAL_COMPUTE
                                fut = ex.submit(
                                    _run_equal_compute_cell,
                                    url=url,
                                    key=key,
                                    model=args.baseline_model,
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
                        "debate_winner_idx": cell.debate_winner_idx,
                        "debate_amplification_warning": cell.debate_amplification_warning,
                        "debate_family_overlap": cell.debate_family_overlap,
                        "debate_rounds_disagreement": cell.debate_rounds_disagreement,
                        "attempts_verified": cell.attempts_verified,
                        "lm_calls": cell.lm_calls,
                    }
                )
                cell_idx += 1
                if cell_idx % 5 == 0 or cell_idx == total_cells:
                    bar.update(cell_idx, message=f"{cell.system}/{cell.arm}/{cell.row_id}")
                if cell_idx % 50 == 0:
                    elapsed = time.monotonic() - t0
                    print(
                        f"[exp059] {cell_idx}/{total_cells} elapsed={elapsed:.0f}s",
                        file=sys.stderr,
                    )

                # Fast-bail guard. Count error prefix; halt if the same
                # failure mode dominates more cells than the threshold.
                if bail_threshold > 0 and cell.error and not cell.verified:
                    prefix = cell.error[:80]
                    error_prefix_counter[prefix] += 1
                    if error_prefix_counter[prefix] >= bail_threshold:
                        bail_triggered_prefix = prefix
                        n_failed = error_prefix_counter[prefix]
                        print(
                            f"[exp059] FAST-BAIL: {n_failed} cells share error prefix "
                            f"{prefix!r}; cancelling remaining work. "
                            f"({cell_idx}/{total_cells} cells processed before bail)",
                            file=sys.stderr,
                        )
                        # Cancel any pending futures; running ones will
                        # finish naturally on `with ex` exit.
                        cancelled = sum(1 for f in futs if f.cancel())
                        print(
                            f"[exp059] cancelled {cancelled} pending futures",
                            file=sys.stderr,
                        )
                        break
        wall = time.monotonic() - t0

        # Per-system, per-arm pass^k per row.
        pk: dict[tuple[str, str], dict[str, float]] = {}
        for sys_name in systems:
            for arm_name in ALL_ARMS:
                pk[(sys_name, arm_name)] = _pass_at_k_per_row_per_system(cells, sys_name, arm_name)

        def _arm_summary(pk_map: dict[str, float]) -> dict[str, float]:
            vals = list(pk_map.values())
            m, lo, hi = _bootstrap_paired_ci(vals, b=args.bootstrap_B)
            return {"n_rows": float(len(vals)), "pass_at_k": m, "ci_lo": lo, "ci_hi": hi}

        arm_summary: dict[str, dict[str, dict[str, float]]] = {}
        for sys_name in systems:
            arm_summary[sys_name] = {arm: _arm_summary(pk[(sys_name, arm)]) for arm in ALL_ARMS}

        # H1 (primary): A - B on orig.
        h1: dict[str, Any] = {}
        common_orig = sorted(
            set(pk[(SYSTEM_DEBATE, ARM_ORIG)]) & set(pk[(SYSTEM_BASELINE, ARM_ORIG)])
        )
        if common_orig:
            deltas = [
                pk[(SYSTEM_DEBATE, ARM_ORIG)][r] - pk[(SYSTEM_BASELINE, ARM_ORIG)][r]
                for r in common_orig
            ]
            import statistics

            rng = random.Random(20260624)
            boots: list[float] = []
            n = len(deltas)
            for _ in range(args.bootstrap_B):
                sample = [deltas[rng.randrange(n)] for _ in range(n)]
                boots.append(statistics.mean(sample))
            boots.sort()
            lo_idx = int(0.025 * args.bootstrap_B)
            hi_idx = int(0.975 * args.bootstrap_B) - 1
            h1 = {
                "n_paired_rows": n,
                "delta_mean": statistics.mean(deltas),
                "delta_ci_lo": boots[lo_idx],
                "delta_ci_hi": boots[hi_idx],
                "h1_floor": 0.10,
                "verdict": _verdict(statistics.mean(deltas), boots[lo_idx], 0.10),
            }

        # H2 (contamination): |Δ_orig - Δ_paraphrase|. Same paired
        # bootstrap shape, on the orig - paraphrase difference of lifts.
        h2: dict[str, Any] = {}
        common_para = sorted(
            set(pk[(SYSTEM_DEBATE, ARM_PARAPHRASE)]) & set(pk[(SYSTEM_BASELINE, ARM_PARAPHRASE)])
        )
        if common_orig and common_para:
            common_both = sorted(set(common_orig) & set(common_para))
            lift_orig = {
                r: pk[(SYSTEM_DEBATE, ARM_ORIG)][r] - pk[(SYSTEM_BASELINE, ARM_ORIG)][r]
                for r in common_both
            }
            lift_para = {
                r: pk[(SYSTEM_DEBATE, ARM_PARAPHRASE)][r] - pk[(SYSTEM_BASELINE, ARM_PARAPHRASE)][r]
                for r in common_both
            }
            lift_diffs = [abs(lift_orig[r] - lift_para[r]) for r in common_both]
            if lift_diffs:
                import statistics

                h2 = {
                    "n_paired_rows": len(common_both),
                    "lift_diff_mean": statistics.mean(lift_diffs),
                    "h2_ceiling": 0.05,
                    "verdict": "PASS" if statistics.mean(lift_diffs) < 0.05 else "FAIL",
                }

        # H3 — disagreement-decay trip rate (observational)
        debate_cells = [c for c in cells if c.system == SYSTEM_DEBATE]
        h3 = {
            "n_debate_cells": len(debate_cells),
            "n_amplification_warnings": sum(
                1 for c in debate_cells if c.debate_amplification_warning
            ),
            "fraction_warnings": (
                sum(1 for c in debate_cells if c.debate_amplification_warning)
                / max(1, len(debate_cells))
            ),
            "mean_family_overlap": (
                sum(c.debate_family_overlap or 0.0 for c in debate_cells)
                / max(1, len(debate_cells))
            ),
        }

        # H5 — cost ratio
        h5: dict[str, Any] = {}
        baseline_calls = sum(c.lm_calls for c in cells if c.system == SYSTEM_BASELINE)
        debate_calls = sum(c.lm_calls for c in cells if c.system == SYSTEM_DEBATE)
        baseline_n = sum(1 for c in cells if c.system == SYSTEM_BASELINE)
        debate_n = sum(1 for c in cells if c.system == SYSTEM_DEBATE)
        if baseline_n and debate_n:
            baseline_per = baseline_calls / baseline_n
            debate_per = debate_calls / debate_n
            h5 = {
                "baseline_calls_per_cell": baseline_per,
                "debate_calls_per_cell": debate_per,
                "ratio": debate_per / max(0.001, baseline_per),
                "expected_range": "6.0-9.0",
                "sanity": (
                    "ok"
                    if 6.0 <= (debate_per / max(0.001, baseline_per)) <= 9.0
                    else "out-of-range"
                ),
            }

        payload: dict[str, Any] = {
            "pre_reg": "docs/exp/EXP-059-iterated-debate-vs-theorem-prover.md",
            "baseline_model": args.baseline_model,
            "debater_models": args.debater_models,
            "n_rows": len(pairs),
            "n_seeds": len(seeds),
            "arms": list(ALL_ARMS),
            "systems": systems,
            "bootstrap_B": args.bootstrap_B,
            "wall_seconds": wall,
            "run_id": exp_run.run_id,
            "trace_path": str(exp_run.trace_path),
            "corpus_path": str(args.corpus),
            "arm_pass_at_k_by_system": arm_summary,
            "h1_primary_debate_vs_baseline_orig": h1,
            "h2_contamination_lift_invariance": h2,
            "h3_amplification_signal": h3,
            "h5_cost_ratio": h5,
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
                    "debate_winner_idx": c.debate_winner_idx,
                    "debate_amplification_warning": c.debate_amplification_warning,
                    "debate_family_overlap": c.debate_family_overlap,
                    "debate_rounds_disagreement": c.debate_rounds_disagreement,
                    "attempts_verified": c.attempts_verified,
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
            exp_run.log_metric("h2_lift_diff_mean", h2["lift_diff_mean"])
            exp_run.set_tag("h2_verdict", h2["verdict"])
        if h5:
            exp_run.log_metric("h5_cost_ratio", h5["ratio"])
        exp_run.set_tag("exp_slug", "EXP-059")
        if bail_triggered_prefix is not None:
            exp_run.set_tag("fast_bail", "true")
            exp_run.set_tag("fast_bail_error_prefix", bail_triggered_prefix[:60])

        print(
            f"[exp059] done wall={wall:.0f}s "
            f"h1_verdict={h1.get('verdict', '?')} "
            f"h2_verdict={h2.get('verdict', '?')} "
            f"cost_ratio={h5.get('ratio', float('nan')):.2f}",
            file=sys.stderr,
        )

    job.log(
        f"h1={h1.get('verdict', '?')} h2={h2.get('verdict', '?')} "
        f"cost_ratio={h5.get('ratio', float('nan')):.2f}"
    )
    job.__exit__(None, None, None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
