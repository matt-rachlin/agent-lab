"""Multi-turn agent cell execution (Phase 6+ path via Inspect).

Design note: ``_insert_run`` is looked up through ``sys.modules["lab.sweep.runner"]``
so ``monkeypatch.setattr(runner_mod, "_insert_run", ...)`` in tests is respected.
"""

from __future__ import annotations

import os as _os
import sys
from pathlib import Path
from typing import Any

from lab.core.gpu_lease import gpu_lease
from lab.core.settings import get_settings
from lab.observability.log import get_logger
from lab.observability.tracing import span
from lab.sweep.runner.schedule import Cell, CellResult
from lab.sweep.runner.transport import _is_local_backend

log = get_logger(__name__)


def _r() -> Any:
    """Return the lab.sweep.runner package module (for late-bound lookups)."""
    return sys.modules["lab.sweep.runner"]


def _execute_agent_cell(
    *,
    cell: Cell,
    manifest_sha: str,
    timeout: int,
    model_default_extra: dict[str, Any] | None = None,
    skip_cell_lease: bool = False,
) -> CellResult:
    """Phase 6 path: build an Inspect task, run it, mirror the log into Postgres + MinIO."""

    from lab.agent.sandbox import Sandbox
    from lab.inspect_bridge.adapter import lab_task_to_inspect
    from lab.inspect_bridge.logwriter import SweepContext, write_run_from_inspect_log
    from lab.tasks.registry import Task as LabTask

    payload = cell.task_payload

    # EXP-003b: allow the sweep config to ablate kb_query out of the tools
    # list. The config carries `extra.tool_filter: exclude_kb_query`; we
    # apply it BEFORE LabTask construction so the rest of the harness
    # (kb_mount detection, adapter scorer selection) sees the filtered tools.
    raw_tools = payload.get("tools")
    cfg_extra = cell.config.extra or {}
    tool_filter = cfg_extra.get("tool_filter")
    if tool_filter == "exclude_kb_query" and raw_tools:
        raw_tools = [
            t for t in raw_tools if not (isinstance(t, dict) and t.get("name") == "kb_query")
        ]

    # EXP-029c cap-scan support: sweep config can override the task's
    # max_turns / tool_budget per config row. config_hash distinguishes
    # the override cells from the baseline within the same experiment
    # slug. Values come from `cfg_extra.task_max_turns_override` and
    # `cfg_extra.task_tool_budget_override`. Use payload defaults if
    # not set; require positive ints when set.
    base_max_turns = int(payload.get("max_turns") or 1)
    base_tool_budget = int(payload.get("tool_budget") or 0)
    mt_override = cfg_extra.get("task_max_turns_override")
    tb_override = cfg_extra.get("task_tool_budget_override")
    effective_max_turns = (
        int(mt_override) if isinstance(mt_override, int) and mt_override > 0 else base_max_turns
    )
    effective_tool_budget = (
        int(tb_override) if isinstance(tb_override, int) and tb_override > 0 else base_tool_budget
    )

    lab_task = LabTask.model_validate(
        {
            "suite": payload.get("suite", "agent"),
            "slug": cell.task_slug,
            "category": payload.get("category"),
            "input": payload["input"],
            "system": payload.get("system"),
            # Phase 16.4: tasks can reference a prompt by id; the adapter
            # resolves it via PromptRegistry at build time.
            "system_prompt_id": payload.get("system_prompt_id"),
            "tools": raw_tools,
            "max_turns": effective_max_turns,
            "tool_budget": effective_tool_budget,
            "success_predicate": payload.get("success_predicate"),
            "sandbox": payload.get("sandbox"),
            "gold_answer": payload.get("gold_answer"),
            "rubric": payload.get("rubric"),
            "description": payload.get("description"),
        }
    )

    sandbox_cfg = lab_task.sandbox or {}
    network: str | list[str] = sandbox_cfg.get("network", "none")
    env: dict[str, str] = dict(sandbox_cfg.get("env", {}))
    workspace_files_raw: dict[str, str] | None = sandbox_cfg.get("workspace_files")
    workspace_files: dict[str, bytes] = {
        k: v.encode("utf-8") if isinstance(v, str) else v
        for k, v in (workspace_files_raw or {}).items()
    }

    from lab.agent.tools import (
        task_needs_hf_cache_mount as _task_needs_hf_cache_mount,
    )
    from lab.agent.tools import task_needs_kb_mount as _task_needs_kb_mount

    kb_root_mount: Path | None = None
    if _task_needs_kb_mount(lab_task.tools):
        from lab.core.settings import get_settings as _get_settings_kb

        kb_root_mount = _get_settings_kb().kb_root
        env.setdefault("LAB_KB_ROOT", "/kb")
        # See cli.py twin: the kb_query tool embeds queries via Ollama;
        # `localhost` inside the sandbox is the container, not the host,
        # so route through podman's host-internal alias.
        env.setdefault("OLLAMA_HOST", "http://host.containers.internal:11434")
        # Force bridge networking with host.containers.internal allowed so
        # the sandbox can actually reach Ollama. sandbox.py has a magic-name
        # carve-out so this doesn't try a host-side `getaddrinfo` lookup.
        if network == "none":
            network = ["host.containers.internal"]
        elif isinstance(network, list) and "host.containers.internal" not in network:
            network = [*network, "host.containers.internal"]

    # Phase 7 reranker: persistent HF cache across cells. Parallels the
    # cli.py twin — mount the host hf_cache_root rw at /hf-cache and point
    # HF_HOME / TRANSFORMERS_CACHE at it. Force offline mode because the
    # sandbox network only allows ``host.containers.internal``: a cache
    # miss would silently fall through to stage-1, hiding misconfigs.
    # Skipped when the task can't trigger the reranker (no kb_query) or
    # LAB_RAG_RERANKER=none in the sweep env.
    # Propagate the host's LAB_RAG_RERANKER (if any) so the sandbox tool
    # surface honours the same disable/select as the host. Done BEFORE the
    # mount-needs check so the heuristic sees the propagated value.
    _host_reranker = _os.environ.get("LAB_RAG_RERANKER")
    if _host_reranker is not None:
        env.setdefault("LAB_RAG_RERANKER", _host_reranker)

    hf_cache_mount: Path | None = None
    if _task_needs_hf_cache_mount(lab_task.tools, reranker_env=env.get("LAB_RAG_RERANKER")):
        from lab.core.settings import get_settings as _get_settings_hf

        hf_cache_root = _get_settings_hf().hf_cache_root
        hf_cache_root.mkdir(parents=True, exist_ok=True)
        hf_cache_mount = hf_cache_root
        env.setdefault("HF_HOME", "/hf-cache")
        env.setdefault("TRANSFORMERS_CACHE", "/hf-cache/transformers")
        env.setdefault("HF_HUB_OFFLINE", "1")
        env.setdefault("TRANSFORMERS_OFFLINE", "1")
        # Phase 7.1: route in-sandbox reranks to the host-side service.
        # Without LAB_RAG_RERANKER_URL the slim sandbox image (no
        # sentence-transformers/torch) would fail back to pass-through.
        _rerank_port = _os.environ.get("LAB_RAG_RERANKER_PORT", "8401")
        env.setdefault(
            "LAB_RAG_RERANKER_URL",
            f"http://host.containers.internal:{_rerank_port}",
        )

    result: CellResult
    sweep_ctx = SweepContext(
        run_id=cell.run_id,
        experiment_id=cell.experiment_id,
        experiment_slug=cell.experiment_slug,
        model_id=cell.model_id,
        model_litellm_id=cell.model_litellm_id,
        task_id=cell.task_id,
        task_slug=cell.task_slug,
        config_hash=cell.config_hash,
        config=cell.config.model_dump(),
        seed=cell.seed,
        manifest_sha=manifest_sha,
    )

    try:
        from inspect_ai import eval as inspect_eval

        with Sandbox(
            network=network,
            env=env,
            workspace_files=workspace_files,
            time_limit_sec=timeout,
            kb_root_mount=kb_root_mount,
            hf_cache_mount=hf_cache_mount,
            hf_cache_target="/hf-cache",
        ) as sandbox:
            # Merge per-model `extra` over config.extra (per-model wins).
            merged_extra: dict[str, Any] = {}
            if cell.config.extra:
                merged_extra.update(cell.config.extra)
            if model_default_extra:
                merged_extra.update(model_default_extra)
            # system_prompt is consumed locally and not forwarded as a
            # backend knob; drop it before plumbing to the solver.
            merged_extra.pop("system_prompt", None)
            # tool_filter is a sweep-level ablation knob (EXP-003b), already
            # applied above to lab_task.tools; not a backend knob.
            merged_extra.pop("tool_filter", None)

            inspect_task = lab_task_to_inspect(
                lab_task,
                model=cell.model_litellm_id,
                model_backend=cell.model_backend,
                sandbox=sandbox,
                temperature=cell.config.temperature,
                max_tokens=cell.config.max_tokens,
                extra=merged_extra or None,
                # Scaffold dispatch: "plan_execute" prepends a tool-less
                # planner call (see solver.py's EQUAL-BUDGET GUARANTEE);
                # "react" and the legacy "single_turn" value both run the
                # plain react loop unchanged.
                scaffold=cell.config.scaffold,
            )
            import tempfile

            # The Inspect EvalLog is lazy-loaded from the .eval file on disk;
            # we must keep the log_dir alive until we have finished reading
            # samples / metadata out of it. Persistence and metric-extraction
            # therefore happen INSIDE the TemporaryDirectory `with` block.
            with tempfile.TemporaryDirectory(prefix="lab-inspect-") as log_dir:
                if _is_local_backend(cell.model_backend) and not skip_cell_lease:
                    with (
                        span(
                            "gpu_lease_acquire",
                            **{"lab.model": cell.model_litellm_id},
                        ),
                        gpu_lease(
                            f"sweep:{cell.experiment_slug}:{cell.model_litellm_id}",
                            ttl_sec=timeout + 60,
                        ),
                        span("inspect_eval", **{"lab.model": cell.model_litellm_id}),
                    ):
                        logs = inspect_eval(
                            inspect_task,
                            display="none",
                            log_samples=True,
                            log_dir=log_dir,
                            log_format="json",
                            log_realtime=False,
                        )
                else:
                    with span("inspect_eval", **{"lab.model": cell.model_litellm_id}):
                        logs = inspect_eval(
                            inspect_task,
                            display="none",
                            log_samples=True,
                            log_dir=log_dir,
                            log_format="json",
                            log_realtime=False,
                        )
                eval_log = logs[0] if logs else None
                if eval_log is None:
                    raise RuntimeError("inspect_ai.eval returned no logs")
                with span("persist"):
                    trace_uri = write_run_from_inspect_log(eval_log, sweep_ctx)
                # Read back the aggregated metrics we just upserted so the
                # in-memory CellResult matches what's in the DB.
                samples = getattr(eval_log, "samples", None) or []
                sample = samples[0] if samples else None
                lab_agent: dict[str, Any] = {}
                if sample is not None:
                    metadata = sample.metadata or {}
                    lab_agent = metadata.get("lab_agent") or {}
                # Extract usage/latency while the .eval file is still on disk.
                # `sample.model_usage` is empty for bypass-solver runs (the
                # lab's custom agent loop calls LiteLLM directly via httpx,
                # not through inspect_ai's Model wrapper). Use the shared
                # `_aggregate_tokens` helper which prefers `lab_agent.turns`
                # and falls back to `model_usage` (issue #70).
                latency_ms = int(lab_agent.get("total_latency_ms") or 0)
                usage = getattr(sample, "model_usage", None) if sample is not None else None
                if usage is not None and hasattr(usage, "model_dump"):
                    usage = usage.model_dump()
                from lab.inspect_bridge.logwriter import _aggregate_tokens

                tokens_in, tokens_out = _aggregate_tokens(
                    lab_agent=lab_agent,
                    model_usage=usage,
                )
        result = CellResult(
            run_id=cell.run_id,
            status="error" if lab_agent.get("error") else "done",
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=latency_ms,
            cost_usd=None,
            error=lab_agent.get("error"),
            response_text=None,
            raw_response={"trajectory_key": trace_uri, "lab_agent": lab_agent},
        )
    except Exception as exc:
        log.error(
            "agent_cell_error",
            run_id=cell.run_id,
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
        # Still record the error row in experiment_runs so the sweep
        # bookkeeping survives.
        _r()._insert_run(cell=cell, result=result, manifest_sha=manifest_sha, trace_path=None)
    return result


__all__ = ["_execute_agent_cell"]
_ = get_settings  # keep import live for type resolution
