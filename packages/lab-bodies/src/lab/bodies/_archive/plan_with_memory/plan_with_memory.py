"""``plan_with_memory`` — plan_then_execute composed with episodic memory.

This Phase 2 composition body validates two pieces of Phase 1 infra in a
single real body:

* **Episodic memory store** (Phase 1 E, ADR-030, commit ``e7b2450``) —
  past trajectory summaries are recalled before planning, and the new
  trajectory summary is persisted after execution.
* **Typed message bus** (Phase 1 B, ADR-033) — handoffs between the
  recall, plan, and record stages travel inside :class:`Message`
  envelopes that share a single ``trace_id`` and chain ``parent_id``,
  so the attribution labeler / future replay-debug tooling can recover
  who said what at which stage.

The body is a strict composition over two existing pieces — it does
**not** modify :func:`lab.bodies.plan_then_execute.body.plan_then_execute`
or :class:`lab.bodies.episodic.EpisodicBody`. Per ADR-014 §1
(agent-as-tool primitive) the composition is built by chaining typed
edges between the three stages, not by editing the leaves.

Stage diagram::

    +-----------------+        Message[MemoryRecallPayload]
    | recall (Stage 1)| -------------------------------------+
    +-----------------+                                      |
            ^                                                v
            |                                  +---------------------+
            |                                  | planner (Stage 2)    |
            |                                  |  plan_then_execute   |
            |                                  +---------------------+
            |                                                |
            |                       Message[PlanThenExecuteResult]
            |                                                |
            |                                                v
            |                                  +---------------------+
            |   Message[TrajectorySummaryPayload] (reply chain)      |
            +--------------------------------- | record (Stage 3)    |
                                               +---------------------+

The composition flows the trace forward: ``recall.reply(plan)`` → the
plan-output envelope carries the recall envelope's ``message_id`` as
``parent_id``; ``plan.reply(summary)`` chains again. All three envelopes
share the same ``trace_id``, so a single composition run is one trace.

Memory is queried per the inner-body convention used by ``EpisodicBody``
— ``recall(agent=..., query=task, k=k, role_filter="observation")`` —
but this body does **not** wrap the inner via ``EpisodicBody`` because
``plan_then_execute`` does not accept a ``prior_memory`` kwarg. Instead,
the recalled memories are folded into the task string the planner sees,
mirroring how ``EpisodicBody`` would inject them at prompt-time. (See
"Infrastructure gap" in the followup note in the parent ship summary.)
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from lab.bodies._episodic_types import format_prior_memory_preamble
from lab.bodies.plan_then_execute.body import (
    PlanThenExecuteResult,
    plan_then_execute,
)
from lab.platform.memory_store import (
    EmbedFn,
    EpisodicEntry,
    recall,
    remember,
)
from lab.platform.messaging import Message, new_trace_id

logger = logging.getLogger(__name__)


# --- Typed message payloads (ADR-033) ------------------------------------- #


class MemoryRecallPayload(BaseModel):
    """Stage 1 -> Stage 2 envelope payload — recalled prior episodes + task."""

    model_config = ConfigDict(frozen=False, arbitrary_types_allowed=True)

    task: str
    memories: list[EpisodicEntry] = Field(default_factory=list)


class TrajectorySummaryPayload(BaseModel):
    """Stage 2 -> Stage 3 envelope payload — trajectory summary to persist."""

    model_config = ConfigDict(frozen=False, arbitrary_types_allowed=True)

    summary: str
    succeeded: bool
    step_count: int
    failed_step_count: int


# --- Result -------------------------------------------------------------- #


@dataclass
class PlanWithMemoryResult:
    """Output of :func:`plan_with_memory`.

    Mirrors :class:`PlanThenExecuteResult` but adds the memory-stage
    bookkeeping that the composition is responsible for: how many
    prior episodes were recalled, the trace id that connects all three
    envelopes, and the episodic-id under which the trajectory summary
    was persisted (``None`` if the store write soft-degraded).
    """

    inner: PlanThenExecuteResult
    trace_id: str
    recalled_count: int
    summary_text: str
    summary_episodic_id: int | None = None
    memories: list[EpisodicEntry] = field(default_factory=list)

    @property
    def final_answer(self) -> str:
        """Convenience proxy to the inner plan_then_execute final answer."""
        return self.inner.final_answer


# --- Internals ----------------------------------------------------------- #


_PLANNER_AGENT_DEFAULT = "plan_with_memory"


def _format_memories(memories: list[EpisodicEntry]) -> str:
    """Render recalled memories as a prompt-ready preamble.

    Thin shim over :func:`lab.bodies._episodic_types.format_prior_memory_preamble`
    kept for backward-compatibility of this module's import surface.
    Empty list → empty string (the caller short-circuits the prepend).
    """
    return format_prior_memory_preamble(memories)


def _summarize_trajectory(res: PlanThenExecuteResult) -> tuple[str, bool, int, int]:
    """Build a short trajectory summary suitable for episodic storage.

    Returns ``(summary, succeeded, step_count, failed_step_count)``.
    A trajectory "succeeded" iff the plan parsed AND every step is ok.
    """
    step_count = len(res.steps)
    failed = [s for s in res.steps if not s.ok]
    succeeded = res.plan_parse_ok and not failed and step_count > 0
    status = "success" if succeeded else "failure"

    lines = [
        f"Trajectory {status} ({step_count} steps, {len(failed)} failures).",
        f"Final answer: {res.final_answer}",
    ]
    if failed:
        for s in failed:
            err = s.error or "unspecified"
            lines.append(f"Failed step {s.step_id}: {err}")
    return "\n".join(lines), succeeded, step_count, len(failed)


# Type alias for the inner planner — kept as a Callable so the test suite
# can substitute a fake without monkeypatching ``run_agent`` ten layers
# down. Default is the real ``plan_then_execute``.
PlanThenExecuteFn = Callable[..., PlanThenExecuteResult]


# --- Public API ---------------------------------------------------------- #


def plan_with_memory(
    *,
    task: str,
    agent: str = _PLANNER_AGENT_DEFAULT,
    k: int = 3,
    planner_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    executor_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    synthesizer_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    timeout: int = 90,
    litellm_key: str | None = None,
    embed_fn: EmbedFn | None = None,
    trace_id: str | None = None,
    on_message: Callable[[Message[Any]], None] | None = None,
    plan_then_execute_fn: PlanThenExecuteFn = plan_then_execute,
) -> PlanWithMemoryResult:
    """Run plan_then_execute with episodic memory as context.

    Pipeline:

    1. **Recall** top-``k`` past ``observation`` episodes for ``agent``
       matching ``task``. Soft-degrades to an empty list on store
       failure.
    2. **Plan** by prepending the recalled episodes to the task and
       invoking ``plan_then_execute_fn``.
    3. **Record** a trajectory summary (success/failure + final
       answer + failed-step notes) back into the episodic store.

    Handoffs between the three stages travel inside ``Message[T]``
    envelopes that share a single ``trace_id``. ``on_message`` is
    invoked (best-effort) for every envelope emitted — pass it in
    tests to assert envelope shape, or in production to wire
    ``persist_message`` for replay-debug.

    Parameters:

    * ``task`` — the user task, identical to ``plan_then_execute``'s.
    * ``agent`` — episodic-store actor name. The recall + record both
      key off this; pass the same value to share memory across runs.
    * ``k`` — number of prior episodes to recall (default 3).
    * ``planner_model`` / ``executor_model`` / ``synthesizer_model`` /
      ``timeout`` / ``litellm_key`` — passed through to
      ``plan_then_execute_fn``.
    * ``embed_fn`` — soft-degrade hook forwarded to the memory store
      for both recall + record.
    * ``trace_id`` — optional explicit trace id; otherwise a fresh
      uuid4 is generated and used for all three envelopes.
    * ``on_message`` — optional sink for every ``Message`` emitted by
      the composition. Use to attach ``persist_message`` or to assert
      envelope shape in tests.
    * ``plan_then_execute_fn`` — substitution hook for tests. Defaults
      to the real ``plan_then_execute`` body.
    """
    tid = trace_id or new_trace_id()

    # --- Stage 1: recall ------------------------------------------------- #
    memories: list[EpisodicEntry] = []
    try:
        memories = recall(
            agent,
            task,
            k=k,
            embed_fn=embed_fn,
            role_filter="observation",
        )
    except Exception as exc:  # pragma: no cover — soft-degrade safety net
        logger.warning("plan_with_memory recall failed; running with no memory: %s", exc)

    recall_msg: Message[MemoryRecallPayload] = Message[MemoryRecallPayload](
        sender="memory_store",
        recipient="planner",
        stage="recall",
        payload=MemoryRecallPayload(task=task, memories=memories),
        trace_id=tid,
    )
    if on_message is not None:
        on_message(recall_msg)

    # --- Stage 2: plan_then_execute ------------------------------------- #
    # Per the 2026-06-19 ``prior_memory`` kwarg convention
    # (``lab.bodies._episodic_types``), ``plan_then_execute`` now accepts
    # ``prior_memory`` directly and injects the standard preamble itself.
    # plan_with_memory no longer pre-formats the preamble into ``task`` —
    # we hand the raw task + raw memories to the inner body, and the
    # inner body owns the preamble shape. This proves the convention is
    # end-to-end composable.
    inner = plan_then_execute_fn(
        task=task,
        planner_model=planner_model,
        executor_model=executor_model,
        synthesizer_model=synthesizer_model,
        timeout=timeout,
        litellm_key=litellm_key,
        prior_memory=memories,
    )

    plan_msg: Message[PlanThenExecuteResult] = recall_msg.reply(
        inner,
        sender="planner",
        recipient="memory_store",
        stage="plan",
    )
    if on_message is not None:
        on_message(plan_msg)

    # --- Stage 3: record trajectory summary ----------------------------- #
    summary_text, succeeded, step_count, failed_count = _summarize_trajectory(inner)
    summary_payload = TrajectorySummaryPayload(
        summary=summary_text,
        succeeded=succeeded,
        step_count=step_count,
        failed_step_count=failed_count,
    )
    summary_msg: Message[TrajectorySummaryPayload] = plan_msg.reply(
        summary_payload,
        sender="planner",
        recipient="memory_store",
        stage="record",
    )
    if on_message is not None:
        on_message(summary_msg)

    # Role: "observation" for successes (matches EpisodicBody's default
    # record role), "failure" for the failure path so downstream
    # Reflexion-style consumers (ADR-031) can filter by role.
    record_role = "observation" if succeeded else "failure"
    summary_episodic_id: int | None = None
    try:
        summary_episodic_id = remember(
            EpisodicEntry(
                agent=agent,
                role=record_role,
                content=summary_text,
                metadata={
                    "trace_id": tid,
                    "task": task,
                    "step_count": step_count,
                    "failed_step_count": failed_count,
                    "succeeded": succeeded,
                },
            ),
            embed_fn=embed_fn,
        )
    except Exception as exc:  # pragma: no cover — soft-degrade safety net
        logger.warning("plan_with_memory remember failed; trajectory not persisted: %s", exc)

    return PlanWithMemoryResult(
        inner=inner,
        trace_id=tid,
        recalled_count=len(memories),
        summary_text=summary_text,
        summary_episodic_id=summary_episodic_id,
        memories=memories,
    )


__all__ = [
    "MemoryRecallPayload",
    "PlanWithMemoryResult",
    "TrajectorySummaryPayload",
    "plan_with_memory",
]
