"""In-step rubric-judge application (F-032 followup #4, EXP-030b prep).

F-032 §"What this means" identified that EXP-030 v4 emitted a spurious
``tier-0-measured: fail`` because the scoreboard mirror ran before
``lab eval apply`` had populated ``eval_results``. The proximate cause was
that the sweep runner and the judge stack ran disjointly — cells finished,
the scoreboard mirror ran, then judges ran out-of-band. This module is the
operational fix for EXP-030b's weekly frozen-seed arm: when
``cell.config.extra["judge_apply_inline"]`` is truthy, the rubric judge
stack applies to the cell's just-produced response IN-STEP and the per-cell
``rubric_scores`` block lands alongside the cell's ``raw_response`` (so the
MinIO trace carries it) plus in ``eval_results`` (so the scoreboard mirror
sees populated rows immediately).

Daily-eval and weekly-review readers then consume pre-computed scores
instead of post-hoc joining a separately-dispatched ``lab eval apply`` run.

**Stack** — the four rubric evaluators EXP-030 v4 already used:

1. ``not_empty`` (deterministic)
2. ``citation_url_check`` (deterministic)
3. ``llm_judge_research_grounded`` (llm_judge → default ``glm-5.1-cloud``)
4. ``llm_judge_quality`` (llm_judge → default ``glm-5.1-cloud``)

**Schema** of ``rubric_scores`` (matches the columns EXP-030 v4 analysis
expects so downstream tooling does NOT need a rewrite):

.. code-block:: python

    {
        "<evaluator_name>": {
            "score": float | None,      # None when skipped or errored
            "passed": bool | None,      # None when skipped or errored
            "skipped": bool,            # True when evaluator chose to skip
            "skip_reason": str | None,
            "reasoning": str | None,
            "error": str | None,        # populated iff the evaluator raised
        },
        ...
    }

Per-judge errors are recorded under ``error`` so one judge crash never
crashes the cell — every other judge still runs and lands.

**Best-effort persistence**: failures writing into ``eval_results`` log a
warning and do NOT raise. The ``raw_response.rubric_scores`` block in the
MinIO trace is the source of truth either way; the eval_results write is a
convenience for the scoreboard mirror.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from lab.observability.log import get_logger
from lab.sweep.runner.schedule import Cell, CellResult

log = get_logger(__name__)

#: Canonical order of the EXP-030 v4 rubric stack. Daily-eval / weekly-review
#: analysers iterate this list to surface the four axes. Changing the order
#: here is a downstream-tooling break — coordinate with the analysis scripts
#: before reordering.
RUBRIC_EVALUATOR_NAMES: tuple[str, ...] = (
    "not_empty",
    "citation_url_check",
    "llm_judge_research_grounded",
    "llm_judge_quality",
)

#: Default judge model — matches the ``_JUDGE_DEFAULT`` set on
#: ``llm_judge_research_grounded`` and ``llm_judge_quality``. Operators
#: override per sweep via ``extra["judge_apply_inline_model"]``.
DEFAULT_JUDGE_MODEL = "glm-5.1-cloud"


def _empty_rubric_score(*, skip_reason: str) -> dict[str, Any]:
    """The wire shape used when a judge can't run (no response_text, etc.)."""
    return {
        "score": None,
        "passed": None,
        "skipped": True,
        "skip_reason": skip_reason,
        "reasoning": None,
        "error": None,
    }


def _eval_result_to_rubric_entry(result: Any) -> dict[str, Any]:
    """Map an :class:`lab.eval.framework.EvalResult` into the rubric_scores wire shape."""
    # EvalResult is a frozen dataclass; convert via asdict and project the
    # fields we want to expose. Keeping the projection explicit means a new
    # EvalResult field doesn't silently leak into the trace.
    d = asdict(result)
    return {
        "score": d.get("score"),
        "passed": d.get("passed"),
        "skipped": bool(d.get("skipped")),
        "skip_reason": d.get("skip_reason"),
        "reasoning": d.get("reasoning"),
        "error": None,
    }


