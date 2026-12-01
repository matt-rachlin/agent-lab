"""Persistence helpers: MinIO trace upload, DB insert/update, MLflow mirror."""

from __future__ import annotations

import contextlib
import json
from typing import Any

import psycopg
from psycopg.types.json import Json

from lab.core.settings import get_settings
from lab.observability.log import get_logger
from lab.sweep.config import RunConfig
from lab.sweep.runner.schedule import Cell, CellResult

log = get_logger(__name__)


def _persist_trace(*, run_id_: str, payload: dict[str, Any]) -> str:
    """Upload trace JSONL to MinIO. Returns the s3:// path."""
    from lab.core.minio_io import run_key, upload_bytes

    data = (json.dumps(payload) + "\n").encode()
    return upload_bytes(
        key=run_key(run_id_, "trace.jsonl"),
        data=data,
        content_type="application/x-ndjson",
    )


def _compute_cost_usd_if_missing(cell: Cell, result: CellResult) -> float | None:
    """Return a per-call cost_usd, computed from the tier price table when
    the cell path didn't produce one. Returns ``None`` when the model is
    unknown to the price table (so we never fabricate). Phase 0 #2."""
    if result.cost_usd is not None:
        return result.cost_usd
    try:
        from lab.observability.cost import compute_cost_usd

        computed = compute_cost_usd(
            cell.model_litellm_id,
            result.tokens_in,
            result.tokens_out,
        )
    except Exception:
        return None
    if computed is None:
        return None
    return float(computed)


