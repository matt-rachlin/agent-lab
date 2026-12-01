"""lab.bodies.supervisor — hierarchical decompose / dispatch / aggregate.

Eleventh deployable multi-agent body. First production use of the
hierarchical composition shape (ADR-014 §3):

1. **Decomposer LAR** reads the user's task and emits a JSON plan: a
   list of typed sub-tasks ``[{"specialist": <name>, "sub_task": <str>},
   ...]``. The decomposer chooses from a registry of available
   specialists (kept simple — name is a string, no per-specialist
   prompting yet).
2. **Pure-logic dispatcher** routes each sub-task to the corresponding
   specialist callable from the registry, capturing outputs (and any
   exception strings) per sub-task. Specialists run sequentially in v0
   to keep audit traces linear; a follow-up can add a ThreadPoolExecutor
   stage like ``research_fanout`` once the contract is stable.
3. **Aggregator LAR** receives the original task + every sub-result
   verbatim, and writes the user-facing final answer.

This shape composes the *other* nine bodies — the supervisor's registry
parameter accepts any ``Callable[[str], str]``, so callers wire in
whichever specialists make sense for their domain (research_pipeline
for question-answering, reflective_writer for prose, debugger for
trace-classification, etc.). No new primitives needed beyond
``run_agent`` — the orchestration is plain Python around three LARs.

Tier per ADR-026: decomposer + aggregator each take an independent
model id. The hierarchical pattern's value proposition is using a
strong model (tier 1) for planning + aggregation while specialists
stay tier 0 — the cloud cost is paid only twice per outer call, not
once per sub-task.

Actor name is ``supervisor``; not in PRIVATE_ACTORS.
"""

from lab.bodies.supervisor.body import (
    SubTaskResult,
    SupervisorPlan,
    SupervisorResult,
    supervise,
)

__all__ = [
    "SubTaskResult",
    "SupervisorPlan",
    "SupervisorResult",
    "supervise",
]