def _build_run_row(*, cell: Cell, cell_result: CellResult) -> Any:
    """Synthesize a :class:`lab.eval.framework.RunRow` from the in-memory cell.

    We don't round-trip through Postgres — at this point in the runner the
    cell has only the in-memory data, and the judges only need
    ``response_text`` + ``model_litellm_id`` to score. The other RunRow fields
    are present for completeness so a judge that wants ``tokens_in`` / etc.
    can read them.
    """
    from lab.eval.framework import RunRow

    return RunRow(
        run_id=cell.run_id,
        experiment_id=cell.experiment_id,
        model_id=cell.model_id,
        model_litellm_id=cell.model_litellm_id,
        task_id=cell.task_id,
        seed=cell.seed,
        status=cell_result.status,
        tokens_in=cell_result.tokens_in,
        tokens_out=cell_result.tokens_out,
        latency_ms=cell_result.latency_ms,
        cost_usd=cell_result.cost_usd,
        trace_path=None,
        response_text=cell_result.response_text,
    )


def _build_task_row(*, cell: Cell) -> Any:
    """Synthesize a :class:`lab.eval.framework.TaskRow` from ``cell.task_payload``.

    The sweep cell only knows ``task_id`` + ``task_slug`` + ``task_payload``;
    the ``suite`` / ``category`` / ``difficulty`` columns aren't on Cell, but
    the rubric judges don't read them (they read ``payload["rubric"]`` +
    ``payload["input"]``). We hand them empty strings/None so the dataclass
    constructs cleanly.
    """
    from lab.eval.framework import TaskRow

    return TaskRow(
        task_id=cell.task_id,
        suite="",
        slug=cell.task_slug,
        category=None,
        difficulty=None,
        payload=cell.task_payload,
    )


def _make_inline_judge(*, model: str) -> Any:
    """Construct a judge callable for the in-step apply phase.

    Lazy-imported so a cell that never opts in to inline judging doesn't
    pay the ``make_judge`` import cost (which pulls litellm).
    """
    from lab.eval.judge import make_judge

    return make_judge(model=model)


def apply_rubric_inline(
    *,
    cell: Cell,
    cell_result: CellResult,
    judge_model: str = DEFAULT_JUDGE_MODEL,
) -> dict[str, dict[str, Any]]:
    """Run the EXP-030 v4 rubric stack against ``cell_result`` and return the
    ``rubric_scores`` block to land on the cell.

    Each evaluator runs independently; a crashing judge populates
    ``rubric_scores[name]["error"]`` and does NOT abort the loop. Deterministic
    evaluators (``not_empty``, ``citation_url_check``) run with ``judge=None``;
    LLM-judge evaluators receive a freshly-constructed judge.

    Returns a dict keyed by evaluator name with the shape documented in this
    module's docstring. The returned mapping is JSON-serialisable so it can be
    embedded into ``cell.raw_response`` for the MinIO trace.
    """
    # Lazy import so non-inline cells don't load the eval registry on startup.
    from lab.eval.builtin import register_all
    from lab.eval.framework import get_registry

    rubric_scores: dict[str, dict[str, Any]] = {}

    if cell_result.response_text is None or not cell_result.response_text.strip():
        # No surface to score. Skip all four with a uniform reason so the
        # downstream analyser still sees the keys.
        for name in RUBRIC_EVALUATOR_NAMES:
            rubric_scores[name] = _empty_rubric_score(skip_reason="empty response_text")
        return rubric_scores

    register_all()
    registry = get_registry()

    # Build the (RunRow, TaskRow) inputs once and reuse across evaluators.
    run_row = _build_run_row(cell=cell, cell_result=cell_result)
    task_row = _build_task_row(cell=cell)

    # Construct the judge lazily so a deterministic-only sweep (axes-only
    # rubric, no llm_judge configured) doesn't fire litellm.
    judge_fn: Any | None = None

    for name in RUBRIC_EVALUATOR_NAMES:
        entry = registry.get(name)
        if entry is None:
            rubric_scores[name] = {
                "score": None,
                "passed": None,
                "skipped": True,
                "skip_reason": f"evaluator {name!r} not registered",
                "reasoning": None,
                "error": None,
            }
            continue
        kwargs: dict[str, Any] = {}
        if entry.category == "llm_judge":
            if judge_fn is None:
                try:
                    judge_fn = _make_inline_judge(model=judge_model)
                except Exception as exc:
                    rubric_scores[name] = {
                        "score": None,
                        "passed": None,
                        "skipped": False,
                        "skip_reason": None,
                        "reasoning": None,
                        "error": f"judge construction failed: {exc!r}",
                    }
                    continue
            kwargs["judge"] = judge_fn
        try:
            result = entry.fn(run_row, task_row, **kwargs)
        except Exception as exc:
            log.warning(
                "judge_apply_inline_evaluator_error",
                run_id=cell.run_id,
                evaluator=name,
                error=str(exc),
            )
            rubric_scores[name] = {
                "score": None,
                "passed": None,
                "skipped": False,
                "skip_reason": None,
                "reasoning": None,
                "error": f"{type(exc).__name__}: {exc}",
            }
            continue
        rubric_scores[name] = _eval_result_to_rubric_entry(result)
    return rubric_scores


