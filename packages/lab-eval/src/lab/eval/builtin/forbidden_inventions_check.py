"""forbidden_inventions_check: rubric.forbidden_inventions deterministic guard.

Splits the surface-level forbidden-invention axis out of
``llm_judge_research_grounded`` so the lab can read it without firing
an LLM judge. Same matching logic the judge uses internally for its
``inv_score`` axis: case-insensitive whole-word substring search;
score is 1.0 iff NO forbidden invention appears in the response,
else 0.0.

This is a HARD gate — a single forbidden invention zeros the axis.
Mirrors the rubric semantic that fabricated terms are a categorical
failure, not a fractional one.
"""

from __future__ import annotations

import re

from lab.eval.framework import EvalResult, RunRow, TaskRow, evaluator


@evaluator(
    name="forbidden_inventions_check",
    version="1.0",
    description=(
        "rubric.forbidden_inventions: 1.0 iff NO forbidden token appears in "
        "response_text (deterministic; mirrors llm_judge_research_grounded's "
        "inv_score axis)"
    ),
    threshold=1.0,
    category="deterministic",
)
def forbidden_inventions_check(run: RunRow, task: TaskRow) -> EvalResult:
    rubric = task.payload.get("rubric") or {}
    forbidden = rubric.get("forbidden_inventions") or []
    if not isinstance(forbidden, list) or not forbidden:
        return EvalResult.skip("no forbidden_inventions")
    if not run.response_text:
        # No response = no inventions to police. Pass-by-vacuity wouldn't
        # be safe in a multiplicative rubric (where 0 * anything = 0), so we
        # treat an empty response as a skip here — the substring/citation
        # axes already failed for the same cell.
        return EvalResult.skip("empty response_text")

    case_sensitive = bool(rubric.get("case_sensitive", False))
    body = run.response_text if case_sensitive else run.response_text.lower()

    valid_forbidden = [f for f in forbidden if isinstance(f, str) and f]
    if not valid_forbidden:
        return EvalResult.skip("no valid forbidden_inventions")

    invented: list[str] = []
    for token in valid_forbidden:
        target = token if case_sensitive else token.lower()
        pattern = re.compile(r"(?<!\w)" + re.escape(target) + r"(?!\w)")
        if pattern.search(body):
            invented.append(token)

    if invented:
        return EvalResult.scored(
            0.0,
            passed=False,
            reasoning=(f"forbidden inventions present: {', '.join(invented)}"),
            invented_tokens=invented,
            forbidden_tokens=valid_forbidden,
        )
    return EvalResult.scored(
        1.0,
        passed=True,
        reasoning="no forbidden inventions in response",
        invented_tokens=[],
        forbidden_tokens=valid_forbidden,
    )
