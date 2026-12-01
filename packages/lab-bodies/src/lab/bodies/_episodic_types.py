"""Shared types + preamble formatter for the ``prior_memory`` kwarg convention.

Background
----------

:class:`lab.bodies.episodic.EpisodicBody` wraps any inner body with an
episodic-memory recall + record sandwich (ADR-030, Phase 1 E). It calls::

    inner(prompt, prior_memory=<list[EpisodicEntry]>, **kwargs)

For ``EpisodicBody`` to be *actually composable* over arbitrary
claim-emitting bodies, those bodies need to accept ``prior_memory`` with
a **uniform signature and a uniform interpretation** — otherwise every
wrapping site has to special-case the body it's wrapping (and the
2026-06-19 ``plan_with_memory`` body had to re-implement the whole
recall/record sandwich because ``plan_then_execute`` didn't accept the
kwarg).

This module pins the convention so the wrapper does not need to know
body-specific tricks.

Convention
----------

A claim-emitting body that opts in:

1. Accepts a keyword argument ``prior_memory: PriorMemory = None``.
2. When ``prior_memory is None`` or an empty list, behaves identically
   to the pre-convention body (no preamble, no shape change).
3. When ``prior_memory`` is a non-empty list, prepends the output of
   :func:`format_prior_memory_preamble` to its **planner / first-stage
   user prompt**. The system prompt is left unchanged.

The preamble format is stable across bodies so ``EpisodicBody`` doesn't
have to know body-specific tricks — a body that follows this convention
just works under any composition.

Preamble shape
--------------

::

    Prior relevant experience (from episodic memory):
    [1] (role=observation) <content, newlines indented to 4 spaces>
    [2] (role=reflection) <content>
    ...
    <trailing blank line before the live task>

The shape is intentionally compact and self-labelling so the planner can
see (a) that this is *prior* context (not part of the live task), (b)
how many entries there are, and (c) which role each entry came from
(``observation`` vs ``reflection`` vs ``failure`` per ADR-030).

Rollout status
--------------

Tracked in ``docs/runbooks/prior-memory-kwarg-rollout-2026-06-19.md``.
"""

from __future__ import annotations

from lab.platform.memory_store import EpisodicEntry

#: Type alias for the ``prior_memory`` kwarg. ``None`` means "the caller
#: didn't ask for memory injection" — the body must behave identically
#: to its pre-convention form. An empty list means "the caller asked,
#: but recall returned nothing" — the body must still inject no preamble
#: (cold-start path).
PriorMemory = list[EpisodicEntry] | None


def format_prior_memory_preamble(memories: PriorMemory) -> str:
    """Render recalled memories as a prompt-ready preamble.

    Returns the empty string when ``memories`` is ``None`` or an empty
    list. The caller is expected to short-circuit and skip the prepend in
    that case (so the prompt is byte-identical to the pre-convention
    behaviour).

    The output format is fixed by this function and must not vary
    per-body — see the module docstring.
    """
    if not memories:
        return ""
    lines = ["Prior relevant experience (from episodic memory):"]
    for idx, m in enumerate(memories, start=1):
        # Memories are stored as the ``str(result)`` of an inner body —
        # they may be multi-line. Indent continuation lines so the
        # planner can see boundaries between distinct memories.
        body = m.content.strip().replace("\n", "\n    ")
        lines.append(f"[{idx}] (role={m.role}) {body}")
    lines.append("")  # blank-line separator before the live task
    return "\n".join(lines)


__all__ = ["PriorMemory", "format_prior_memory_preamble"]