def _persist_rubric_eval_results(
    *,
    run_id: str,
    rubric_scores: dict[str, dict[str, Any]],
) -> None:
    """Write each non-skipped, non-errored rubric score into ``eval_results``.

    Mirror of :func:`_persist_bfcl_eval_result` for the rubric stack —
    upserts an evaluator row per judge (so the scoreboard mirror can join
    against ``eval_results`` without needing ``lab eval apply`` to have
    run separately), then upserts the per-(run, evaluator) score.

    Skipped / errored scores are NOT written; ``eval_results`` is reserved
    for scored outcomes (matches the framework's ``_insert_eval_result``
    contract, which also skips ``EvalResult.skipped``).

    Best-effort: any psycopg failure is logged and swallowed. The
    MinIO trace's ``rubric_scores`` block is still the source of truth.
    """
    import psycopg
    from psycopg.types.json import Json

    from lab.core.settings import get_settings

    # Per-evaluator metadata mirrors the @evaluator decorator declarations in
    # packages/lab-eval/src/lab/eval/builtin/{not_empty,citation_url_check,
    # llm_judge_quality,research_grounded_judge}.py. Kept inline here so the
    # sweep runner can land rows without invoking register_all() in this
    # process (which is what `_persist_bfcl_eval_result` does for the same
    # reason — the sweep runner deliberately does not pre-load every
    # evaluator on startup).
    evaluator_meta = {
        "not_empty": (
            "1.0",
            "deterministic",
            "lab.eval.builtin.not_empty.not_empty",
            1.0,
        ),
        "citation_url_check": (
            "1.0",
            "deterministic",
            "lab.eval.builtin.citation_url_check.citation_url_check",
            1.0,
        ),
        "llm_judge_research_grounded": (
            "1.0",
            "llm_judge",
            "lab.eval.builtin.research_grounded_judge.llm_judge_research_grounded",
            0.7,
        ),
        "llm_judge_quality": (
            "1.0",
            "llm_judge",
            "lab.eval.builtin.llm_judge_quality.llm_judge_quality",
            0.7,
        ),
    }

    try:
        with (
            psycopg.connect(get_settings().pg_dsn) as conn,
            conn.cursor() as cur,
        ):
            for name, entry in rubric_scores.items():
                meta = evaluator_meta.get(name)
                if meta is None:
                    continue
                if entry.get("error") or entry.get("skipped"):
                    continue
                score_val = entry.get("score")
                if score_val is None:
                    continue
                version, category, module_path, threshold = meta
                cur.execute(
                    """
                    INSERT INTO evaluators
                        (name, version, category, module_path, threshold, registered_at)
                    VALUES (%s, %s, %s, %s, %s, NOW())
                    ON CONFLICT (name, version) DO UPDATE SET
                        module_path = EXCLUDED.module_path,
                        threshold   = EXCLUDED.threshold,
                        category    = EXCLUDED.category
                    RETURNING evaluator_id
                    """,
                    (name, version, category, module_path, threshold),
                )
                row = cur.fetchone()
                if row is None:
                    continue
                evaluator_id = int(row[0])
                passed = entry.get("passed")
                if passed is None:
                    passed = float(score_val) >= float(threshold)
                raw_payload = {
                    "reasoning": entry.get("reasoning"),
                    "skipped": False,
                    "source": "judge_apply_inline",
                }
                cur.execute(
                    """
                    INSERT INTO eval_results
                        (run_id, evaluator_id, score, passed, raw, evaluated_at)
                    VALUES (%s, %s, %s, %s, %s, NOW())
                    ON CONFLICT (run_id, evaluator_id) DO UPDATE SET
                        score    = EXCLUDED.score,
                        passed   = EXCLUDED.passed,
                        raw      = EXCLUDED.raw,
                        evaluated_at = NOW()
                    """,
                    (run_id, evaluator_id, float(score_val), bool(passed), Json(raw_payload)),
                )
    except Exception as exc:
        log.warning(
            "judge_apply_inline_persist_failed",
            run_id=run_id,
            error=str(exc),
        )


__all__ = [
    "DEFAULT_JUDGE_MODEL",
    "RUBRIC_EVALUATOR_NAMES",
    "_persist_rubric_eval_results",
    "apply_rubric_inline",
]
