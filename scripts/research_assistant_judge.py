"""LLM-judge(s) for EXP-053 claim alignment + answer correctness.

Two SEPARATE judge passes share the same transport (glm-5.2-cloud by default
via ``lab_completion``), following the EXP-024 grounding-judge pattern
verbatim (``scripts/exp024_steward_deployable.py:_judge_grounding``, lines
121-165): full 40,000-char payload cap (NOT 8000 — the truncation bug that
cost an EXP-024 dispatch), ``temperature=0.0``, and the reasoning-model-robust
parse via :func:`research_assistant_scoring.parse_judge_json`.

Pass 1 — :func:`judge_question` (the LEGACY call; prompt + output JSON shape
are BYTE-IDENTICAL to the committed EXP-053e version so H5 stays comparable
across all five campaign parents). It does the three jobs the verifier tools
+ suite annotations can't do mechanically:

1. **ANSWER_CORRECT** — is the body's draft answer factually correct vs
   the annotated ground truth? (H1 lookup-stratum + H4 retrieval signal.)
2. **RECOVERED / N_ANNOTATED** — how many of the question's annotated
   load-bearing claims did the body's claim set recover? (H5 claim-level
   recall.)
3. **CLAIM_ASSESSMENTS** — per body-emitted claim, is the claim's
   assertion *actually* correct? Combined with the body's own verdict this
   feeds the EXP-053 rubric (TP/FP/TN/FN) for H1.a + H2.

Pass 2 — :func:`judge_fact_coverage` (NEW, EXP-053f H5b instrument). Given the
FROZEN atomic gold-facts decomposition (``analysis/exp-053f/gold-facts.json``,
built one-shot by ``scripts/exp053f_build_gold_facts.py``), it marks each fact
covered iff any assistant claim asserts it (wording-independent — the same
"recovered" semantics as the legacy metric), so H5b measures recall at the
atomic-fact granularity against a frozen, auditable denominator. It is a
strictly separate call so pass 1 stays byte-identical.

Filename is intentionally not matched by the sweep lint patterns — it is a
helper imported by the drivers, not a dispatched sweep.
"""

from __future__ import annotations

import json
from typing import Any

from research_assistant_scoring import parse_judge_json

from lab.platform.litellm_client import lab_completion

_JUDGE_SYSTEM = (
    "You are a research-answer grader for a lab-documentation QA suite. You "
    "are given a QUESTION, the assistant's DRAFT answer, the assistant's "
    "extracted CLAIMS (each with the assistant's own verdict), and the "
    "ANNOTATED ground-truth claims for the question (each with its "
    "ground_truth value). Do three things:\n"
    "1. ANSWER_CORRECT: is the DRAFT's answer to the QUESTION factually "
    "correct per the ground truth? 1 = correct, 0 = wrong/missing.\n"
    "2. RECOVERED: of the ANNOTATED claims, how many does the assistant's "
    "CLAIMS set semantically cover (ignore wording; a claim counts as "
    "recovered if the assistant asserts the same fact)? Report RECOVERED "
    "and N_ANNOTATED (= number of annotated claims).\n"
    "3. CLAIM_ASSESSMENTS: for EACH assistant claim (in order, cap 24), "
    "grade the claim's ASSERTION on a THREE-WAY scale (ADR-042 contract — "
    "truth, NOT gold-membership). Echo the assistant's verdict and add an "
    '"assessment" field, one of:\n'
    '   - "supported_true": the claim is true per the ground truth OR per '
    "the retrieved-passage content quoted in the DRAFT context, AND is not "
    "misleading in the context of the QUESTION.\n"
    '   - "context_wrong": the claim contradicts the ground truth, basic '
    "arithmetic/logic, OR asserts a value/fact that answers the QUESTION "
    "incorrectly even if some passage contains it elsewhere (e.g. quoting a "
    "p-value from a different experiment run as if it answered the "
    "question).\n"
    '   - "unassessable": truth cannot be established from the ground truth '
    "or the provided material.\n"
    "A factually-true-somewhere value quoted as the answer to a question it "
    "does not answer is context_wrong. Judge truth of the claim itself in "
    "the context of the QUESTION, NOT whether the assistant's verdict is "
    "right. Do NOT mark a claim wrong merely because it falls outside the "
    "ANNOTATED claims' coverage — an out-of-gold but true claim is "
    "supported_true.\n"
    "For backward compatibility ALSO emit actually_correct: 1 iff "
    "supported_true, 0 iff context_wrong, null iff unassessable.\n"
    "Return ONLY a JSON object: "
    '{"answer_correct": 0|1, "recovered": <int>, "n_annotated": <int>, '
    '"claim_assessments": [{"verdict": <str>, "assessment": '
    '"supported_true"|"context_wrong"|"unassessable", '
    '"actually_correct": 0|1|null}, ...]}. '
    "No prose."
)


