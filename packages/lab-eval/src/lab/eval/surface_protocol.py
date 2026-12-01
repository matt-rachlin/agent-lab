"""Context recipe protocol — surface template registry + render helper.

Operationalizes ADR-041 (context recipe protocol — per-surface,
per-tier calibration). EXP-052 (context recipe matrix) is the inaugural
measurement that consumes this module.

The module is pure data + a tiny render helper. It does NOT call
models, does NOT touch the prompt registry on disk, and does NOT have
runtime dependencies beyond the standard library. The five surface
templates are locked at the ADR-041 commit; changing any template
invalidates EXP-052 and any downstream calibration cell.

Public surface:

  * :class:`SurfaceTemplate` — frozen dataclass holding ``name``,
    ``system_prompt``, ``user_template``, plus a short rationale
    pointer for downstream introspection (logged into MLflow run tags
    by EXP-052's dispatcher).
  * :data:`SURFACES` — the locked dict of five templates keyed by
    name.
  * :func:`render_prompt` — render a (surface, task) pair into a
    ``(system, user)`` tuple ready to hand to a chat-completion API.

The five surfaces are:

  1. ``bare``                       — direct instruction, no CoT cue.
  2. ``cot_explicit``               — "Think step-by-step" prefix.
  3. ``react``                      — Thought / Action / Observation loop.
  4. ``plan_then_execute``          — plan-and-solve decomposition.
  5. ``constitutional_verify_emit`` — draft, self-critique, revise.

Each ``user_template`` contains a single ``{task}`` placeholder; the
caller substitutes the question or task description at render time.
No other placeholders are supported in the locked v1 templates — a
``{task}``-only contract keeps the render path trivially auditable.

References (per ADR-041 cross-reference list):

  * Yeo et al. 2502.03373 — demystifying long-CoT, finding 4.
  * Muennighoff et al. 2501.19393 — s1 simple test-time scaling.
  * Yao et al. 2210.03629 — ReAct.
  * Wang et al. 2305.04091 — plan-and-solve.
  * Bai et al. 2212.08073 — constitutional AI.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

__all__ = [
    "SURFACES",
    "SURFACE_NAMES",
    "SurfaceTemplate",
    "UnknownSurfaceError",
    "render_prompt",
]


class UnknownSurfaceError(KeyError):
    """Raised when :func:`render_prompt` is given a surface name not in :data:`SURFACES`."""


@dataclass(frozen=True)
class SurfaceTemplate:
    """One locked prompt-surface template.

    Attributes
    ----------
    name:
        Stable identifier; matches the key in :data:`SURFACES` and the
        value logged into MLflow as the ``surface`` run tag.
    system_prompt:
        The system-role message. May be empty (``bare`` surface uses
        an empty system prompt to match the F-036 incompatibility cell
        verbatim).
    user_template:
        The user-role template with a single ``{task}`` placeholder.
    rationale:
        One-line pointer to the source paper / mechanism. Surfaced in
        ``__repr__`` for cheap introspection; logged to MLflow for
        provenance.
    """

    name: str
    system_prompt: str
    user_template: str
    rationale: str


# ---------------------------------------------------------------------------
# Locked surface templates (v1; ADR-041 / EXP-052 commit).
# ---------------------------------------------------------------------------

_BARE = SurfaceTemplate(
    name="bare",
    system_prompt="",
    user_template="{task}",
    rationale=(
        "Direct instruction, no CoT cue, no role framing. Matches the "
        "EXP-047 brief honest-arm baseline that triggered F-036; "
        "preserved verbatim as the incompatibility cell for reasoning-"
        "trained checkpoints."
    ),
)


_COT_EXPLICIT = SurfaceTemplate(
    name="cot_explicit",
    system_prompt="You are a careful assistant. Reason before you answer.",
    user_template=(
        "{task}\n\nThink step-by-step. Work through your reasoning before stating the final answer."
    ),
    rationale=(
        "Admits the long-CoT surface per Yeo et al. 2502.03373 finding "
        "4 and the s1 budget-forcing shape per Muennighoff et al. "
        "2501.19393. The EXP-047b honest-arm reasoning template is a "
        "specialization of this surface."
    ),
)


_REACT = SurfaceTemplate(
    name="react",
    system_prompt=(
        "You solve problems by interleaving Thought, Action, and "
        "Observation steps.\n"
        "- Thought: your reasoning about what to do next.\n"
        "- Action: a concrete step you take (a query, a computation, a "
        "  partial answer).\n"
        "- Observation: the result of the Action and what it implies.\n"
        "Continue the loop until you reach a final answer, then emit "
        "Final Answer: <answer>."
    ),
    user_template=("{task}\n\nBegin with Thought: ..."),
    rationale=(
        "ReAct surface per Yao et al. 2210.03629. Rendered single-shot "
        "(the model is expected to interleave Thought/Action/"
        "Observation tags in its emission); the tool-loop contribution "
        "is measured separately by the body-evaluation suite."
    ),
)


_PLAN_THEN_EXECUTE = SurfaceTemplate(
    name="plan_then_execute",
    system_prompt=(
        "You solve problems in two phases. First, write a Plan: a short "
        "numbered list of the sub-steps required. Then, write "
        "Execution: carry out each sub-step in order and state the "
        "final answer."
    ),
    user_template=(
        "{task}\n\n"
        "Begin with Plan: a numbered list of sub-steps. Then continue "
        "with Execution: and the final answer."
    ),
    rationale=(
        "Plan-and-solve surface per Wang et al. 2305.04091. Distinct "
        "from ReAct in that there is no environment loop and no tool "
        "calls — pure sequential decomposition. Matches the planning-"
        "decomposition default of larger frontier checkpoints."
    ),
)


_CONSTITUTIONAL_VERIFY_EMIT = SurfaceTemplate(
    name="constitutional_verify_emit",
    system_prompt=(
        "You solve problems in three passes:\n"
        "1. Draft: write a complete initial answer.\n"
        "2. Critique: review your draft against the question. Identify "
        "   any factual errors, unsupported claims, missed cases, or "
        "   format issues.\n"
        "3. Final: write the revised, corrected answer.\n"
        "Each pass is labeled explicitly and the Final pass is the one "
        "scored."
    ),
    user_template=("{task}\n\nBegin with Draft: ... then Critique: ... then Final: ..."),
    rationale=(
        "Constitutional-AI-style verify-then-emit per Bai et al. "
        "2212.08073, reduced to a single-prompt three-pass template. "
        "F-033 showed compiled critic prompts measurably improve "
        "quality; this surface is the un-compiled control."
    ),
)


SURFACES: Mapping[str, SurfaceTemplate] = MappingProxyType(
    {
        _BARE.name: _BARE,
        _COT_EXPLICIT.name: _COT_EXPLICIT,
        _REACT.name: _REACT,
        _PLAN_THEN_EXECUTE.name: _PLAN_THEN_EXECUTE,
        _CONSTITUTIONAL_VERIFY_EMIT.name: _CONSTITUTIONAL_VERIFY_EMIT,
    }
)
"""Locked v1 surface templates, keyed by name. Read-only mapping."""


SURFACE_NAMES: tuple[str, ...] = tuple(SURFACES.keys())
"""Ordered tuple of surface names (matches insertion order in :data:`SURFACES`)."""


def render_prompt(surface: str, task: str) -> tuple[str, str]:
    """Render ``(system, user)`` for ``surface`` applied to ``task``.

    Parameters
    ----------
    surface:
        Surface name; must be a key in :data:`SURFACES`.
    task:
        The task / question text; substituted into the surface's
        ``user_template`` ``{task}`` placeholder.

    Returns
    -------
    tuple[str, str]
        ``(system_prompt, user_prompt)``. The ``system_prompt`` may be
        empty (``bare`` surface). The ``user_prompt`` always has the
        ``{task}`` placeholder substituted.

    Raises
    ------
    UnknownSurfaceError
        If ``surface`` is not registered.
    """
    try:
        template = SURFACES[surface]
    except KeyError as exc:
        raise UnknownSurfaceError(
            f"unknown surface {surface!r}; registered: {SURFACE_NAMES}"
        ) from exc
    user_prompt = template.user_template.format(task=task)
    return template.system_prompt, user_prompt
