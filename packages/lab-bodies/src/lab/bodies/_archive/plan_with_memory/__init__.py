"""Plan-with-memory composition body (Phase 2).

Wraps :func:`lab.bodies.plan_then_execute.body.plan_then_execute` with an
episodic-memory recall step (Phase 1 E / ADR-030) and hands off between
the stages with typed :class:`lab.platform.messaging.Message` envelopes
(Phase 1 B / ADR-033).

This module is the **first Phase 2 composition** — it validates two
pieces of Phase 1 infra (episodic store + typed message bus) in one
real composition body, without modifying ``plan_then_execute`` or the
``EpisodicBody`` wrapper. Compose, don't modify (ADR-014 §1).

Import path::

    from lab.bodies._archive.plan_with_memory import plan_with_memory, PlanWithMemoryResult
"""

from __future__ import annotations

from lab.bodies._archive.plan_with_memory.plan_with_memory import (
    MemoryRecallPayload,
    PlanWithMemoryResult,
    TrajectorySummaryPayload,
    plan_with_memory,
)

__all__ = [
    "MemoryRecallPayload",
    "PlanWithMemoryResult",
    "TrajectorySummaryPayload",
    "plan_with_memory",
]
