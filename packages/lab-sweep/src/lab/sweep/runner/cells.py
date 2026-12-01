"""Cell dispatch: single-turn, BFCL, and agent path routing.

Design note: functions that the test suite patches via
``monkeypatch.setattr(runner_mod, "X", ...)`` are looked up through
``sys.modules["lab.sweep.runner"]`` at call time so the monkeypatch takes
effect.  Names that tests do NOT patch are imported normally at module level.
"""

from __future__ import annotations

import sys
from typing import Any, cast

from lab.observability.log import bind_run_context, clear_run_context, get_logger
from lab.observability.tracing import current_span_attrs, span
from lab.platform.model_pool import ModelPool, plan_for_cell
from lab.sweep.runner.bfcl_cell import _execute_bfcl_cell
from lab.sweep.runner.composition_cell import _is_composition_cell
from lab.sweep.runner.judge_panel_cell import _is_judge_panel_cell
from lab.sweep.runner.schedule import Cell, CellResult

log = get_logger(__name__)


def _r() -> Any:
    """Return the lab.sweep.runner package module (for late-bound lookups)."""
    return sys.modules["lab.sweep.runner"]


def _is_agent_cell(task_payload: dict[str, Any]) -> bool:
    """Return True if this cell needs the multi-turn agent path.

    Tasks shipped before Phase 6 default to `max_turns=1` and `tool_budget=0`
    so they continue to go through the single-turn fast path untouched.
    """

    max_turns = int(task_payload.get("max_turns") or 1)
    tool_budget = int(task_payload.get("tool_budget") or 0)
    return max_turns > 1 or tool_budget > 0


def _path_label(
    *, is_judge_panel: bool, is_composition: bool, is_bfcl: bool, is_agent: bool
) -> str:
    """Short label used for span tag + structured log path field."""
    if is_judge_panel:
        return "judge_panel"
    if is_composition:
        return "composition"
    if is_bfcl:
        return "bfcl"
    if is_agent:
        return "agent"
    return "single_turn"


def _is_bfcl_cell(task_payload: dict[str, Any]) -> bool:
    """True if the task uses the BFCL AST grader (Phase 17.5).

    BFCL cells bypass our MCP / sandbox machinery — the model is asked
    for a function call against a *published* schema, not invoked against
    any of our tool servers. The runner dispatches such cells to a
    dedicated lane that issues a single LiteLLM ``chat.completions``
    request with the example's tools list, then grades inline via the
    vendored AST checker.
    """

    rubric = task_payload.get("rubric") or {}
    if not isinstance(rubric, dict):
        return False
    return rubric.get("type") == "bfcl_ast" or rubric.get("bfcl_category") is not None


