"""llm_judge_research_grounded: grade an answer against the EXP-018 rubric.

The pre-reg (EXP-018-comp-scout-synth-research.md §Method §Task suite) defines
each task's gold rubric as three axes:

  - ``answer_substrings``: strings that must literally appear in the answer
    (case-insensitive). Substantive content the model needs to mention.
  - ``required_citation_domains``: at least one URL in the answer must come
    from one of these domains. The intent: the answer must point at a
    canonical source class for the question.
  - ``forbidden_inventions``: strings the answer must NOT contain. Catches
    confident-but-fabricated extensions (e.g. "BFCL v4" / "FlashAttention 4").

This evaluator computes those three axes deterministically AND consults the
judge LLM (per the pre-reg's "the judge LLM (glm-5.1-cloud) grades against
this rubric") for an overall correctness score. The final score is the most
conservative of all four signals: ``min(subs, cite, inv, judge)``. Per-axis
sub-scores ride in ``EvalResult.metadata`` for downstream analysis.

Skips when:
  - ``task.payload["rubric"]`` is missing or its ``type`` is not
    ``"llm_judge"`` (i.e., this evaluator is not responsible for grading).
  - ``run.response_text`` is empty (no answer to grade).
  - All three rubric axis lists are missing/empty (nothing to check; would
    score 1.0 trivially otherwise).
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

from lab.eval._judge_family import warn_if_same_family
from lab.eval.framework import EvalResult, Judge, RunRow, TaskRow, evaluator

_JUDGE_DEFAULT = "glm-5.1-cloud"

#: URL token shape. Matches ``http(s)://...`` greedily, stops at whitespace
#: or closing punctuation. Mirrors the verifier's URL regex.
_URL_RE = re.compile(r"https?://[^\s)\]\"'<>]+")

#: Trailing prose punctuation stripped from each matched URL ("see https://x,"
#: should yield "https://x").
_TRAILING_PUNCT = ".,;:!?)"


def _extract_urls(text: str) -> list[str]:
    """All URLs textually present in `text`, in order, deduped. Trailing
    prose punctuation (".,;:!?)") is stripped per URL."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in _URL_RE.findall(text):
        url = raw.rstrip(_TRAILING_PUNCT)
        if url and url not in seen:
            seen.add(url)
            out.append(url)
    return out


def _host_matches(host: str, required: str) -> bool:
    """True iff `host` is `required` or a subdomain of `required`.

    Case-insensitive. Handles both ``arxiv.org`` and ``www.arxiv.org`` for
    a required domain of ``arxiv.org``.
    """
    host = host.lower().rstrip(".")
    required = required.lower().rstrip(".")
    return host == required or host.endswith("." + required)


def _citation_score(response_text: str, required_domains: list[str]) -> float:
    """1.0 if at least one URL in `response_text` matches at least one
    required domain. 0.0 otherwise. 1.0 trivially if `required_domains` empty.

    "At least one" semantics matches the pre-reg's intent (e.g.
    ``["nips.cc", "papers.nips.cc"]`` lists equivalent canonical hosts —
    either alone satisfies).
    """
    if not required_domains:
        return 1.0
    urls = _extract_urls(response_text)
    if not urls:
        return 0.0
    for url in urls:
        host = urlparse(url).hostname or ""
        for req in required_domains:
            if _host_matches(host, req):
                return 1.0
    return 0.0


def _substring_score(response_text: str, required_substrings: list[str]) -> float:
    """Fraction of `required_substrings` that appear (case-insensitive) in
    `response_text`. 1.0 trivially if the list is empty."""
    if not required_substrings:
        return 1.0
    haystack = response_text.lower()
    hits = sum(1 for s in required_substrings if s.lower() in haystack)
    return hits / len(required_substrings)


def _invention_score(response_text: str, forbidden: list[str]) -> float:
    """1.0 if NO forbidden string appears in `response_text` (case-insensitive);
    0.0 otherwise. 1.0 trivially if the list is empty."""
    if not forbidden:
        return 1.0
    haystack = response_text.lower()
    for inv in forbidden:
        if inv.lower() in haystack:
            return 0.0
    return 1.0


