"""lab.bodies.premise_capture — NL ↔ formal round-trip premise-capture audit.

Symbolic-reasoning body. Mitigates the anti-pattern
"solver-as-ground-truth-without-audit": Z3 / FOL prover / Lean returns
UNSAT (or VALID / PROVED), but the natural-language → formal encoding
silently dropped a key premise. The solver was right about the
malformed problem; the encoding was wrong.

Given ``(original_nl, formal_encoding, solver_verdict)`` the body:

1. **Translates** the formal encoding back to natural language via an
   LLM, with a system prompt parameterized by the detected formal
   flavor (SMT-LIB / FOL / Lean).
2. **Asks a judge** whether the round-trip NL is semantically
   equivalent to the original problem and, if not, which premises
   from the original are absent from the back-translation. The judge
   returns a structured JSON object — `dropped_premises` lifts out the
   list.
3. Emits ``trust_verdict=False`` whenever the judge flags
   non-equivalence; downstream consumers should then refuse to trust
   the solver's verdict for this problem.

Companion to the ``verifier`` and ``chain_of_verification`` bodies:
those mitigate hallucination on the writer's side; this one mitigates
the encoder's side. Required Phase-2 deliverable for the symbolic
domain on the 2026-06-18 agent-build plan.
"""

from lab.bodies._archive.premise_capture.body import (
    FORMAL_FLAVORS,
    FormalFlavor,
    PremiseCaptureResult,
    detect_formal_flavor,
    premise_capture,
)

__all__ = [
    "FORMAL_FLAVORS",
    "FormalFlavor",
    "PremiseCaptureResult",
    "detect_formal_flavor",
    "premise_capture",
]
