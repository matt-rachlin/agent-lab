"""LiteLLM transport helpers: message building, backend detection, request records."""

from __future__ import annotations

from typing import Any

from lab.observability.log import get_logger
from lab.sweep.config import RunConfig
from lab.sweep.runner.schedule import Cell

log = get_logger(__name__)


def _build_messages(
    task_payload: dict[str, Any],
    config_system: str | None = None,
    model_default_system: str | None = None,
) -> list[dict[str, str]]:
    """Build the chat-completion message list.

    Precedence for the system message (highest → lowest):
        1. task-level `system` field (from the Task schema)
        2. task-level `system_prompt_id` resolved via :class:`PromptRegistry`
           (Phase 16.4 — only one of {system, system_prompt_id} is allowed)
        3. sweep `model_defaults[<litellm_id>].system_prompt`
        4. RunConfig.extra `system_prompt`
    """
    messages: list[dict[str, str]] = []
    system: str | None = task_payload.get("system")
    if system is None:
        prompt_id = task_payload.get("system_prompt_id")
        if prompt_id:
            # Local import: keep sweep package light when system_prompt_id
            # is unused. Failures here are loud (PromptNotFoundError) on
            # purpose — a typo'd id should not silently fall through.
            from lab.eval.prompts import PromptRegistry

            system = PromptRegistry().get(str(prompt_id))
    if system is None:
        system = model_default_system or config_system
    if system:
        messages.append({"role": "system", "content": str(system)})
    messages.append({"role": "user", "content": str(task_payload["input"])})
    return messages


# Local backends that are GPU-resident on this host and therefore must
# acquire the global gpu_lease for VRAM mutual exclusion. ollama-local is
# Ollama on :11434; sglang-local is the SGLang container routed via
# llama-swap on :8080 (Phase 1). Both contend for the single GPU, so both
# take the lease. Cloud backends never acquire it.
_LOCAL_BACKENDS = frozenset({"ollama-local", "sglang-local"})


def _is_local_backend(backend: str) -> bool:
    return backend in _LOCAL_BACKENDS


# Backends that keep the model RESIDENT in VRAM across the whole sweep and
# exploit continuous batching (SGLang). For these the runner switches to the
# throughput path: dispatch cells concurrently (G1), hold ONE gpu_lease for the
# whole resident batch instead of per-cell (M1), and hoist model lifecycle to
# the sweep — declare once / teardown once — instead of per-cell (M2).
#
# 2026-06-15: ollama-local added. Ollama's OLLAMA_NUM_PARALLEL=N spawns N worker
# contexts in one process; concurrent dispatch from the sweep runner DOES
# parallelize as long as KV-cache fits (qwen3:4b at ctx=4096 x N=4 ~ 7 GB,
# under the 12 GB ceiling). The eligibility check at L86 still requires a
# single-model matrix per resident batch — Ollama can hold multiple models
# resident but multi-model in ONE batch would alternate-swap on every call.
# For multi-model matrices on ollama, split the sweep YAML one-model-per-file
# and they coalesce into the same experiment slug via --resume.
_RESIDENT_BATCH_BACKENDS = frozenset({"sglang-local", "ollama-local"})

# 2026-06-17: ollama-cloud added as a *separate* concurrent path. Unlike
# resident-batch (which needs a single-model matrix because SGLang holds one
# model in VRAM at a time), Ollama Cloud Pro tier allows up to 3 concurrent
# models loaded simultaneously, with up to 4 parallel REQUESTS per loaded
# model. The cloud concurrent path also skips gpu_lease + model_pool
# lifecycle (cloud has no local GPU and no resident slot to evict).
_CLOUD_CONCURRENT_BACKENDS = frozenset({"ollama-cloud"})
# Per-loaded-model parallel request ceiling on Ollama Cloud Pro tier
# (operator-observed 2026-06-17; field is undocumented in Ollama's published
# Pro-tier docs but holds in practice). A sweep that hits N distinct models
# can therefore do up to N * this limit in parallel, capped by the
# concurrent-models ceiling (3 on Pro).
_OLLAMA_CLOUD_PRO_PARALLEL_PER_MODEL = 4
_OLLAMA_CLOUD_PRO_MODELS_CEILING = 3