def _build_judge_prompt(
    *,
    question: str,
    answer: str,
    answer_substrings: list[str],
    required_citation_domains: list[str],
    forbidden_inventions: list[str],
) -> str:
    """Single judge prompt covering all three rubric axes plus overall
    correctness, returning a single 0-to-1 score for the answer.

    The deterministic axis-scoring already happens in code; the judge is asked
    to assess whether the answer is *substantively correct* given the rubric —
    catching cases where the substrings appear but in nonsense surroundings,
    citations are present but unrelated to the claim, etc.
    """
    return (
        f"Question:\n{question}\n\n"
        f"Answer:\n{answer}\n\n"
        f"Grading rubric (the answer is correct iff it satisfies these):\n"
        f"- Must mention (case-insensitive substrings): {answer_substrings or '(none required)'}\n"
        f"- At least one citation domain from: "
        f"{required_citation_domains or '(none required)'}\n"
        f"- Must NOT mention (forbidden inventions): "
        f"{forbidden_inventions or '(none)'}\n\n"
        "Score the answer 0.0 to 1.0 — 1.0 means it is substantively correct, "
        "well-grounded, and satisfies the rubric; 0.0 means it is wrong, "
        "ungrounded, or invents something forbidden. Partial credit for "
        "partially-correct answers. Reply with JSON only."
    )


@evaluator(
    name="llm_judge_research_grounded",
    version="1.0",
    description=(
        "EXP-018 rubric scorer. Combines deterministic axis checks "
        "(answer_substrings, required_citation_domains, forbidden_inventions) "
        "with an LLM judge for overall correctness; final = min(axes, judge)."
    ),
    threshold=0.7,
    category="llm_judge",
    judge_model=_JUDGE_DEFAULT,
)
def llm_judge_research_grounded(
    run: RunRow, task: TaskRow, *, judge: Judge | None = None
) -> EvalResult:
    rubric = task.payload.get("rubric")
    if not isinstance(rubric, dict) or rubric.get("type") != "llm_judge":
        return EvalResult.skip("rubric.type != 'llm_judge' (not this evaluator's responsibility)")
    answer_substrings = rubric.get("answer_substrings") or []
    required_citation_domains = rubric.get("required_citation_domains") or []
    forbidden_inventions = rubric.get("forbidden_inventions") or []
    if not (answer_substrings or required_citation_domains or forbidden_inventions):
        return EvalResult.skip("rubric has no research-grounded axes to evaluate")
    response = run.response_text or ""
    if not response.strip():
        return EvalResult.failed(reasoning="empty response")

    subs_score = _substring_score(response, answer_substrings)
    cite_score = _citation_score(response, required_citation_domains)
    inv_score = _invention_score(response, forbidden_inventions)
    axis_min = min(subs_score, cite_score, inv_score)

    if judge is None:
        # Deterministic-only path: no judge configured. Still a valid score —
        # the axis checks are meaningful on their own and the framework will
        # set passed via the threshold.
        return EvalResult.scored(
            axis_min,
            reasoning=(
                f"axes only (no judge): subs={subs_score:.2f} cite={cite_score:.2f} "
                f"inv={inv_score:.2f}"
            ),
            subs_score=subs_score,
            cite_score=cite_score,
            inv_score=inv_score,
            judge_score=None,
            judge_reasoning=None,
        )

    warn_if_same_family(run.model_litellm_id, _JUDGE_DEFAULT)
    judge_prompt = _build_judge_prompt(
        question=task.payload.get("input") or "",
        answer=response,
        answer_substrings=list(answer_substrings),
        required_citation_domains=list(required_citation_domains),
        forbidden_inventions=list(forbidden_inventions),
    )
    judge_score, judge_reasoning = judge(prompt=judge_prompt)
    final = min(axis_min, judge_score)
    return EvalResult.scored(
        final,
        reasoning=(
            f"subs={subs_score:.2f} cite={cite_score:.2f} inv={inv_score:.2f} "
            f"judge={judge_score:.2f} -> min={final:.2f}"
        ),
        subs_score=subs_score,
        cite_score=cite_score,
        inv_score=inv_score,
        judge_score=judge_score,
        judge_reasoning=judge_reasoning,
    )