def _insert_run(
    *,
    cell: Cell,
    result: CellResult,
    manifest_sha: str,
    trace_path: str | None,
) -> None:
    cost_usd = _compute_cost_usd_if_missing(cell, result)
    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO experiment_runs
                (run_id, experiment_id, model_id, task_id, config_hash, config, seed,
                 status, manifest_sha, trace_path, tokens_in, tokens_out, latency_ms,
                 cost_usd, error, started_at, completed_at)
            VALUES
                (%(run_id)s, %(experiment_id)s, %(model_id)s, %(task_id)s, %(config_hash)s,
                 %(config)s, %(seed)s, %(status)s, %(manifest_sha)s, %(trace_path)s,
                 %(tokens_in)s, %(tokens_out)s, %(latency_ms)s, %(cost_usd)s, %(error)s,
                 NOW(), NOW())
            ON CONFLICT (run_id) DO UPDATE SET
                status = EXCLUDED.status,
                manifest_sha = EXCLUDED.manifest_sha,
                trace_path = EXCLUDED.trace_path,
                tokens_in = EXCLUDED.tokens_in,
                tokens_out = EXCLUDED.tokens_out,
                latency_ms = EXCLUDED.latency_ms,
                cost_usd = EXCLUDED.cost_usd,
                error = EXCLUDED.error,
                completed_at = NOW();
            """,
            {
                "run_id": cell.run_id,
                "experiment_id": cell.experiment_id,
                "model_id": cell.model_id,
                "task_id": cell.task_id,
                "config_hash": cell.config_hash,
                "config": Json(cell.config.model_dump()),
                "seed": cell.seed,
                "status": result.status,
                "manifest_sha": manifest_sha,
                "trace_path": trace_path,
                "tokens_in": result.tokens_in,
                "tokens_out": result.tokens_out,
                "latency_ms": result.latency_ms,
                "cost_usd": cost_usd,
                "error": result.error,
            },
        )
    # Phase 15.2: additive mirror into MLflow. Best-effort, never blocks.
    _mirror_cell_to_mlflow(
        cell=cell,
        result=result,
        trace_path=trace_path,
        sandbox_image_hash=None,
        actual_turns=None,
        tool_call_count=None,
    )

    # ADR-026 (D2): increment per-actor per-day spend ledger so the
    # cross-run cap gate fires correctly. Phase 0 #2 wires
    # ``_compute_cost_usd_if_missing`` so the ledger now sees a value
    # whenever the model is in the tier price table — not just when the
    # cell path filled it. Best-effort: never block persistence on a
    # ledger failure.
    if cost_usd and cost_usd > 0:
        with contextlib.suppress(Exception):
            from lab.platform.model_tier import classify_tier
            from lab.platform.spend import record_spend

            tier = classify_tier(cell.model_litellm_id)
            actor = cell.experiment_slug.strip().lower()
            # Key on run_id so the ON CONFLICT DO UPDATE re-run path of
            # `_insert_run` (idempotent retry) records the spend exactly
            # once — closes the "double-counts on retries" review finding.
            record_spend(
                actor=actor,
                tier=tier,
                usd_spent=float(cost_usd),
                idempotency_key=cell.run_id,
            )


def _mirror_cell_to_mlflow(
    *,
    cell: Cell,
    result: CellResult,
    trace_path: str | None,
    sandbox_image_hash: str | None,
    actual_turns: int | None,
    tool_call_count: int | None,
) -> None:
    """Mirror one cell into MLflow + write back the assigned mlflow_run_id."""

    try:
        from lab.observability.mlflow_mirror import MlflowMirror

        metrics: dict[str, float] = {}
        if result.latency_ms is not None:
            metrics["latency_ms"] = float(result.latency_ms)
        if result.tokens_in is not None:
            metrics["tokens_in"] = float(result.tokens_in)
        if result.tokens_out is not None:
            metrics["tokens_out"] = float(result.tokens_out)
        if result.cost_usd is not None:
            metrics["cost_usd"] = float(result.cost_usd)
        if actual_turns is not None:
            metrics["actual_turns"] = float(actual_turns)
        if tool_call_count is not None:
            metrics["tool_call_count"] = float(tool_call_count)

        # Mirror eval scores (bfcl/exact/regex/json/judge/...) from eval_results so
        # single-turn & BFCL cells log their scores, not just latency/tokens. The
        # path-specific executor writes eval_results before this mirror runs; the
        # agent path logs score from the trajectory footer instead.
        with contextlib.suppress(Exception):
            with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
                cur.execute(
                    "SELECT ev.name, er.score FROM eval_results er "
                    "JOIN evaluators ev ON ev.evaluator_id = er.evaluator_id "
                    "WHERE er.run_id = %s AND er.score IS NOT NULL",
                    (cell.run_id,),
                )
                evs = {name: float(sc) for name, sc in cur.fetchall()}
            for name, sc in evs.items():
                metrics[f"score.{name}"] = sc
            if evs and "score" not in metrics:
                primary = (
                    "bfcl_ast_match",
                    "exact_match",
                    "regex_match",
                    "json_valid",
                    "llm_judge_quality",
                )
                metrics["score"] = next(
                    (evs[pk] for pk in primary if pk in evs), sum(evs.values()) / len(evs)
                )

        tags: dict[str, str] = {
            "model_backend": cell.model_backend,
            "config_hash": cell.config_hash,
            "config_name": cell.config.name,
        }
        if sandbox_image_hash:
            tags["sandbox_image_hash"] = sandbox_image_hash

        mlflow_run_id = MlflowMirror().log_run(
            cell.experiment_slug,
            cell.run_id,
            model=cell.model_litellm_id,
            task=cell.task_slug,
            seed=cell.seed,
            config=cell.config.model_dump(),
            metrics=metrics,
            tags=tags,
            artifact_uri=trace_path,
            status="FAILED" if result.status == "error" else "FINISHED",
        )
        if mlflow_run_id:
            with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
                cur.execute(
                    "UPDATE experiment_runs SET mlflow_run_id = %s WHERE run_id = %s",
                    (mlflow_run_id, cell.run_id),
                )
    except Exception:  # noqa: S110 — belt-and-suspenders; mirror already logs
        # The mirror already swallows everything; this is belt-and-suspenders.
        pass


def _slug_has_eval_results(experiment_slug: str) -> bool:
    """Return True iff the slug has at least one ``eval_results`` row landed.

    F-032 followup (2026-06-18): the v4 EXP-030 sweep tripped a false
    ``tier-0-measured: fail`` because the scoreboard mirror ran before
    ``lab eval apply <slug>`` had a chance to populate ``eval_results``.
    With no judge rows visible, every tier's gating axis evaluated to
    ``fail`` and got mirrored to MLflow as a real verdict. The right
    response is to ABSTAIN, not synthesize a verdict from absent data —
    if the eval pipeline hasn't run yet, we don't know the verdict yet.

    Best-effort: a DB error returns False so the mirror still abstains
    safely (better to not mirror than to mirror a wrong verdict).
    """
    sql = """
        SELECT 1
        FROM eval_results er
        JOIN experiment_runs r ON r.run_id = er.run_id
        JOIN experiments e     ON e.experiment_id = r.experiment_id
        WHERE e.slug = %s
        LIMIT 1
    """
    try:
        with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
            cur.execute(sql, (experiment_slug,))
            return cur.fetchone() is not None
    except Exception:
        return False


def _mirror_scoreboard_tags_to_mlflow(experiment_slug: str) -> None:
    """Compute tier verdicts and write them as MLflow experiment-level tags.

    Best-effort: any exception is logged and swallowed so the sweep finalize
    block can't be blocked by a scoreboard or MLflow failure.

    The tier status tags land on the MLflow *experiment* (not a run) so
    they appear in the experiment detail view alongside all per-cell runs.
    Tag keys: ``scoreboard.<tier>.status`` and ``scoreboard.<tier>.detail``.

    F-032 followup (2026-06-18): abstain (do not emit any verdict) when
    the slug has zero ``eval_results`` rows. Otherwise the mirror would
    synthesize ``tier-0-measured: fail`` from absent data, which was the
    EXP-030 v4 false-alarm class. ``lab eval apply <slug>`` runs out-of-band
    after the sweep finishes; the mirror has to tolerate that ordering.
    """
    try:
        from lab.analyze.scoreboard import TIERS, build_entries, evaluate_tier, query_verified_rows
        from lab.observability.mlflow_mirror import MlflowMirror

        if not _slug_has_eval_results(experiment_slug):
            log.info(
                "scoreboard_mlflow_mirror_abstain",
                reason="no eval_results for slug — eval apply hasn't run yet",
                slug=experiment_slug,
            )
            return

        rows = query_verified_rows()
        entries = build_entries(rows)
        if not entries:
            log.info(
                "scoreboard_mlflow_mirror_skipped", reason="no verified rows", slug=experiment_slug
            )
            return

        # Aggregate across all entries: take the worst (most conservative)
        # status per tier so a single model's failure surfaces at experiment level.
        _STATUS_RANK = {"pass": 0, "incomplete": 1, "fail": 2}
        from lab.analyze.scoreboard import TierVerdict

        agg_verdicts: list[TierVerdict] = []
        for tier in TIERS:
            per_entry = [evaluate_tier(e, tier) for e in entries]
            # Worst status wins for the experiment-level summary.
            worst = max(per_entry, key=lambda v: _STATUS_RANK.get(v.status, 0))
            agg_verdicts.append(worst)

        mirror = MlflowMirror()
        mirror.log_scoreboard_tags(experiment_slug, agg_verdicts)
        log.info(
            "scoreboard_mlflow_mirror_done",
            slug=experiment_slug,
            tiers={v.tier: v.status for v in agg_verdicts},
        )
    except Exception as _exc:
        log.warning("scoreboard_mlflow_mirror_failed", slug=experiment_slug, error=str(_exc))


def _persist_bfcl_eval_result(*, run_id: str, grade: dict[str, Any]) -> None:
    """Insert the BFCL AST score into ``eval_results`` (idempotent)."""

    passed = bool(grade.get("valid"))
    score = 1.0 if passed else 0.0
    raw_payload: dict[str, Any] = {
        "bfcl": grade,
    }
    # Ensure the evaluator row exists. The evaluator decorator may not
    # have been invoked in this process (the sweep runner does not call
    # `register_builtin_evaluators`); fall back to a direct upsert.
    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO evaluators (name, version, category, module_path)
            VALUES ('bfcl_ast_match', '1.0', 'deterministic',
                    'lab.eval.builtin.bfcl_ast_match')
            ON CONFLICT (name, version) DO NOTHING;
            """
        )
        cur.execute(
            "SELECT evaluator_id FROM evaluators WHERE name=%s AND version=%s;",
            ("bfcl_ast_match", "1.0"),
        )
        row = cur.fetchone()
        if row is None:
            return
        evaluator_id = int(row[0])
        cur.execute(
            """
            INSERT INTO eval_results (run_id, evaluator_id, score, passed, raw)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (run_id, evaluator_id) DO UPDATE SET
                score = EXCLUDED.score,
                passed = EXCLUDED.passed,
                raw = EXCLUDED.raw,
                evaluated_at = NOW();
            """,
            (run_id, evaluator_id, score, passed, Json(raw_payload)),
        )


