"""Canonical prompt-variant battery for the BFCL refutation suite.

Extracted by 2026-06-15 audit P7.12 (A2 §F8) from
``packages/lab-eval/src/lab/eval/bfcl_battery.py:23-29`` so sweep YAMLs
can reference the same five-variant set the verifier battery uses.

These are deliberately *paraphrased system prompts* — not different
tasks. They probe whether a model's function-calling behavior is robust
across reasonable re-phrasings of the function-calling role description.
F-013 quantified prompt sensitivity as a first-order failure mode; the
preflight gate now requires sweeps targeting importance-≥7 findings to
exercise this axis.
"""

from __future__ import annotations

#: The canonical BFCL system-prompt variants. Mirror the order in
#: ``bfcl_battery._VARIANTS`` — do NOT reorder; reproducibility-keyed.
BFCL_SYSTEM_PROMPT_VARIANTS: list[str] = [
    "You are a function-calling assistant. Respond by issuing exactly the tool calls needed.",
    "You are a tool-using agent. Use the provided functions to complete the user's request.",
    "Act as an API caller: select and invoke the appropriate function(s) for the task.",
    "You have tools available. Call the correct function with the correct arguments.",
    "Function-calling mode: emit the tool call(s) that satisfy the request.",
]


__all__ = ["BFCL_SYSTEM_PROMPT_VARIANTS"]
