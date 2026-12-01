"""lab.bodies.dspy_compile_target — DSPy MIPRO compile target for the verifier.

Wraps the verifier signature (question, answer, citations → verdict, reason)
as a ``dspy.Module`` so DSPy MIPROv2 / BootstrapFewShot can compile prompts
against it. EXP-043 dep.

Soft-degrades when ``dspy`` is not installed: the module imports cleanly but
``compile_verifier`` raises ``DSPyNotAvailable`` with install instructions.
DSPy lands under the ``prompt-opt`` extra (``uv sync -E prompt-opt``).
"""

from lab.bodies.dspy_compile_target.body import (
    DSPyNotAvailable,
    compile_verifier,
    is_dspy_available,
)

__all__ = [
    "DSPyNotAvailable",
    "compile_verifier",
    "is_dspy_available",
]
