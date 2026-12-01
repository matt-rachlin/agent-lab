"""substring_check: rubric.answer_substrings deterministic match.

Splits the surface-level substring axis out of
``llm_judge_research_grounded`` so the lab can read it without firing
an LLM judge. Same matching logic the judge uses internally for its
``subs_score`` axis: case-insensitive whole-word substring search,
returning matched/total as the score.

Pairs with ``citation_url_check`` and ``forbidden_inventions_check``
to give callers a fully deterministic version of the three-axis
research-grounded rubric. Reserve LLM-judges for the prose-quality
axis only (per the 2026-06-16 4-agent literature survey C5: replace
LLM-judges with deterministic verifiers where feasible).
"""

from __future__ import annotations

import re

from lab.eval.framework import EvalResult, RunRow, TaskRow, evaluator


@evaluator(
    name="substring_check",
    version="1.0",
    description=(
        "rubric.answer_substrings: fraction case-insensitive whole-word matches "
        "in response_text (deterministic; mirrors llm_judge_research_grounded's "
        "subs_score axis)"
    ),
    threshold=1.0,
    category="deterministic",
)
def substring_check(run: RunRow, task: TaskRow) -> EvalResult:
    rubric = task.payload.get("rubric") or {}
    needles = rubric.get("answer_substrings") or []
    if not isinstance(needles, list) or not needles:
        return EvalResult.skip("no answer_substrings")
    if not run.response_text:
        return EvalResult.failed(reasoning="empty response_text")

    case_sensitive = bool(rubric.get("case_sensitive", False))
    body = run.response_text if case_sensitive else run.response_text.lower()

    valid_needles = [n for n in needles if isinstance(n, str) and n]
    if not valid_needles:
        return EvalResult.skip("no valid answer_substrings")

    matched: list[str] = []
    for needle in valid_needles:
        target = needle if case_sensitive else needle.lower()
        # Whole-word/token match: not preceded or followed by a word char.
        pattern = re.compile(r"(?<!\w)" + re.escape(target) + r"(?!\w)")
        if pattern.search(body):
            matched.append(needle)

    fraction = len(matched) / len(valid_needles)
    passed = fraction >= 1.0
    return EvalResult.scored(
        fraction,
        passed=passed,
        reasoning=(f"matched {len(matched)}/{len(valid_needles)} required substrings"),
        matched_substrings=matched,
        required_substrings=valid_needles,
        fraction=fraction,
    )