def _advance_single_turn_validity(*, cell: Cell, config: RunConfig, result: CellResult) -> None:
    """Stage 0b #8 validity gate (single-turn path): advance raw -> validity_passed
    when the request was recorded and the model produced output. Fail-safe."""
    from lab.platform.trust import record_transition, single_turn_validity

    try:
        rep = single_turn_validity(
            request_sampling={
                "temperature": config.temperature,
                "top_p": config.top_p,
                "max_tokens": config.max_tokens,
            },
            response_text=result.response_text,
            raw_response=result.raw_response,
        )
        if rep.passed:
            record_transition(
                cell.run_id,
                "validity_passed",
                actor="system:single_turn_gate",
                evidence={"emitted": rep.emitted},
            )
        else:
            log.warning("validity_gate_failed", run_id=cell.run_id, violations=rep.violations)
    except Exception as exc:  # gate must never crash a sweep
        log.warning("validity_gate_error", run_id=cell.run_id, error=str(exc))


#: Preference order for picking the agent cell's "primary" score out of the
#: per-evaluator ``eval_results`` rows. Mirrors the logwriter's scorer
#: preference so the gate reasons about the same headline number the run row
#: carries. Falls back to the max score when none of these are present.
_AGENT_PRIMARY_SCORERS: tuple[str, ...] = (
    "end_state",
    "recall_at_k",
    "tool_correctness",
    "faithfulness",
    "trajectory_judge",
    "budget_respected",
    "llm_judge_quality",
    "llm_judge_research_grounded",
)


