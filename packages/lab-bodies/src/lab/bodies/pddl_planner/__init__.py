"""lab.bodies.pddl_planner — classical-planning bridge body.

Symbolic-reasoning body for the symbolic-bdi driving domain on the
2026-06-18 agent-build plan (Phase 2). The pipeline is:

1. **Formalize.** An LLM translates a natural-language goal + world
   state into a PDDL domain + problem pair.
2. **Solve.** The pair is handed to
   :func:`lab.agent.tools.pddl_solve.pddl_solve` — Fast Downward via
   subprocess, ``side_effect="external_read"`` per ADR-013. The
   FastMCP ``@mcp.tool()`` decorator leaves the inner callable intact
   so we call it as a plain Python function.
3. **Verbalize.** A second LLM call converts the action sequence back
   into a one-paragraph natural-language plan, or explains the
   failure when the planner returned ``no_plan`` / ``timeout`` /
   ``parse_error`` / ``unavailable``.

Mirrors the :mod:`lab.bodies.logic_lm` Pattern (Pan 2023's "Logic-LM"
applied to classical planning). The body soft-degrades whenever the
underlying ``downward`` binary is missing — the status is surfaced
verbatim and the verbalizer explains it without inventing a plan.
"""

from lab.bodies.pddl_planner.body import (
    PDDLPlannerResult,
    pddl_planner,
)

__all__ = [
    "PDDLPlannerResult",
    "pddl_planner",
]
