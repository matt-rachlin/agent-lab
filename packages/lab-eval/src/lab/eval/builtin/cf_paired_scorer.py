"""cf_paired_scorer: catastrophic-forgetting paired-eval scorer.

A "meta" evaluator: it does not score one (run, task) in isolation.
Instead it compares two models on the SAME tasks, computes per-task
deltas, and flags whether the candidate (post-FT) regressed against the
baseline (frozen pre-FT) on a general-capability eval suite.

Used by EXP-049 (GRPO-Toolcall-01) as the hard dispatch gate that
catches catastrophic forgetting from RL fine-tuning before sweep
dispatch. The pre-registration cites
``packages/lab-eval/src/lab/eval/builtin/cf_paired_scorer.py``.

Statistical method:

  * Pair scores by task_id (only tasks where BOTH models have a row
    in ``experiment_runs`` count). Average over seeds within a model
    per task (the paired observation is mean baseline vs mean
    candidate at the task level).
  * Paired bootstrap (B=10000, seed=20260618) over task-level
    deltas → 95% CI on mean delta.
  * ``regressed = True`` iff
      ``paired_delta < -regression_threshold AND ci_upper < 0``
    (the CI must EXCLUDE 0 on the negative side — a wide CI that
    straddles zero is inconclusive, not a confirmed regression).

API surface:

  * ``CFPairedConfig`` — Pydantic model, the input.
  * ``CFPairedResult`` — Pydantic model, the output.
  * ``score_cf_paired(config) -> CFPairedResult`` — the entry point
    callers actually use. Pulls rows from ``experiment_runs`` joined
    with ``eval_results`` and ``models`` for the named suite.
  * ``score_cf_paired_from_rows(...)`` — pure function for tests; the
    DB-touching wrapper unit-tests through this.
  * ``cf_paired`` — registered as
    ``@evaluator(name="cf_paired", version="1.0", category="meta")``
    so it appears in the registry surface (``lab eval ls`` /
    ``register_all``). The decorated function is a thin stub that
    returns ``EvalResult.skip(...)`` for the single-(run,task) entry
    path; meta evaluators are exercised via ``score_cf_paired``.
"""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, Field

from lab.eval.framework import EvalResult, RunRow, TaskRow, evaluator

_BOOTSTRAP_ITERATIONS = 10_000
_BOOTSTRAP_SEED = 20260618


class CFPairedConfig(BaseModel):
    """Inputs for the CF paired-eval scorer."""

    baseline_model: str = Field(
        ..., description="Frozen pre-FT model's litellm_id (e.g. 'qwen3-4b')."
    )
    candidate_model: str = Field(
        ..., description="Post-FT model's litellm_id (e.g. 'qwen3-4b-grpo-toolcall-s1')."
    )
    eval_suite: str = Field(
        ..., description="Suite slug to evaluate against (e.g. 'mmlu-stem-mini')."
    )
    regression_threshold: float = Field(
        default=0.02,
        description="Absolute delta below which a drop counts as regression (default 2pp).",
    )


class CFPairedResult(BaseModel):
    """Outputs from the CF paired-eval scorer."""

    baseline_mean: float
    candidate_mean: float
    paired_delta: float
    ci_lower: float
    ci_upper: float
    regressed: bool
    n_paired: int
    per_task_deltas: dict[str, float]


# ---------------------------------------------------------------------------
# Pure scoring core — used by the DB wrapper AND by tests directly.
# ---------------------------------------------------------------------------


def _bootstrap_ci(
    deltas: Sequence[float],
    *,
    iterations: int = _BOOTSTRAP_ITERATIONS,
    seed: int = _BOOTSTRAP_SEED,
    alpha: float = 0.05,
) -> tuple[float, float]:
    """Paired bootstrap on the per-task deltas → (lower, upper)."""
    n = len(deltas)
    if n == 0:
        return 0.0, 0.0
    rng = random.Random(seed)  # noqa: S311 — pseudo-random is correct for paired bootstrap
    means: list[float] = []
    for _ in range(iterations):
        sample = [deltas[rng.randrange(n)] for _ in range(n)]
        means.append(sum(sample) / n)
    means.sort()
    lo_idx = max(0, int((alpha / 2) * iterations) - 1)
    hi_idx = min(iterations - 1, int((1 - alpha / 2) * iterations) - 1)
    return means[lo_idx], means[hi_idx]