def _load_agent_scores(run_id: str) -> tuple[float | None, str | None, dict[str, float]]:
    """Return ``(primary_score, primary_scorer_name, breakdown)`` for a run.

    Reads the run's ``eval_results`` rows (evaluator name + score). Used by the
    agent validity gate to (a) decompose emission from correctness and (b) infer
    whether the scoring path used an LLM judge. Best-effort: a DB error or a run
    with no eval rows yet returns ``(None, None, {})`` so the gate degrades to
    "score unknown" rather than crashing (the agent path's ``lab eval apply``
    can land rows out-of-band, exactly like the scoreboard mirror tolerates)."""
    breakdown: dict[str, float] = {}
    try:
        with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT ev.name, er.score FROM eval_results er "
                "JOIN evaluators ev ON ev.evaluator_id = er.evaluator_id "
                "WHERE er.run_id = %s AND er.score IS NOT NULL",
                (run_id,),
            )
            breakdown = {str(name): float(sc) for name, sc in cur.fetchall()}
    except Exception:
        return None, None, {}
    if not breakdown:
        return None, None, {}
    for name in _AGENT_PRIMARY_SCORERS:
        if name in breakdown:
            return breakdown[name], name, breakdown
    # No preferred scorer present — take the max as the headline number.
    primary_name = max(breakdown, key=lambda k: breakdown[k])
    return breakdown[primary_name], primary_name, breakdown


