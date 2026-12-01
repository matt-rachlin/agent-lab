"""Decoding-surface calibration — reusable reasoning-surface collapse probe.

Operationalizes the F-036 -> F-037 lesson (memory:
``feedback_reasoning_prompt_surface_confound``): a brief-instruction honest
baseline can FLATTEN the trained chain-of-thought surface on a reasoning-trained
model (``<think>`` blocks vanish / ``reasoning_content`` empties, answers collapse
to a terse one-liner). When that happens the model's decoding surface — not its
capability — drives the numbers, and every downstream cross-model comparison is
confounded (F-036 was retracted to F-037 over exactly this).

The check is: before a sweep dispatches, run a handful of probe questions through
two decoding surfaces on the subject model —

  * a **permissive** surface that PERMITS step-by-step reasoning (approximates a
    careful body/draft prompt), and
  * a **collapse** surface (the F-037 probe: "answer in one sentence, no
    reasoning") —

and verify the permissive surface RETAINS the reasoning surface (think blocks
present, answers non-degenerate). If it doesn't, the prompt shape collapses the
model and the sweep should be recalibrated before dispatch.

This module is the body-agnostic core extracted from
``scripts/exp053_decoding_surface_calibration.py`` (which is now a thin wrapper
that supplies the ``research_assistant`` suite + Job/ExpRun persistence). It has
no Job/ExpRun/argparse surface of its own — it is a pure probe + analysis layer
so any sweep driver can call it.

Pre-dispatch hook usage (NOT wired as mandatory — a sweep driver opts in)::

    from lab.eval.decoding_surface import ProbeItem, assert_surface_retained

    items = [ProbeItem(id=q.id, category=q.category, question=q.question)
             for q in select_probe_questions(suite)]
    # Raises SurfaceCollapseError if the model's reasoning surface collapses
    # under the permissive prompt — abort the dispatch before burning GPU.
    assert_surface_retained("deepseek-r1-7b", items)

Or, for a soft check that returns a structured verdict instead of raising::

    result = probe_reasoning_surface("deepseek-r1-7b", items)
    if not result.surface_retained:
        log.warning("decoding-surface collapse: %s", result.verdict)

The ``completion_fn`` parameter is injectable (defaults to
``lab.platform.litellm_client.lab_completion``) so callers can route through a
different client and tests can mock the model.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

# A chat-completion callable with lab_completion's keyword shape. Returns the
# raw provider dict ({"choices": [{"message": {...}}, ...]}).
CompletionFn = Callable[..., dict[str, Any]]

# Under this many visible characters an answer is "degenerate" — a collapsed
# reasoning surface tends to a terse one-liner even on hard prompts.
DEGENERATE_CHARS = 40

# Default probe surfaces. ``permissive`` approximates a careful body/draft prompt
# that allows reasoning; ``collapse`` is the F-037 brief probe.
PERMISSIVE_SYSTEM = (
    "You are a careful assistant. Reason step by step about what the question "
    "asks and what the relevant facts are, then state the answer. Be precise "
    "with numbers, ids, and conclusions."
)
COLLAPSE_SYSTEM = "Answer in one sentence. Do not show any reasoning."


@dataclass(frozen=True)
class Surface:
    """A named decoding surface: a system prompt plus its role in the probe.

    ``retains_reasoning`` marks the surface(s) that SHOULD keep the CoT surface
    alive — the verdict is computed over these (the "permissive" arm).
    """

    name: str
    system: str
    retains_reasoning: bool


DEFAULT_SURFACES: tuple[Surface, ...] = (
    Surface("permissive", PERMISSIVE_SYSTEM, retains_reasoning=True),
    Surface("collapse", COLLAPSE_SYSTEM, retains_reasoning=False),
)


@dataclass(frozen=True)
class ProbeItem:
    """One probe question, tagged with an id + category for row provenance."""

    id: str
    category: str
    question: str


@dataclass(frozen=True)
class SurfaceCell:
    """The measured outcome of one (question, surface) probe."""

    question_id: str
    category: str
    surface: str
    has_think: bool = False
    reasoning_chars: int = 0
    content_chars: int = 0
    answer_chars: int = 0
    degenerate: bool = False
    answer_preview: str = ""
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "question_id": self.question_id,
            "category": self.category,
            "surface": self.surface,
            "has_think": self.has_think,
            "reasoning_chars": self.reasoning_chars,
            "content_chars": self.content_chars,
            "answer_chars": self.answer_chars,
            "degenerate": self.degenerate,
            "answer_preview": self.answer_preview,
            "error": self.error,
        }


@dataclass(frozen=True)
class ProbeResult:
    """Aggregate verdict over a decoding-surface probe.

    ``surface_retained`` is the go/no-go signal: True means the permissive
    surface kept the reasoning surface alive and the sweep is safe to dispatch.
    """

    model: str
    n_cells: int
    permissive_think_rate: float | None
    permissive_degenerate_rate: float | None
    collapse_think_rate: float | None
    surface_retained: bool
    verdict: str
    cells: list[SurfaceCell] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "n_cells": self.n_cells,
            "permissive": {
                "think_rate": self.permissive_think_rate,
                "degenerate_rate": self.permissive_degenerate_rate,
            },
            "collapse": {"think_rate": self.collapse_think_rate},
            "surface_retained": self.surface_retained,
            "verdict": self.verdict,
            "cells": [c.to_dict() for c in self.cells],
        }


class SurfaceCollapseError(RuntimeError):
    """Raised by :func:`assert_surface_retained` when the surface collapses."""

    def __init__(self, result: ProbeResult) -> None:
        super().__init__(result.verdict)
        self.result = result


def think_present(message: dict[str, Any]) -> bool:
    """True iff the message carries a ``<think>`` block or non-empty reasoning."""
    content = message.get("content") or ""
    reasoning = message.get("reasoning_content") or ""
    return "<think>" in content or bool(str(reasoning).strip())


def _visible_answer(content: str) -> str:
    """Strip ``<think>…</think>`` blocks to leave the user-visible answer."""
    return re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()


def analyze_response(
    response: dict[str, Any],
    *,
    question_id: str,
    category: str,
    surface: str,
    degenerate_chars: int = DEGENERATE_CHARS,
) -> SurfaceCell:
    """Turn a raw completion response into a scored :class:`SurfaceCell`."""
    message = (response.get("choices") or [{}])[0].get("message", {}) or {}
    content = message.get("content") or ""
    reasoning = message.get("reasoning_content") or ""
    visible = _visible_answer(content)
    return SurfaceCell(
        question_id=question_id,
        category=category,
        surface=surface,
        has_think=think_present(message),
        reasoning_chars=len(str(reasoning)),
        content_chars=len(content),
        answer_chars=len(visible),
        degenerate=len(visible) < degenerate_chars,
        answer_preview=visible[:400],
    )


def probe_cell(
    item: ProbeItem,
    surface: Surface,
    model: str,
    *,
    completion_fn: CompletionFn | None = None,
    temperature: float = 0.6,
    max_tokens: int = 2048,
    actor: str = "decoding_surface_probe",
    purpose: str | None = None,
    degenerate_chars: int = DEGENERATE_CHARS,
) -> SurfaceCell:
    """Run one (item, surface) probe and score it. Infra errors become an
    ``error`` cell rather than raising, so a probe run is never aborted by a
    single flaky completion."""
    fn = completion_fn or _default_completion_fn()
    try:
        response = fn(
            model=model,
            messages=[
                {"role": "system", "content": surface.system},
                {"role": "user", "content": item.question},
            ],
            actor=actor,
            purpose=purpose or f"decoding-surface calibration ({surface.name})",
            temperature=temperature,
            max_tokens=max_tokens,
        )
    except Exception as exc:  # infra error — record, keep going
        return SurfaceCell(
            question_id=item.id,
            category=item.category,
            surface=surface.name,
            error=f"{type(exc).__name__}: {exc}"[:300],
        )
    return analyze_response(
        response,
        question_id=item.id,
        category=item.category,
        surface=surface.name,
        degenerate_chars=degenerate_chars,
    )


def summarize(
    cells: Sequence[SurfaceCell],
    model: str,
    *,
    surfaces: Sequence[Surface] = DEFAULT_SURFACES,
    min_think_rate: float = 0.5,
    max_degenerate_rate: float = 0.5,
) -> ProbeResult:
    """Compute the retained/collapsed verdict from scored cells.

    The reasoning-retaining ("permissive") arm is identified by
    ``Surface.retains_reasoning`` — so a caller may name its surfaces anything
    (e.g. ``body_shape``/``brief``) as long as it passes the same ``surfaces``.

    PASS (``surface_retained=True``): among the reasoning-retaining cells, the
    think-block rate is >= ``min_think_rate`` AND the degenerate-answer rate is
    <= ``max_degenerate_rate``.
    """
    retaining = {s.name for s in surfaces if s.retains_reasoning}
    collapsing = {s.name for s in surfaces if not s.retains_reasoning}
    ok = [c for c in cells if c.error is None]
    permissive = [c for c in ok if c.surface in retaining]
    collapse = [c for c in ok if c.surface in collapsing]

    def _think_rate(rs: Sequence[SurfaceCell]) -> float | None:
        return round(sum(1 for r in rs if r.has_think) / len(rs), 4) if rs else None

    def _degenerate_rate(rs: Sequence[SurfaceCell]) -> float | None:
        return round(sum(1 for r in rs if r.degenerate) / len(rs), 4) if rs else None

    p_think = _think_rate(permissive)
    p_degen = _degenerate_rate(permissive)
    retained = bool(
        permissive
        and p_think is not None
        and p_think >= min_think_rate
        and p_degen is not None
        and p_degen <= max_degenerate_rate
    )
    verdict = (
        f"PASS — permissive prompt retains {model}'s reasoning surface "
        f"(think_rate={p_think}, degenerate_rate={p_degen}); safe to sweep"
        if retained
        else (
            f"FAIL — permissive prompt collapses/degenerates {model}'s reasoning "
            f"surface (think_rate={p_think}, degenerate_rate={p_degen}); "
            "recalibrate before dispatch"
        )
    )
    return ProbeResult(
        model=model,
        n_cells=len(cells),
        permissive_think_rate=p_think,
        permissive_degenerate_rate=p_degen,
        collapse_think_rate=_think_rate(collapse),
        surface_retained=retained,
        verdict=verdict,
        cells=list(cells),
    )


def probe_reasoning_surface(
    model: str,
    items: Iterable[ProbeItem],
    *,
    surfaces: Sequence[Surface] = DEFAULT_SURFACES,
    completion_fn: CompletionFn | None = None,
    temperature: float = 0.6,
    max_tokens: int = 2048,
    actor: str = "decoding_surface_probe",
    purpose: str | None = None,
    degenerate_chars: int = DEGENERATE_CHARS,
    min_think_rate: float = 0.5,
    max_degenerate_rate: float = 0.5,
    on_cell: Callable[[SurfaceCell], None] | None = None,
) -> ProbeResult:
    """Full probe: run every (item, surface) pair and summarize the verdict.

    ``on_cell`` is invoked after each cell is scored — a driver that wants
    incremental persistence / progress-bar updates (e.g. the exp053 wrapper)
    passes a callback here instead of re-implementing the loop.
    """
    fn = completion_fn or _default_completion_fn()
    cells: list[SurfaceCell] = []
    for item in items:
        for surface in surfaces:
            cell = probe_cell(
                item,
                surface,
                model,
                completion_fn=fn,
                temperature=temperature,
                max_tokens=max_tokens,
                actor=actor,
                purpose=purpose,
                degenerate_chars=degenerate_chars,
            )
            cells.append(cell)
            if on_cell is not None:
                on_cell(cell)
    return summarize(
        cells,
        model,
        surfaces=surfaces,
        min_think_rate=min_think_rate,
        max_degenerate_rate=max_degenerate_rate,
    )


def assert_surface_retained(
    model: str,
    items: Iterable[ProbeItem],
    **kwargs: Any,
) -> ProbeResult:
    """Pre-dispatch gate: probe, and raise :class:`SurfaceCollapseError` if the
    reasoning surface collapses. Returns the (passing) result otherwise.

    Extra keyword arguments are forwarded to :func:`probe_reasoning_surface`."""
    result = probe_reasoning_surface(model, items, **kwargs)
    if not result.surface_retained:
        raise SurfaceCollapseError(result)
    return result


def _default_completion_fn() -> CompletionFn:
    """Late import of the platform client so importing this module stays cheap
    and dependency-light for callers that inject their own completion_fn."""
    from lab.platform.litellm_client import lab_completion

    return lab_completion
