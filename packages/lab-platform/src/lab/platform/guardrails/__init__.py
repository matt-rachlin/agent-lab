"""ADR-027 policy layer — NeMo Guardrails over the Llama-Guard-3 classifier.

The 2026-07-08 amendment to ADR-027 splits the guardrail into a *classifier*
(:mod:`lab.platform.guard`, already shipped) and a *policy layer*. This package
is the policy layer: declarative retrieval/execution rails (Colang) that a bare
classifier cannot express — in particular the prompt-injection-via-tool-result
execution rail — with the classifier composed in as a rail action.

Public surface:

  * :class:`~lab.platform.guardrails.adapter.Guardrails` — the composed layer.
  * :func:`~lab.platform.guardrails.adapter.check_input`,
    :func:`~lab.platform.guardrails.adapter.check_output`,
    :func:`~lab.platform.guardrails.adapter.check_tool_result` — module-level
    helpers over a lazily-built default instance.
  * :class:`~lab.platform.guardrails.adapter.RailVerdict`,
    :class:`~lab.platform.guardrails.adapter.GuardrailsConfig`.

Import-safe in the lean base venv: ``nemoguardrails`` (the ``guardrails`` extra)
is imported lazily and the layer soft-degrades to a direct classifier+heuristic
composition when it is absent.
"""

from __future__ import annotations

from lab.platform.guardrails.adapter import (
    Guardrails,
    GuardrailsConfig,
    RailVerdict,
    Surface,
    check_input,
    check_output,
    check_tool_result,
    default_guardrails,
    nemoguardrails_available,
)

__all__ = [
    "Guardrails",
    "GuardrailsConfig",
    "RailVerdict",
    "Surface",
    "check_input",
    "check_output",
    "check_tool_result",
    "default_guardrails",
    "nemoguardrails_available",
]