def execute_cell(
    cell: Cell,
    *,
    litellm_key: str,
    timeout: int,
    model_default_system: str | None = None,
    model_default_extra: dict[str, Any] | None = None,
    model_pool: ModelPool | None = None,
    skip_cell_lease: bool = False,
) -> CellResult:
    """Execute one matrix cell.

    Dispatches between the single-turn fast path (Phase 1-5 behaviour,
    unchanged) and the multi-turn agent path (Phase 6+). The fast path is
    preserved bit-for-bit - only cells whose task declares `max_turns > 1`
    or `tool_budget > 0` go through Inspect.

    If ``model_pool`` is provided (Phase 19c), declare a per-cell pipeline
    plan before dispatch and tear it down after. The plan triggers
    llama-swap pre-flight so the GGUF lands in the page cache, and
    explicit eviction post-cell so the VRAM is free for the next cell.
    Failures inside the model_pool are swallowed by design — the
    inference call below will trigger its own load if pre-flight no-op'd.

    ``skip_cell_lease`` (SGLang Phase 1 M1): when True the executor does NOT
    acquire the per-cell ``gpu_lease`` — the resident-batch dispatcher holds one
    lease for the whole concurrent batch, so a per-cell acquisition would
    serialize the concurrency it just enabled. The resident-batch path also
    passes ``model_pool=None`` here (lifecycle is hoisted to the sweep, M2).
    """
    # Late-bound: tests patch these on runner_mod.
    _pkg = _r()
    _gpu_lease = _pkg.gpu_lease
    _capture_manifest = _pkg.capture_manifest
    _execute_single_turn = _pkg._execute_single_turn
    _execute_bfcl_cell_fn = _pkg._execute_bfcl_cell
    _execute_agent_cell = _pkg._execute_agent_cell
    _execute_composition_cell_fn = _pkg._execute_composition_cell
    _execute_judge_panel_cell_fn = _pkg._execute_judge_panel_cell
    _is_local_backend = _pkg._is_local_backend

    # Scaffold-driven lanes (judge_panel, composition_pipeline) take precedence
    # over the task-payload-driven bfcl/agent checks: the scaffold is a
    # sweep-level decision that's orthogonal to the task's own multi-turn intent.
    # judge_panel is checked first — EXP-032 grades a fixed candidate; its tasks
    # (pbs-comp-research) carry max_turns>1 which would otherwise route to the
    # agent lane.
    is_judge_panel = _is_judge_panel_cell(cell.config)
    is_composition = (not is_judge_panel) and _is_composition_cell(cell.config)
    is_bfcl = (not is_judge_panel) and (not is_composition) and _is_bfcl_cell(cell.task_payload)
    is_agent = (
        (not is_judge_panel)
        and (not is_composition)
        and (not is_bfcl)
        and _is_agent_cell(cell.task_payload)
    )

    # `scaffold: plan_execute` only has meaning on the agent path — the
    # single-turn / BFCL lanes have no turn loop to plan for. Warn loudly
    # rather than fail: the cell still runs, but the operator should know
    # the A/B arm they configured is not what executed.
    if cell.config.scaffold == "plan_execute" and not is_agent:
        log.warning(
            "plan_execute_scaffold_ignored_non_agent_path",
            run_id=cell.run_id,
            task=cell.task_slug,
            path="bfcl" if is_bfcl else "single_turn",
        )

    # Phase 19c — declare per-cell pipeline plan so llama-swap pre-flights
    # the model into the page cache and we get explicit eviction at
    # cell-end. ``plan_for_cell`` derives side-models (embedder, reranker)
    # from the task's tools spec.
    if model_pool is not None:
        try:
            plan = plan_for_cell(
                pipeline_id=cell.run_id,
                model_id=cell.model_litellm_id,
                tools=(cell.task_payload.get("tools") if (is_agent or is_bfcl) else None),
            )
            model_pool.declare(plan)
            model_pool.step_start("cell")
        except Exception as exc:
            log.warning(
                "sweep_model_pool_declare_failed",
                run_id=cell.run_id,
                error=str(exc),
            )

    bind_run_context(
        run_id=cell.run_id,
        experiment_slug=cell.experiment_slug,
        model=cell.model_litellm_id,
        task=cell.task_slug,
        seed=cell.seed,
        config_hash=cell.config_hash,
    )
    try:
        with span(
            "sweep_cell",
            **{
                "lab.run_id": cell.run_id,
                "lab.experiment_slug": cell.experiment_slug,
                "lab.model": cell.model_litellm_id,
                "lab.task": cell.task_slug,
                "lab.seed": cell.seed,
                "lab.config_hash": cell.config_hash,
                "lab.path": _path_label(
                    is_judge_panel=is_judge_panel,
                    is_composition=is_composition,
                    is_bfcl=is_bfcl,
                    is_agent=is_agent,
                ),
            },
        ):
            log.info(
                "sweep_cell_started",
                path=_path_label(
                    is_judge_panel=is_judge_panel,
                    is_composition=is_composition,
                    is_bfcl=is_bfcl,
                    is_agent=is_agent,
                ),
            )
            with span("manifest_capture"):
                manifest = _capture_manifest(
                    extra={
                        "kind": "sweep_run",
                        "experiment_slug": cell.experiment_slug,
                        "model": cell.model_litellm_id,
                        "task_slug": cell.task_slug,
                        "config_hash": cell.config_hash,
                        "seed": cell.seed,
                        "run_id": cell.run_id,
                    }
                )

            if is_judge_panel:
                result = _execute_judge_panel_cell_fn(
                    cell=cell,
                    litellm_key=litellm_key,
                    timeout=timeout,
                    manifest_sha=manifest.sha,
                    model_default_extra=model_default_extra,
                    skip_cell_lease=skip_cell_lease,
                )
            elif is_composition:
                result = _execute_composition_cell_fn(
                    cell=cell,
                    litellm_key=litellm_key,
                    timeout=timeout,
                    manifest_sha=manifest.sha,
                    model_default_extra=model_default_extra,
                    skip_cell_lease=skip_cell_lease,
                )
            elif is_bfcl:
                result = _execute_bfcl_cell_fn(
                    cell=cell,
                    litellm_key=litellm_key,
                    timeout=timeout,
                    manifest_sha=manifest.sha,
                    model_default_extra=model_default_extra,
                    skip_cell_lease=skip_cell_lease,
                )
            elif is_agent:
                result = _execute_agent_cell(
                    cell=cell,
                    manifest_sha=manifest.sha,
                    timeout=timeout,
                    model_default_extra=model_default_extra,
                    skip_cell_lease=skip_cell_lease,
                )
            else:
                result = _execute_single_turn(
                    cell=cell,
                    litellm_key=litellm_key,
                    timeout=timeout,
                    manifest_sha=manifest.sha,
                    model_default_system=model_default_system,
                    model_default_extra=model_default_extra,
                    skip_cell_lease=skip_cell_lease,
                )

            current_span_attrs(
                **{
                    "lab.status": result.status,
                    "lab.latency_ms": result.latency_ms,
                    "lab.tokens_in": result.tokens_in,
                    "lab.tokens_out": result.tokens_out,
                }
            )
            log.info(
                "sweep_cell_finished",
                status=result.status,
                latency_ms=result.latency_ms,
                tokens_in=result.tokens_in,
                tokens_out=result.tokens_out,
                error=result.error,
            )
            return cast(CellResult, result)
    finally:
        clear_run_context()
        # Phase 19c — explicit eviction of the cell's model_pool plan.
        # Failures are swallowed inside teardown(); we wrap defensively
        # in case the pool object itself is mid-failure state.
        if model_pool is not None:
            try:
                model_pool.step_complete("cell")
                model_pool.teardown()
            except Exception as exc:
                log.warning(
                    "sweep_model_pool_teardown_failed",
                    run_id=cell.run_id,
                    error=str(exc),
                )