def score_cf_paired_from_rows(
    *,
    baseline_rows: Sequence[tuple[str, float]],
    candidate_rows: Sequence[tuple[str, float]],
    regression_threshold: float = 0.02,
) -> CFPairedResult:
    """Score from (task_id, score) tuples per model.

    This is the pure-function core. The DB wrapper assembles the rows
    from ``eval_results``; tests stub them directly. Multiple rows per
    task_id (different seeds) are averaged before pairing.
    """
    base_by_task: dict[str, list[float]] = defaultdict(list)
    for tid, score in baseline_rows:
        base_by_task[tid].append(float(score))
    cand_by_task: dict[str, list[float]] = defaultdict(list)
    for tid, score in candidate_rows:
        cand_by_task[tid].append(float(score))

    shared = sorted(set(base_by_task) & set(cand_by_task))
    per_task_deltas: dict[str, float] = {}
    base_means: list[float] = []
    cand_means: list[float] = []
    deltas: list[float] = []
    for tid in shared:
        b = sum(base_by_task[tid]) / len(base_by_task[tid])
        c = sum(cand_by_task[tid]) / len(cand_by_task[tid])
        base_means.append(b)
        cand_means.append(c)
        d = c - b
        per_task_deltas[tid] = d
        deltas.append(d)

    n_paired = len(deltas)
    if n_paired == 0:
        return CFPairedResult(
            baseline_mean=0.0,
            candidate_mean=0.0,
            paired_delta=0.0,
            ci_lower=0.0,
            ci_upper=0.0,
            regressed=False,
            n_paired=0,
            per_task_deltas={},
        )

    baseline_mean = sum(base_means) / n_paired
    candidate_mean = sum(cand_means) / n_paired
    paired_delta = candidate_mean - baseline_mean
    ci_lower, ci_upper = _bootstrap_ci(deltas)
    # Regression: candidate dropped MORE than the threshold AND the CI
    # excludes 0 on the negative side (entirely below zero).
    regressed = paired_delta < -regression_threshold and ci_upper < 0.0
    return CFPairedResult(
        baseline_mean=baseline_mean,
        candidate_mean=candidate_mean,
        paired_delta=paired_delta,
        ci_lower=ci_lower,
        ci_upper=ci_upper,
        regressed=regressed,
        n_paired=n_paired,
        per_task_deltas=per_task_deltas,
    )


# ---------------------------------------------------------------------------
# DB wrapper — pulls per-(model, task) eval rows then delegates.
# ---------------------------------------------------------------------------


_PAIRED_QUERY_SQL = """
SELECT m.litellm_id, t.slug, e.score
FROM eval_results e
JOIN experiment_runs r ON r.run_id = e.run_id
JOIN models m           ON m.model_id = r.model_id
JOIN tasks t            ON t.task_id  = r.task_id
WHERE m.litellm_id = ANY(%(models)s)
  AND t.suite       = %(suite)s
  AND r.status      = 'done'
"""


def _fetch_paired_rows(
    baseline_model: str, candidate_model: str, eval_suite: str
) -> tuple[list[tuple[str, float]], list[tuple[str, float]]]:
    """Pull (task_slug, score) tuples for each model from Postgres."""
    # Lazy import — keeps test collection cheap and avoids needing
    # psycopg in pure-logic test paths.
    import psycopg

    from lab.core.settings import get_settings

    baseline: list[tuple[str, float]] = []
    candidate: list[tuple[str, float]] = []
    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(
            _PAIRED_QUERY_SQL,
            {"models": [baseline_model, candidate_model], "suite": eval_suite},
        )
        for litellm_id, task_slug, score in cur.fetchall():
            row = (str(task_slug), float(score))
            if litellm_id == baseline_model:
                baseline.append(row)
            elif litellm_id == candidate_model:
                candidate.append(row)
    return baseline, candidate


def score_cf_paired(config: CFPairedConfig) -> CFPairedResult:
    """Score a baseline-vs-candidate pair on a named suite.

    Entry point for callers (EXP-049 dispatch gate, ``lab eval cf``
    CLI). Returns a populated ``CFPairedResult`` with the verdict in
    ``.regressed``.
    """
    baseline_rows, candidate_rows = _fetch_paired_rows(
        config.baseline_model, config.candidate_model, config.eval_suite
    )
    return score_cf_paired_from_rows(
        baseline_rows=baseline_rows,
        candidate_rows=candidate_rows,
        regression_threshold=config.regression_threshold,
    )


# ---------------------------------------------------------------------------
# Registry stub — surfaces in `lab eval ls` and the evaluators DB table.
# ---------------------------------------------------------------------------


@evaluator(
    name="cf_paired",
    version="1.0",
    description=(
        "Catastrophic-forgetting paired-eval scorer. Compares a frozen "
        "pre-FT baseline against a post-FT candidate on a general-"
        "capability eval suite; per-task paired bootstrap (B=10000) → "
        "regressed verdict. Meta evaluator — not invoked per (run, task); "
        "call score_cf_paired(CFPairedConfig(...)) directly."
    ),
    threshold=0.0,  # threshold semantic doesn't apply to meta evaluators
    category="meta",
)
def cf_paired(run: RunRow, task: TaskRow, **_: Any) -> EvalResult:
    """Single-(run, task) entry path is a no-op skip.

    The meta evaluator surface is ``score_cf_paired(CFPairedConfig)``.
    Registering through ``@evaluator`` keeps the scorer discoverable in
    the registry + evaluators DB table (so it appears in
    ``lab eval ls``); the framework's serial apply loop must not crash
    if a meta evaluator is included in a run, hence the skip.
    """
    return EvalResult.skip(
        "cf_paired is a meta evaluator; call score_cf_paired(CFPairedConfig(...)) "
        "instead of applying per (run, task)."
    )
