"""lab.bodies.theorem_prover — Lean 4 tactic-search prover (ADR-029).

Symbolic-reasoning body for the symbolic-bdi driving domain on the
2026-06-18 agent-build plan (Phase 2). Wraps the
:func:`lab.agent.tools.lean_check.lean_check` primitive (Phase 0 #7)
with a try-then-backtrack tactic-search loop:

1. **Retrieve.** A LeanDojo-style premise retriever surfaces candidate
   Mathlib lemma names for the goal (currently a stub — see
   :func:`_retrieve_premises` — until a Mathlib KB is wired).
2. **Propose.** An LLM produces a candidate proof given the theorem
   statement, retrieved premises, and any prior failed attempts (with
   the kernel's diagnostic).
3. **Check.** :func:`lean_check` verifies the candidate against the
   host's Lean binary. Per the Phase 0 #7 contract, the tool returns a
   clean dict with ``status`` in ``accepted | rejected | partial |
   timed_out | unavailable | error``.
4. **Backtrack or stop.** ``accepted`` stops with ``proved=True``;
   ``rejected`` / ``partial`` / ``timed_out`` feed back into the next
   attempt; ``unavailable`` exits immediately (soft-degrade — Lean is
   not on this box).

The body never raises on missing infrastructure: a host without ``lean``
returns ``proved=False`` with ``lean_check_status="unavailable"`` so
upstream composition can route around it.

Precondition for EXP-046 THEOREM-PROVER-001 and the
``math_correctness`` scoreboard tier.
"""

from lab.bodies.theorem_prover.body import (
    ProofAttempt,
    TheoremProverConfig,
    TheoremProverResult,
    theorem_prover,
)

__all__ = [
    "ProofAttempt",
    "TheoremProverConfig",
    "TheoremProverResult",
    "theorem_prover",
]