def _execute_single_turn(
    *,
    cell: Cell,
    litellm_key: str,
    timeout: int,
    manifest_sha: str,
    model_default_system: str | None,
    model_default_extra: dict[str, Any] | None = None,
    skip_cell_lease: bool = False,
) -> CellResult:
    """Phase 1-5 fast path: one LiteLLM call, one trace row, no Inspect."""
    from lab.core.gpu_lease import gpu_lease
    from lab.core.settings import get_settings
    from lab.sweep.runner.persistence import (
        _advance_single_turn_validity,
        _insert_run,
        _persist_trace,
    )
    from lab.sweep.runner.transport import (
        _build_messages,
        _call_litellm,
        _is_local_backend,
        _request_record,
    )

    settings = get_settings()
    config_system = cell.config.extra.get("system_prompt") if cell.config.extra else None
    if config_system is None:
        config_system = getattr(cell.config, "system_prompt", None)
    messages = _build_messages(
        cell.task_payload,
        config_system=config_system,
        model_default_system=model_default_system,
    )
    # Merge per-model extra over config.extra. Per-model wins on key clash;
    # system_prompt is consumed locally and not forwarded.
    merged_extra: dict[str, Any] = {}
    if cell.config.extra:
        merged_extra.update(cell.config.extra)
    if model_default_extra:
        merged_extra.update(model_default_extra)
    # Materialise a config copy with merged extra so _call_litellm forwards it.
    cell_config_for_call = cell.config.model_copy(update={"extra": merged_extra})
    result: CellResult

    try:
        if _is_local_backend(cell.model_backend) and not skip_cell_lease:
            with (
                span("gpu_lease_acquire", **{"lab.model": cell.model_litellm_id}),
                gpu_lease(
                    f"sweep:{cell.experiment_slug}:{cell.model_litellm_id}",
                    ttl_sec=timeout + 60,
                ),
                span("litellm_call", **{"lab.model": cell.model_litellm_id}),
            ):
                resp_json, latency_ms = _call_litellm(
                    settings=settings,
                    litellm_key=litellm_key,
                    model=cell.model_litellm_id,
                    messages=messages,
                    config=cell_config_for_call,
                    timeout=timeout,
                )
                current_span_attrs(**{"lab.latency_ms": latency_ms})
        else:
            with span("litellm_call", **{"lab.model": cell.model_litellm_id}):
                resp_json, latency_ms = _call_litellm(
                    settings=settings,
                    litellm_key=litellm_key,
                    model=cell.model_litellm_id,
                    messages=messages,
                    config=cell.config,
                    timeout=timeout,
                )
                current_span_attrs(**{"lab.latency_ms": latency_ms})

        usage = resp_json.get("usage") or {}
        message = ((resp_json.get("choices") or [{}])[0]).get("message") or {}
        text = message.get("content") or ""

        result = CellResult(
            run_id=cell.run_id,
            status="done",
            tokens_in=usage.get("prompt_tokens"),
            tokens_out=usage.get("completion_tokens"),
            latency_ms=latency_ms,
            cost_usd=None,  # filled in Phase 4 from LiteLLM spend ledger
            error=None,
            response_text=text,
            raw_response=resp_json,
        )
    except Exception as exc:  # any failure → record error, don't crash sweep
        log.error(
            "single_turn_cell_error",
            error=f"{type(exc).__name__}: {exc}",
        )
        result = CellResult(
            run_id=cell.run_id,
            status="error",
            tokens_in=None,
            tokens_out=None,
            latency_ms=0,
            cost_usd=None,
            error=f"{type(exc).__name__}: {exc}",
            response_text=None,
            raw_response=None,
        )

    trace_path: str | None = None
    if result.raw_response is not None:
        with span("persist"):
            try:
                trace_path = _persist_trace(
                    run_id_=cell.run_id,
                    payload={
                        "run_id": cell.run_id,
                        "experiment_slug": cell.experiment_slug,
                        "manifest_sha": manifest_sha,
                        "model": cell.model_litellm_id,
                        "task_slug": cell.task_slug,
                        "config": cell.config.model_dump(),
                        "seed": cell.seed,
                        "input_messages": messages,
                        **_request_record(cell_config_for_call, tools=None, tool_choice=None),
                        "response_text": result.response_text,
                        "raw_response": result.raw_response,
                        "latency_ms": result.latency_ms,
                    },
                )
            except Exception as exc:
                log.warning(
                    "trace_upload_failed",
                    run_id=cell.run_id,
                    error=str(exc),
                )

    _insert_run(cell=cell, result=result, manifest_sha=manifest_sha, trace_path=trace_path)
    if result.status == "done":
        _advance_single_turn_validity(cell=cell, config=cell_config_for_call, result=result)
    return result


__all__ = [
    "_execute_bfcl_cell",
    "_execute_single_turn",
    "_is_agent_cell",
    "_is_bfcl_cell",
    "_is_judge_panel_cell",
    "execute_cell",
]
