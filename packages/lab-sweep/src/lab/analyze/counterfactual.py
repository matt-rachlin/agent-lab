"""Counterfactual replay (B10, 2026-06-17).

Re-runs a composition_pipeline cell with one stage's output replaced by a
substitute (e.g., the "perfect" answer, a known-good baseline, or a
deliberately-broken output to stress later stages). Lets the harness
answer counterfactual questions like:

- "Would the pipeline have succeeded if the verifier hadn't pruned this
  citation?" (swap verifier's input to inject a known-good researcher
  output, see if verifier still prunes)
- "Is stage N the actual fault, or would the pipeline have failed
  anyway?" (swap stage N's output with a known-good and replay)

This is the foundation for **causal** composition_attribution — the
labeler currently does **correlational** attribution from
``stage_outputs`` + eval verdict; counterfactual replay turns
correlation into causation per CAR (arXiv:2606.08275),
CausalFlow (arXiv:2605.25338), Reflect (arXiv:2606.09071).

v0 (landed 2026-06-17):
- Pure-function :func:`replay_remaining_stages` + :func:`diff_pipeline_results`.

v1 (this module, B10 2026-06-17):
- :func:`rehydrate_stages_from_run` — DB-driven stage list rebuild via
  STAGE_REGISTRY; returns the same ``(name, Stage)`` shape v0 takes.
- :func:`replay_run_with_swap` — orchestrates rehydration + replay + diff.
- :func:`persist_counterfactual` — upserts to ``composition_counterfactuals``.
- CLI: ``lab analyze counterfactual <run_id> --swap-stage N --substitute S``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from lab.platform.composition import PipelineResult, Stage, pipeline


def replay_remaining_stages(
    stages: list[tuple[str, Stage]],
    substitute: Any,
    start_index: int,
) -> PipelineResult:
    """Run ``stages[start_index:]`` with ``substitute`` as initial input.

    Returns a :class:`PipelineResult`. The result's ``stage_outputs``
    list is the SUBSET starting from ``start_index`` (so a caller
    comparing against the original run's outputs should align with
    ``original.stage_outputs[start_index:]`` if matching positions).

    Raises ``ValueError`` if ``start_index`` is out of range.
    """
    if start_index < 0 or start_index > len(stages):
        raise ValueError(f"start_index {start_index} out of range for {len(stages)} stages")
    return pipeline(stages[start_index:], initial_input=substitute)


def diff_pipeline_results(original: PipelineResult, replay: PipelineResult) -> dict[str, Any]:
    """Compute a structural diff between an original and a replay.

    Returns a dict with:
    - ``original_ok`` / ``replay_ok`` — pipeline-level success flags
    - ``flip``: one of ``ok_to_fail``, ``fail_to_ok``, ``stayed_ok``,
      ``stayed_fail`` — the counterfactual delta
    - ``original_error`` / ``replay_error`` — error strings (or None)

    The ``flip`` field is the lead diagnostic: ``fail_to_ok`` means
    swapping the stage's output IS the cause (the pipeline succeeds
    when the bad output is replaced). ``stayed_fail`` means the
    swap doesn't help — the fault is elsewhere or downstream.
    """
    if original.ok and replay.ok:
        flip = "stayed_ok"
    elif original.ok and not replay.ok:
        flip = "ok_to_fail"
    elif not original.ok and replay.ok:
        flip = "fail_to_ok"
    else:
        flip = "stayed_fail"
    return {
        "original_ok": original.ok,
        "replay_ok": replay.ok,
        "flip": flip,
        "original_error": original.error,
        "replay_error": replay.error,
        "original_error_stage": original.error_stage_name,
        "replay_error_stage": replay.error_stage_name,
    }


def _read_trace_stage_outputs(trace_path: str) -> list[Any]:
    """Pull ``stage_outputs`` from the MinIO-stored trace.jsonl for a run.

    The composition cell uploads one line whose
    ``raw_response.pipeline.stage_outputs`` is the per-stage output list.
    Returns it as-is so the caller can compare a replay against the
    original positions.

    Returns ``[]`` if the trace cannot be read or the field is missing.
    """
    if not trace_path or not trace_path.startswith("s3://"):
        return []
    from lab.core.minio_io import make_minio_client

    rest = trace_path.removeprefix("s3://")
    bucket, _, key = rest.partition("/")
    client = make_minio_client()
    resp = client.get_object(bucket, key)
    try:
        data = resp.read()
    finally:
        resp.close()
        resp.release_conn()
    lines = data.decode("utf-8").splitlines()
    if not lines:
        return []
    try:
        first = json.loads(lines[0])
    except json.JSONDecodeError:
        return []
    raw = first.get("raw_response") if isinstance(first, dict) else None
    if not isinstance(raw, dict):
        return []
    pipeline_blob = raw.get("pipeline")
    if not isinstance(pipeline_blob, dict):
        return []
    outputs = pipeline_blob.get("stage_outputs")
    return list(outputs) if isinstance(outputs, list) else []


def rehydrate_stages_from_run(
    run_id: str,
    *,
    litellm_key: str | None = None,
) -> tuple[list[tuple[str, Stage]], list[Any]]:
    """Reconstruct the ``(name, Stage)`` list for ``run_id`` plus original outputs.

    Reads the ``experiment_runs`` row, builds a minimal :class:`Cell` shim that
    carries the same model + scaffold + ``extra.stages`` config the original
    sweep used, then maps each stage name through
    :data:`lab.sweep.runner.composition_cell.STAGE_REGISTRY` to produce live
    factory-built stage callables suitable for replay.

    Returns ``(stages, original_stage_outputs)`` so the caller can both run
    the replay and diff against the originals at matching positions.

    Raises ``ValueError`` if the run isn't a ``composition_pipeline`` cell or
    is missing from ``experiment_runs``.
    """
    import psycopg

    from lab.core.settings import get_settings
    from lab.sweep.config import RunConfig
    from lab.sweep.runner.composition_cell import _build_stages
    from lab.sweep.runner.schedule import Cell

    with (
        psycopg.connect(get_settings().pg_dsn) as conn,
        conn.cursor() as cur,
    ):
        cur.execute(
            """
            SELECT er.run_id, er.experiment_id, er.model_id, er.task_id,
                   er.config, er.config_hash, er.seed, er.trace_path,
                   m.litellm_id, m.backend, e.slug,
                   t.slug, t.payload
            FROM experiment_runs er
            JOIN models m USING(model_id)
            JOIN experiments e USING(experiment_id)
            JOIN tasks t USING(task_id)
            WHERE er.run_id = %s
            """,
            (run_id,),
        )
        row = cur.fetchone()
    if row is None:
        raise ValueError(f"run_id {run_id!r} not found in experiment_runs")
    (
        rid,
        experiment_id,
        model_id,
        task_id,
        config_blob,
        config_hash,
        seed,
        trace_path,
        model_litellm_id,
        model_backend,
        experiment_slug,
        task_slug,
        task_payload,
    ) = row

    run_config = RunConfig.model_validate(config_blob)
    if run_config.scaffold != "composition_pipeline":
        raise ValueError(
            f"run {rid!r} scaffold is {run_config.scaffold!r}, not composition_pipeline"
        )

    cell = Cell(
        run_id=rid,
        experiment_id=experiment_id,
        experiment_slug=experiment_slug,
        model_id=model_id,
        model_litellm_id=model_litellm_id,
        model_backend=model_backend,
        task_id=task_id,
        task_slug=task_slug,
        task_payload=dict(task_payload) if task_payload else {},
        config=run_config,
        config_hash=config_hash,
        seed=seed,
    )
    stages = _build_stages(cell, litellm_key or "")
    original_outputs = _read_trace_stage_outputs(trace_path) if trace_path else []
    return stages, original_outputs


def _summarize_substitute(substitute: Any, *, limit: int = 200) -> str:
    """Stable short summary for storage in the upsert natural key."""
    if isinstance(substitute, str):
        return substitute[:limit]
    try:
        return json.dumps(substitute, default=str)[:limit]
    except (TypeError, ValueError):
        return str(substitute)[:limit]


def _stage_outputs_to_pipeline_result(
    original_outputs: list[Any],
    *,
    error_stage: int | None,
    error_stage_name: str | None,
    error: str | None,
) -> PipelineResult:
    """Build a PipelineResult shaped like the original run's outcome.

    Used to compare the replay against the stored original (no rerun of the
    original is needed — we trust the trace).
    """
    return PipelineResult(
        stage_outputs=list(original_outputs),
        final_output=original_outputs[-1] if original_outputs else None,
        error_stage=error_stage,
        error_stage_name=error_stage_name,
        error=error,
    )


def replay_run_with_swap(
    run_id: str,
    stage_index: int,
    substitute: Any,
    *,
    litellm_key: str | None = None,
) -> dict[str, Any]:
    """End-to-end DB-driven counterfactual replay.

    Rehydrates the run's stages, then re-executes ``stages[stage_index+1:]``
    with ``substitute`` standing in for stage ``stage_index``'s output.
    Compares the replay against the original run's outcome (read from the
    ``composition_attribution`` row + the trace).

    Returns a dict with:
    - ``run_id`` / ``stage_index_swapped`` / ``substitute_summary``
    - ``original_outputs`` (list, from trace)
    - ``replay_outputs`` (list, from the replay PipelineResult)
    - ``diff`` — full :func:`diff_pipeline_results` mapping

    Does NOT write to ``composition_counterfactuals`` — the CLI does that.
    """
    import psycopg

    from lab.core.settings import get_settings

    stages, original_outputs = rehydrate_stages_from_run(run_id, litellm_key=litellm_key)

    with (
        psycopg.connect(get_settings().pg_dsn) as conn,
        conn.cursor() as cur,
    ):
        cur.execute(
            """
            SELECT pipeline_ok, error_stage, error_stage_name, error
            FROM composition_attribution
            WHERE run_id = %s
            """,
            (run_id,),
        )
        attr_row = cur.fetchone()

    if attr_row is None:
        original_ok = True
        original_error: str | None = None
        original_error_stage: int | None = None
        original_error_stage_name: str | None = None
    else:
        original_ok, original_error_stage, original_error_stage_name, original_error = attr_row
    # PipelineResult.ok is derived from `error_stage is None`. If the original
    # failed but attribution left error_stage NULL, synthesize a sentinel so
    # the property reflects the truth.
    if not original_ok and original_error_stage is None:
        original_error_stage = max(0, len(original_outputs) - 1)
    original_pr = _stage_outputs_to_pipeline_result(
        original_outputs,
        error_stage=original_error_stage,
        error_stage_name=original_error_stage_name,
        error=None if original_ok else (original_error or "original failed"),
    )

    if stage_index < -1 or stage_index >= len(stages):
        raise ValueError(
            f"stage_index {stage_index} out of range for {len(stages)} stages "
            f"(use -1 to swap the initial input)"
        )
    replay_pr = replay_remaining_stages(stages, substitute, start_index=stage_index + 1)
    diff = diff_pipeline_results(original_pr, replay_pr)
    return {
        "run_id": run_id,
        "stage_index_swapped": stage_index,
        "substitute_summary": _summarize_substitute(substitute),
        "original_outputs": original_outputs,
        "replay_outputs": list(replay_pr.stage_outputs),
        "diff": diff,
    }


def persist_counterfactual(result: dict[str, Any]) -> int:
    """Upsert one counterfactual replay row, returning ``replay_id``."""
    import psycopg
    from psycopg.types.json import Json

    from lab.core.settings import get_settings

    diff = result["diff"]
    with (
        psycopg.connect(get_settings().pg_dsn) as conn,
        conn.cursor() as cur,
    ):
        cur.execute(
            """
            INSERT INTO composition_counterfactuals
                (run_id, stage_index_swapped, substitute_summary, flip,
                 original_ok, replay_ok, original_error_stage,
                 replay_error_stage, diff)
            VALUES (%(run_id)s, %(idx)s, %(sub)s, %(flip)s,
                    %(o_ok)s, %(r_ok)s, %(o_es)s, %(r_es)s, %(diff)s)
            ON CONFLICT (run_id, stage_index_swapped, substitute_summary)
            DO UPDATE SET
                flip                  = EXCLUDED.flip,
                original_ok           = EXCLUDED.original_ok,
                replay_ok             = EXCLUDED.replay_ok,
                original_error_stage  = EXCLUDED.original_error_stage,
                replay_error_stage    = EXCLUDED.replay_error_stage,
                diff                  = EXCLUDED.diff,
                replay_at             = NOW()
            RETURNING replay_id
            """,
            {
                "run_id": result["run_id"],
                "idx": result["stage_index_swapped"],
                "sub": result["substitute_summary"],
                "flip": diff["flip"],
                "o_ok": diff["original_ok"],
                "r_ok": diff["replay_ok"],
                "o_es": diff.get("original_error_stage"),
                "r_es": diff.get("replay_error_stage"),
                "diff": Json(diff),
            },
        )
        new_row = cur.fetchone()
    assert new_row is not None
    return int(new_row[0])


def _load_litellm_key(key_file: Path | None) -> str | None:
    """Read the litellm master key from a file (or settings default), best-effort.

    Returns ``None`` when no key file is configured — replays without a key
    will fail at the first body call that needs LiteLLM, which surfaces the
    misconfig rather than silently degrading.
    """
    if key_file is None:
        from lab.core.settings import get_settings

        candidate = get_settings().services_root / "litellm-master-key"
        if candidate.exists():
            return candidate.read_text().strip()
        return None
    return key_file.read_text().strip()


__all__ = [
    "_load_litellm_key",
    "_summarize_substitute",
    "diff_pipeline_results",
    "persist_counterfactual",
    "rehydrate_stages_from_run",
    "replay_remaining_stages",
    "replay_run_with_swap",
]