def _cloud_concurrent_workers(cells: list[Cell], max_concurrency: int) -> int:
    """Return the worker count for the cloud-concurrent path, or 0 to fall back
    to serial.

    Eligible iff ``max_concurrency > 1`` AND every todo cell is on a backend
    in :data:`_CLOUD_CONCURRENT_BACKENDS` AND **no cell is agent-path**.

    Agent-path cells go through ``inspect_ai.eval``, which uses a single
    process-global event loop; calling it from N threads collides with
    "Multiple concurrent calls to eval_async are not allowed". The
    concurrent path is therefore restricted to **single-turn / BFCL**
    matrices (which call LiteLLM directly with no asyncio). Mixed
    cloud + local matrices also fall back — the cloud path skips
    gpu_lease, which would be wrong for a local-backed cell.

    Empirically discovered 2026-06-17 when re-dispatching EXP-029c
    cloud bake-off (all agent-path) under the new concurrent wire-up
    surfaced this collision on every cell.

    Clamps the returned worker count at
    ``min(distinct_models * 4, 12)`` per the Ollama Cloud Pro tier:
    4 parallel requests per loaded model x up to 3 distinct models
    loaded simultaneously. Operators on Max tier should raise both
    constants; documenting them keeps the choice auditable.
    """

    if max_concurrency <= 1 or not cells:
        return 0
    backends = {c.model_backend for c in cells}
    if not backends.issubset(_CLOUD_CONCURRENT_BACKENDS):
        return 0
    # Late-import to avoid circular: cells -> transport -> cells.
    from lab.sweep.runner.cells import _is_agent_cell

    if any(_is_agent_cell(c.task_payload) for c in cells):
        # Agent-path cells go through inspect_ai.eval which collides on threads;
        # they take the process-pool path instead, NOT the thread path here.
        return 0
    workers = int(max_concurrency)
    ceiling = _cloud_concurrent_ceiling(cells)
    if workers > ceiling:
        log.warning(
            "sweep_cloud_concurrency_clamped",
            requested=workers,
            clamped_to=ceiling,
            reason=(
                "ollama-cloud-pro: 4 parallel requests per loaded model x "
                "<=3 distinct models loaded simultaneously"
            ),
        )
        workers = ceiling
    return workers


def _cloud_concurrent_ceiling(cells: list[Cell]) -> int:
    """Compute the effective per-batch parallel ceiling for ollama-cloud
    cells: ``min(distinct_models, _OLLAMA_CLOUD_PRO_MODELS_CEILING) *
    _OLLAMA_CLOUD_PRO_PARALLEL_PER_MODEL``.

    Single-model matrices land at 4; multi-model matrices land at
    8 (2 models) or 12 (3+ models).
    """
    n_models = len({c.model_litellm_id for c in cells})
    return min(n_models, _OLLAMA_CLOUD_PRO_MODELS_CEILING) * _OLLAMA_CLOUD_PRO_PARALLEL_PER_MODEL


def _cloud_concurrent_process_workers(cells: list[Cell], max_concurrency: int) -> int:
    """Return the worker count for the cloud-concurrent **process-pool** path,
    or 0 to fall back to serial.

    Mirrors :func:`_cloud_concurrent_workers` but for agent-path cells:
    each subprocess gets its own asyncio event loop so concurrent
    ``inspect_ai.eval`` calls don't collide. Subprocess startup cost is
    the trade-off (≈3-5 s on first call per worker for the lazy
    inspect_ai import), amortized across the batch.

    Eligible iff ``max_concurrency > 1`` AND every cell is on a backend
    in :data:`_CLOUD_CONCURRENT_BACKENDS` AND **at least one cell is
    agent-path** (else the thread path is cheaper). Clamped to the same
    Pro-tier ceiling as the thread path
    (``min(distinct_models, 3) * 4``).
    """

    if max_concurrency <= 1 or not cells:
        return 0
    backends = {c.model_backend for c in cells}
    if not backends.issubset(_CLOUD_CONCURRENT_BACKENDS):
        return 0
    from lab.sweep.runner.cells import _is_agent_cell

    if not any(_is_agent_cell(c.task_payload) for c in cells):
        return 0  # thread path is cheaper for pure single-turn matrices
    workers = int(max_concurrency)
    ceiling = _cloud_concurrent_ceiling(cells)
    if workers > ceiling:
        log.warning(
            "sweep_cloud_concurrency_clamped",
            requested=workers,
            clamped_to=ceiling,
            reason=(
                "ollama-cloud-pro: 4 parallel requests per loaded model x "
                "<=3 distinct models loaded simultaneously"
            ),
            executor="process",
        )
        workers = ceiling
    return workers