def _advance_agent_validity(*, cell: Cell, config: RunConfig, result: CellResult) -> None:
    """Stage 0b #8 validity gate (agent + composition paths): advance a run
    raw -> validity_passed only when every D1 clause is satisfied or explicitly
    N/A-with-reason (see ``docs/protocols/research-agent-stage0.md`` §D1 and
    :mod:`lab.sweep.runner.agent_validity`).

    Inert for any cell whose ``raw_response`` is not an agent trajectory
    (``lab_agent``) or a composition pipeline (``pipeline``) — the single-turn
    and BFCL paths have their own gates and pass through untouched. Also inert
    for non-``done`` cells (an error cell never clears a validity gate).

    Fail-safe: a gate error must never crash a sweep. A blocked/failed clause
    (e.g. an unauthored judge gold set) holds the run at ``raw`` and is logged
    with the per-clause breakdown, mirroring the two sibling gates."""
    from lab.platform.trust import record_transition
    from lab.sweep.runner.agent_validity import (
        agent_validity,
        build_agent_evidence,
        build_suite_declaration,
    )

    try:
        evidence = build_agent_evidence(result.raw_response, task_payload=cell.task_payload)
        if evidence is None:
            return  # not an agent/composition trace — gate is inert here
        if result.status != "done":
            return  # error cells never clear a validity gate

        declaration = build_suite_declaration(
            suite=str(cell.task_payload.get("suite") or "agent"),
            extra=config.extra or {},
        )
        score, primary_scorer, breakdown = _load_agent_scores(cell.run_id)
        rep = agent_validity(
            evidence=evidence,
            declaration=declaration,
            request_sampling={
                "temperature": config.temperature,
                "top_p": config.top_p,
                "max_tokens": config.max_tokens,
            },
            score=score,
            primary_scorer=primary_scorer,
            score_breakdown=breakdown,
            is_done=result.status == "done",
        )
        actor = f"system:{evidence.path}_gate"
        if rep.passed:
            record_transition(
                cell.run_id,
                "validity_passed",
                actor=actor,
                evidence=rep.as_evidence(),
            )
        else:
            log.warning(
                "validity_gate_blocked",
                run_id=cell.run_id,
                path=evidence.path,
                blocked_on=rep.blocked_on,
                clauses=rep.as_evidence()["clauses"],
            )
    except Exception as exc:  # gate must never crash a sweep
        log.warning("validity_gate_error", run_id=cell.run_id, error=str(exc))


def _advance_bfcl_validity(
    *, cell: Cell, tools: Any, tool_choice: Any, bfcl_grade: dict[str, Any]
) -> None:
    """Stage 0b #8 validity gate: advance a BFCL cell raw -> validity_passed when
    the measurement is sound (request fidelity + preconditions; cf. F-017).
    Fail-safe — a gate error must never crash a sweep."""
    from lab.platform.trust import bfcl_validity, record_transition

    try:
        rep = bfcl_validity(
            request_tools=tools,
            tool_choice=tool_choice,
            bfcl_error_type=bfcl_grade.get("error_type"),
            passed=bfcl_grade.get("valid"),
        )
        if rep.passed:
            record_transition(
                cell.run_id,
                "validity_passed",
                actor="system:bfcl_gate",
                evidence={"emitted": rep.emitted, "correct": rep.correct},
            )
        else:
            log.warning("validity_gate_failed", run_id=cell.run_id, violations=rep.violations)
    except Exception as exc:  # gate must never crash a sweep
        log.warning("validity_gate_error", run_id=cell.run_id, error=str(exc))
