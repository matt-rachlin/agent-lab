"""lab.bodies.critic — EXP-043 MIPRO-compiled critic body.

A single-call critic that takes ``(question, answer, citations)`` and
returns ``{verdict, reason}`` where ``verdict in {grounded, unverified,
rejected}``. The body wraps the MIPROv2-compiled instruction MIPRO landed
on in the EXP-043 (repurposed 2026-06-19) run; the instruction is held
verbatim in :mod:`lab.bodies.critic.prompts`.

Sibling of :mod:`lab.bodies.verifier`: the verifier body is a tool-using
read-only auditor over a researcher's grounded payload; the critic body
is a closed-book pass/fail call over an answer + citation list, with no
tool calls and no side effects.
"""

from lab.bodies.critic.critic import Critique, critique
from lab.bodies.critic.prompts import COMPILED_INSTRUCTION

__all__ = [
    "COMPILED_INSTRUCTION",
    "Critique",
    "critique",
]