def _resident_batch_model(cells: list[Cell], max_concurrency: int) -> str | None:
    """Return the single litellm_id eligible for resident-batch concurrent
    dispatch, or None to fall back to the unchanged serial per-cell loop.

    Eligible iff ``max_concurrency > 1`` AND every todo cell shares one backend
    in :data:`_RESIDENT_BATCH_BACKENDS` AND one model. The single-model
    requirement is deliberate: SGLang serves exactly one model per container, so
    a multi-model matrix would thrash the resident slot (defeating the point);
    such a matrix falls back to serial. Any other shape — ollama, cloud, mixed
    backends, or ``max_concurrency <= 1`` — also returns None, so the throughput
    path is strictly opt-in via config and never perturbs an existing sweep.
    """

    if max_concurrency <= 1 or not cells:
        return None
    backends = {c.model_backend for c in cells}
    models = {c.model_litellm_id for c in cells}
    if len(backends) == 1 and next(iter(backends)) in _RESIDENT_BATCH_BACKENDS and len(models) == 1:
        return next(iter(models))
    if backends & _RESIDENT_BATCH_BACKENDS:
        # A resident-batch backend is present but the matrix isn't a clean
        # single-backend/single-model shape; serial is the safe choice. Surface
        # it so a misconfigured concurrent sweep isn't silently serialized.
        log.warning(
            "sweep_resident_batch_ineligible",
            backends=sorted(backends),
            models=sorted(models),
            max_concurrency=max_concurrency,
        )
    return None


def _call_litellm(
    *,
    settings: Any,
    litellm_key: str,
    model: str,
    messages: list[dict[str, str]],
    config: RunConfig,
    timeout: int,
) -> tuple[dict[str, Any], int]:
    """Hit the LiteLLM proxy; returns (response_json, latency_ms).

    Single-turn fast path. Thin wrapper around `lab.llm.call_litellm_chat`
    so the multi-turn agent solver and this path share the same request
    shape.
    """
    from lab.core.llm import call_litellm_chat

    return call_litellm_chat(
        settings=settings,
        litellm_key=litellm_key,
        model=model,
        messages=messages,
        temperature=config.temperature,
        top_p=config.top_p,
        max_tokens=config.max_tokens,
        extra=config.extra or None,
        timeout=timeout,
    )


def _call_litellm_with_tools(
    *,
    settings: Any,
    litellm_key: str,
    model: str,
    messages: list[dict[str, Any]],
    config: RunConfig,
    tools: list[dict[str, Any]],
    timeout: int,
) -> tuple[dict[str, Any], int]:
    """Single-turn LiteLLM call that forwards a ``tools`` list."""

    from lab.core.llm import call_litellm_chat

    extra = dict(config.extra or {})
    tool_choice = extra.pop("tool_choice", "auto")
    return call_litellm_chat(
        settings=settings,
        litellm_key=litellm_key,
        model=model,
        messages=messages,
        temperature=config.temperature,
        top_p=config.top_p,
        max_tokens=config.max_tokens,
        tools=tools or None,
        tool_choice=tool_choice,
        extra=extra or None,
        timeout=timeout,
    )


def _request_record(
    config: RunConfig,
    *,
    tools: list[dict[str, Any]] | None,
    tool_choice: Any,
) -> dict[str, Any]:
    """The request actually sent to the model, persisted in the trace for
    auditability. You cannot diagnose an eval (cf. F-017) without the request:
    the tool schemas, tool_choice, and effective sampling/extra. Stage 0a /
    research-agent-stage0 D1 (request fidelity)."""
    return {
        "request_tools": tools,
        "tool_choice": tool_choice,
        "request_sampling": {
            "temperature": config.temperature,
            "top_p": config.top_p,
            "max_tokens": config.max_tokens,
        },
        "request_extra": dict(config.extra or {}),
    }


# Suppress unused import — Cell and CellResult are imported for type
# annotations in _resident_batch_model's signature (list[Cell]) which
# mypy needs even though they appear only in annotations.
__all__ = [
    "_LOCAL_BACKENDS",
    "_RESIDENT_BATCH_BACKENDS",
    "_build_messages",
    "_call_litellm",
    "_call_litellm_with_tools",
    "_is_local_backend",
    "_request_record",
    "_resident_batch_model",
]
