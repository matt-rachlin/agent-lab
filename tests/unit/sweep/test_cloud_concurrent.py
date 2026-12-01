"""Unit tests for the ollama-cloud concurrent dispatch path (2026-06-17).

Covers `_cloud_concurrent_workers` eligibility + worker-count clamping plus
the `_resident_batch_model` interaction (cloud cells must NOT take the
resident-batch path)."""

from __future__ import annotations

from dataclasses import replace

from lab.sweep.config import RunConfig
from lab.sweep.runner.schedule import Cell
from lab.sweep.runner.transport import (
    _OLLAMA_CLOUD_PRO_MODELS_CEILING,
    _OLLAMA_CLOUD_PRO_PARALLEL_PER_MODEL,
    _cloud_concurrent_process_workers,
    _cloud_concurrent_workers,
    _resident_batch_model,
)


def _cell(
    *,
    backend: str,
    model: str = "glm-5.1-cloud",
    task_payload: dict | None = None,
) -> Cell:
    return Cell(
        run_id=f"r-{backend}-{model}",
        experiment_id=1,
        experiment_slug="TEST",
        model_id=1,
        model_litellm_id=model,
        model_backend=backend,
        task_id=1,
        task_slug="t",
        task_payload=task_payload or {},
        config=RunConfig(name="c"),
        config_hash="h",
        seed=1,
    )


def test_cloud_concurrent_eligible_single_model() -> None:
    cells = [
        replace(_cell(backend="ollama-cloud"), run_id="r1", seed=1),
        replace(_cell(backend="ollama-cloud"), run_id="r2", seed=2),
    ]
    assert _cloud_concurrent_workers(cells, max_concurrency=2) == 2


def test_cloud_concurrent_eligible_multi_model() -> None:
    """The Pro tier allows 3 concurrent MODELS, so multi-model is eligible."""
    cells = [
        replace(_cell(backend="ollama-cloud", model="glm-5.1-cloud"), run_id="r1"),
        replace(_cell(backend="ollama-cloud", model="kimi-k2.6-cloud"), run_id="r2"),
        replace(_cell(backend="ollama-cloud", model="qwen-3-coder-cloud"), run_id="r3"),
    ]
    assert _cloud_concurrent_workers(cells, max_concurrency=3) == 3


def test_cloud_concurrent_clamps_single_model_at_per_model_ceiling() -> None:
    """A single-model matrix is bounded by 4 parallel-per-model."""
    cells = [replace(_cell(backend="ollama-cloud"), run_id=f"r{i}") for i in range(10)]
    workers = _cloud_concurrent_workers(cells, max_concurrency=12)
    assert workers == _OLLAMA_CLOUD_PRO_PARALLEL_PER_MODEL
    assert workers == 4


def test_cloud_concurrent_clamps_multi_model_at_models_ceiling_times_per_model() -> None:
    """3 distinct models → 3 * 4 = 12 ceiling. With more requested workers,
    the clamp lands at 12. With ≤12 the request passes through."""
    cells = [
        replace(_cell(backend="ollama-cloud", model="glm-5.1-cloud"), run_id="r1"),
        replace(_cell(backend="ollama-cloud", model="kimi-k2.6-cloud"), run_id="r2"),
        replace(_cell(backend="ollama-cloud", model="qwen-3-coder-cloud"), run_id="r3"),
    ]
    assert _cloud_concurrent_workers(cells, max_concurrency=20) == (
        _OLLAMA_CLOUD_PRO_MODELS_CEILING * _OLLAMA_CLOUD_PRO_PARALLEL_PER_MODEL
    )
    # Asking for less than the ceiling: pass through.
    assert _cloud_concurrent_workers(cells, max_concurrency=6) == 6


def test_cloud_concurrent_serial_when_max_concurrency_one() -> None:
    cells = [_cell(backend="ollama-cloud")]
    assert _cloud_concurrent_workers(cells, max_concurrency=1) == 0


def test_cloud_concurrent_serial_on_mixed_matrix() -> None:
    """Cloud + local mix MUST fall back to serial — the cloud path skips
    gpu_lease which is wrong for local cells."""
    cells = [
        _cell(backend="ollama-cloud"),
        _cell(backend="ollama-local", model="qwen3:4b"),
    ]
    assert _cloud_concurrent_workers(cells, max_concurrency=4) == 0


def test_cloud_concurrent_serial_on_pure_local() -> None:
    cells = [_cell(backend="ollama-local", model="qwen3:4b")]
    assert _cloud_concurrent_workers(cells, max_concurrency=4) == 0


def test_cloud_concurrent_serial_on_agent_path() -> None:
    """Agent-path cells go through inspect_ai.eval (single global event loop),
    which collides under threaded dispatch. The eligibility check rejects
    them so the runner falls back to safe serial."""
    agent_payload = {"max_turns": 8, "tool_budget": 4}
    cells = [
        replace(_cell(backend="ollama-cloud", task_payload=agent_payload), run_id=f"r{i}")
        for i in range(4)
    ]
    assert _cloud_concurrent_workers(cells, max_concurrency=3) == 0


def test_cloud_concurrent_process_eligible_on_agent_path() -> None:
    """Agent-path cloud cells go through the process-pool path because
    inspect_ai.eval can't tolerate threaded concurrency in one process."""
    agent_payload = {"max_turns": 8, "tool_budget": 4}
    cells = [
        replace(_cell(backend="ollama-cloud", task_payload=agent_payload), run_id=f"r{i}")
        for i in range(4)
    ]
    assert _cloud_concurrent_process_workers(cells, max_concurrency=3) == 3


def test_cloud_concurrent_process_skips_pure_single_turn() -> None:
    """Pure single-turn cloud should NOT take the process path — thread is
    cheaper. The thread eligibility predicate covers that case."""
    cells = [replace(_cell(backend="ollama-cloud"), run_id=f"r{i}") for i in range(4)]
    assert _cloud_concurrent_process_workers(cells, max_concurrency=3) == 0


def test_cloud_concurrent_process_skips_local_backend() -> None:
    agent_payload = {"max_turns": 8, "tool_budget": 4}
    cells = [_cell(backend="ollama-local", model="qwen3:4b", task_payload=agent_payload)]
    assert _cloud_concurrent_process_workers(cells, max_concurrency=3) == 0


def test_cloud_concurrent_process_clamps_to_pro_ceiling() -> None:
    agent_payload = {"max_turns": 8, "tool_budget": 4}
    cells = [
        replace(_cell(backend="ollama-cloud", task_payload=agent_payload), run_id=f"r{i}")
        for i in range(10)
    ]
    workers = _cloud_concurrent_process_workers(cells, max_concurrency=8)
    # single model → bounded by 4 parallel-per-model
    assert workers == _OLLAMA_CLOUD_PRO_PARALLEL_PER_MODEL


def test_resident_batch_ignores_cloud_cells() -> None:
    """Cloud cells must NOT trigger the resident-batch path; the two paths
    are mutually exclusive by design (resident-batch holds gpu_lease)."""
    cells = [_cell(backend="ollama-cloud") for _ in range(3)]
    assert _resident_batch_model(cells, max_concurrency=3) is None