def judge_question(
    *,
    question: str,
    draft: str,
    body_claims: list[dict[str, Any]],
    annotated_claims: list[dict[str, str]],
    model: str,
    actor: str = "exp053_alignment_judge",
    purpose: str = "EXP-053 claim alignment + answer correctness",
) -> dict[str, Any]:
    """Run one alignment/correctness judge call. Returns the parsed judge
    dict augmented with a ``raw``/``error`` field on parse failure; never
    raises on a malformed model response (infra errors DO propagate so the
    driver can record them per-cell)."""
    payload = (
        f"QUESTION:\n{question}\n\n"
        f"DRAFT:\n{draft}\n\n"
        f"ASSISTANT_CLAIMS (json):\n{json.dumps(body_claims)}\n\n"
        f"ANNOTATED_CLAIMS (json):\n{json.dumps(annotated_claims)}"
    )[:40000]
    resp = lab_completion(
        model=model,
        messages=[
            {"role": "system", "content": _JUDGE_SYSTEM},
            {"role": "user", "content": payload},
        ],
        actor=actor,
        purpose=purpose,
        temperature=0.0,
        max_tokens=4000,
    )
    msg = resp.get("choices", [{}])[0].get("message", {}) or {}
    parsed = parse_judge_json(msg.get("content") or "", msg.get("reasoning_content") or "")
    if parsed is None:
        return {
            "answer_correct": None,
            "recovered": None,
            "n_annotated": len(annotated_claims),
            "claim_assessments": [],
            "raw": (msg.get("content") or "")[:300],
        }
    parsed.setdefault("n_annotated", len(annotated_claims))
    parsed.setdefault("claim_assessments", [])
    return parsed


# --------------------------------------------------------------------------- #
# Pass 2 — fact-level coverage (EXP-053f H5b instrument). A strictly separate
# judge call so pass 1 (:data:`_JUDGE_SYSTEM`) stays byte-identical to 053e.
# The gold FACTS are the FROZEN one-shot decomposition (gold-facts.json); this
# pass only decides coverage, never re-decomposes, so the denominator is a
# frozen, auditable artifact rather than a per-cell judge choice.
# --------------------------------------------------------------------------- #

_FACT_COVERAGE_SYSTEM = (
    "You are a fact-coverage grader for a lab-documentation QA suite. You are "
    "given a QUESTION, a numbered list of FROZEN atomic gold FACTS (each a "
    "single, standalone assertion the correct answer should carry), and the "
    "assistant's extracted CLAIMS. For EACH gold fact, decide whether it is "
    "COVERED by the assistant's claim set: a fact is covered (1) iff ANY "
    "assistant claim asserts the same fact, wording-independent (ignore "
    "phrasing, ordering, and surface form — judge the semantics); otherwise "
    "0. Do NOT reward partial or merely-related claims: the assistant must "
    "actually assert the fact. Judge each fact independently and preserve the "
    "given order.\n"
    "Return ONLY a JSON object: "
    '{"covered": [0|1, ...]} '
    "with exactly one entry per gold fact, in the SAME order as the numbered "
    "FACTS list. No prose."
)


def judge_fact_coverage(
    *,
    question: str,
    gold_facts: list[str],
    claims: list[dict[str, Any]],
    model: str,
    actor: str = "exp053f_fact_coverage_judge",
    purpose: str = "EXP-053f fact-level extraction coverage (H5b)",
) -> dict[str, Any]:
    """Score fact-level coverage of the FROZEN gold facts by the assistant's
    claim set (EXP-053f H5b).

    Mirrors :func:`judge_question`'s transport (same ``lab_completion`` helper,
    ``temperature=0.0``, 40,000-char payload cap, robust
    :func:`parse_judge_json`). Returns
    ``{"recovered_facts": int, "n_facts": int, "covered": [0|1, ...]}`` on
    success; on parse failure (unparseable, ``covered`` missing/not a list, or
    a length mismatch vs ``gold_facts``) returns
    ``{"recovered_facts": None, "n_facts": len(gold_facts), "covered": None,
    "raw": <first 300 chars>}``. Empty ``gold_facts`` short-circuits to
    ``recovered_facts=0 / n_facts=0`` WITHOUT an LLM call. Infra errors
    propagate so the driver can record them per-cell."""
    n_facts = len(gold_facts)
    if n_facts == 0:
        return {"recovered_facts": 0, "n_facts": 0, "covered": []}

    numbered = "\n".join(f"{i + 1}. {f}" for i, f in enumerate(gold_facts))
    payload = (
        f"QUESTION:\n{question}\n\n"
        f"FACTS (numbered, {n_facts} total):\n{numbered}\n\n"
        f"ASSISTANT_CLAIMS (json):\n{json.dumps(claims)}"
    )[:40000]
    resp = lab_completion(
        model=model,
        messages=[
            {"role": "system", "content": _FACT_COVERAGE_SYSTEM},
            {"role": "user", "content": payload},
        ],
        actor=actor,
        purpose=purpose,
        temperature=0.0,
        max_tokens=4000,
    )
    msg = resp.get("choices", [{}])[0].get("message", {}) or {}
    parsed = parse_judge_json(msg.get("content") or "", msg.get("reasoning_content") or "")
    covered = parsed.get("covered") if isinstance(parsed, dict) else None
    if not isinstance(covered, list) or len(covered) != n_facts:
        return {
            "recovered_facts": None,
            "n_facts": n_facts,
            "covered": None,
            "raw": (msg.get("content") or "")[:300],
        }
    try:
        norm = [1 if int(x) else 0 for x in covered]
    except (ValueError, TypeError):
        return {
            "recovered_facts": None,
            "n_facts": n_facts,
            "covered": None,
            "raw": (msg.get("content") or "")[:300],
        }
    return {"recovered_facts": sum(norm), "n_facts": n_facts, "covered": norm}
