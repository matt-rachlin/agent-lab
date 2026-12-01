"""lab.bodies.logic_lm — Logic-LM pattern (Pan 2023).

Symbolic-reasoning body for the symbolic-bdi driving domain on the
2026-06-18 agent-build plan (Phase 2). The pipeline is:

1. **Formalize.** An LLM translates a natural-language problem into a
   formal encoding (SMT-LIB for Z3, sympy expressions for SymPy).
2. **Solve.** The encoding is handed to the matching solver
   (:func:`lab.agent.tools.z3_solve.z3_solve` /
   :func:`lab.agent.tools.sympy_eval.sympy_eval`) — the solvers
   registered for ADR-013's read-tier. We call them as plain Python
   functions; the FastMCP ``@mcp.tool()`` decorator leaves the inner
   callable intact.
3. **Audit.** :func:`lab.bodies.premise_capture.premise_capture` runs a
   formal → NL round-trip and asks a judge whether every premise from
   the original problem survived the encoding. If the audit flags a
   dropped premise the result's ``trusted`` flag is forced ``False``.
4. **Verbalize.** A second LLM call converts the solver verdict back
   into a one-paragraph natural-language answer.

``trusted`` is the load-bearing field — it's the joint of "the solver
returned a clean verdict" AND "the audit passed". Callers should refuse
to act on the verbalized answer when ``trusted`` is ``False``.
"""

from lab.bodies._archive.logic_lm.body import (
    LogicLMResult,
    SolverBackend,
    logic_lm,
)

__all__ = [
    "LogicLMResult",
    "SolverBackend",
    "logic_lm",
]
