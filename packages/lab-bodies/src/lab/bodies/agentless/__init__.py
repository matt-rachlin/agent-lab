"""lab.bodies.agentless — three-phase SWE-bench baseline (localize -> repair -> validate).

Strong simple Agentless baseline (Xia et al. 2024). Three distinct LLM passes
plus a deterministic validate phase:

1. **Localize.** Build a :class:`lab.platform.repo_map.RepoMap` (with PageRank
   when ``use_pagerank=True``), surface the highest-weight Python files +
   their top-level signatures, and ask the LLM to pick the fix-site
   files/functions.
2. **Repair.** Show the LLM the localized signatures and the issue; ask for a
   single unified diff. Iterate up to ``max_repair_attempts`` if the diff
   doesn't apply cleanly.
3. **Validate.** When ``run_tests=True``, apply the diff inside the sandbox
   and run the project's test command. ``tests_passed=None`` when validation
   is disabled.

Forms the strong simple baseline for EXP-041 (Agentless vs
``plan_then_execute`` composition). Tier per ADR-026: actor ``agentless``
defaults to tier-0 local; pass cloud model ids via :class:`AgentlessConfig`
fields if/when those are added.
"""

from lab.bodies.agentless.body import (
    AgentlessConfig,
    AgentlessResult,
    TestRunner,
    agentless,
)

__all__ = [
    "AgentlessConfig",
    "AgentlessResult",
    "TestRunner",
    "agentless",
]
