"""BFCL (function-calling benchmark) cell execution — Phase 17.5 path."""

from __future__ import annotations

import sys
from typing import Any

from lab.observability.log import get_logger
from lab.observability.tracing import current_span_attrs, span
from lab.sweep.runner.schedule import Cell, CellResult

log = get_logger(__name__)


def _r() -> Any:
    """Return the lab.sweep.runner package module (for late-bound lookups)."""
    return sys.modules["lab.sweep.runner"]


def _execute_bfcl_cell(
    *,
    cell: Cell,
    litellm_key: str,
    timeout: int,
    manifest_sha: str,
    model_default_extra: dict[str, Any] | None = None,
    skip_cell_lease: bool = False,
) -> CellResult:
    """Phase 17.5 path: one tool-calling LiteLLM request, vendored AST grader.

    BFCL examples carry their own tool schema (in ``task.tools``); the
    model is asked to emit a function call matching the published
    ground truth. We grade inline so the score lands in ``eval_results``
    immediately (no second pass needed). The AST grade is also stashed
    in the trace JSON for post-hoc debugging.
    """
    from lab.core.gpu_lease import gpu_lease
    from lab.core.settings import get_settings
    from lab.eval.external.bfcl import grade_bfcl_response
    from lab.sweep.runner.persistence import (
        _advance_bfcl_validity,
        _persist_bfcl_eval_result,
        _persist_trace,
    )
    from lab.sweep.runner.transport import (
        _build_messages,
        _call_litellm_with_tools,
        _is_local_backend,
        _request_record,
    )

    settings = get_settings()
    payload = cell.task_payload
    rubric = payload.get("rubric") or {}

    config_system = cell.config.extra.get("system_prompt") if cell.config.extra else None
    if config_system is None:
        config_system = getattr(cell.config, "system_prompt", None)
    messages = _build_messages(
        payload,
        config_system=config_system,
        model_default_system=None,
    )

    merged_extra: dict[str, Any] = {}
    if cell.config.extra:
        merged_extra.update(cell.config.extra)
    if model_default_extra:
        merged_extra.update(model_default_extra)
    # BFCL is a function-calling benchmark: every task is *defined* as emitting
    # the tool call, so "required" is the semantically correct tool_choice. We
    # only fall back to "auto" on backends that reject "required" (Ollama).
    # Under "auto", reasoning models tend to answer in prose and get scored 0
    # for a decode/format artefact rather than a capability gap; "required"
    # removes that confound on backends that support it (llama.cpp, cloud).
    #
    # SGLang (sglang-local) INTENTIONALLY gets "required" here: SGLang serves
    # OpenAI tool_choice="required" when launched with a tool-call parser
    # (--tool-call-parser qwen), so it falls into the non-ollama branch by
    # design (F-017-correct). "ollama" not in "sglang-local", so no special
    # case is needed. VERIFIED-PENDING: confirm SGLang honors "required" with
    # the qwen parser on the c1 BFCL reference before trusting -awq scores; if
    # it does not, route sglang-local to "auto" (spec B1 / G4).
    backend_l = (cell.model_backend or "").lower()
    default_tool_choice = "auto" if "ollama" in backend_l else "required"
    merged_extra.setdefault("tool_choice", default_tool_choice)
    tool_choice_used = merged_extra.get("tool_choice", default_tool_choice)
    tools = payload.get("tools") or []

    cell_config_for_call = cell.config.model_copy(update={"extra": merged_extra})

    result: CellResult
    bfcl_grade: dict[str, Any] | None = None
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
                resp_json, latency_ms = _call_litellm_with_tools(
                    settings=settings,
                    litellm_key=litellm_key,
                    model=cell.model_litellm_id,
                    messages=messages,
                    config=cell_config_for_call,
                    tools=tools,
                    timeout=timeout,
                )
                current_span_attrs(**{"lab.latency_ms": latency_ms})
        else:
            with span("litellm_call", **{"lab.model": cell.model_litellm_id}):
                resp_json, latency_ms = _call_litellm_with_tools(
                    settings=settings,
                    litellm_key=litellm_key,
                    model=cell.model_litellm_id,
                    messages=messages,
                    config=cell_config_for_call,
                    tools=tools,
                    timeout=timeout,
                )
                current_span_attrs(**{"lab.latency_ms": latency_ms})

        usage = resp_json.get("usage") or {}
        message = ((resp_json.get("choices") or [{}])[0]).get("message") or {}
        text = message.get("content") or ""
        tool_calls = message.get("tool_calls") or []

        # Inline AST grading.
        raw_functions = rubric.get("raw_functions") or []
        ground_truth = rubric.get("ground_truth") or []
        category = rubric.get("bfcl_category") or "simple"
        bfcl_grade = grade_bfcl_response(
            raw_functions=raw_functions,
            ground_truth=ground_truth,
            tool_calls=tool_calls,
            category=str(category),
        )

        result = CellResult(
            run_id=cell.run_id,
            status="done",
            tokens_in=usage.get("prompt_tokens"),
            tokens_out=usage.get("completion_tokens"),
            latency_ms=latency_ms,
            cost_usd=None,
            error=None,
            response_text=text,
            raw_response=resp_json,
        )
    except Exception as exc:
        log.error("bfcl_cell_error", error=f"{type(exc).__name__}: {exc}")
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
                        **_request_record(
                            cell_config_for_call, tools=tools, tool_choice=tool_choice_used
                        ),
                        "response_text": result.response_text,
                        "raw_response": result.raw_response,
                        "latency_ms": result.latency_ms,
                        "bfcl_grade": bfcl_grade,
                    },
                )
            except Exception as exc:
                log.warning("trace_upload_failed", run_id=cell.run_id, error=str(exc))

    _r()._insert_run(cell=cell, result=result, manifest_sha=manifest_sha, trace_path=trace_path)
    # Write the AST score directly into eval_results (deterministic, ground-
    # truth-bearing — there is no point in re-grading via `lab eval apply`).
    if bfcl_grade is not None and result.status == "done":
        _persist_bfcl_eval_result(run_id=cell.run_id, grade=bfcl_grade)
        _advance_bfcl_validity(
            cell=cell, tools=tools, tool_choice=tool_choice_used, bfcl_grade=bfcl_grade
        )
    return result
