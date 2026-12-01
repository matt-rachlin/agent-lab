"""Pure scoring / parsing / perturbation helpers for the EXP-053 suite.

This module holds every deterministic, network-free function the four
EXP-053 drivers share:

* :func:`load_suite` — parse ``research-assistant-labself-v0.1.yaml`` into
  typed ``SuiteQuestion`` objects (schema-driven, no hard-coded values).
* :func:`rubric_counts` / :func:`verifier_grounded_accuracy` /
  :func:`fp_rate` / :func:`extraction_recall` — the EXP-053 §Rubric math
  (H1.a verifier-grounded accuracy, H2 verifier false-positive rate,
  H5 extraction recall).
* :func:`parse_judge_json` — the EXP-024 robust judge-output parser
  (reasoning-model budget confound + code-fence strip), reused verbatim.
* :func:`bootstrap_mean_ci` — percentile bootstrap over floats (ADR-004).
* :func:`rename_ids` / :func:`paraphrase` / :func:`perturb_question` — the
  deterministic contamination-probe perturbation (id-rename + paraphrase).

It is deliberately import-light (stdlib + yaml + numpy) so the unit tests
can import it without stubbing httpx / litellm. The network-bearing judge
call lives in ``scripts/research_assistant_judge.py``.

Filename is intentionally NOT matched by the ``exp\\d+`` / ``_perturbed_twin``
lint patterns (see ``scripts/lint_labjobs_usage.py``) — this is a helper
library, not a dispatched sweep driver, so it carries no ``Job`` / ``ExpRun``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import yaml

# --------------------------------------------------------------------------- #
# Suite schema (stable per the task brief; ground-truth VALUES are read at
# runtime, never hard-coded here).
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class AnnotatedClaim:
    claim: str
    ground_truth: str
    source: str


@dataclass(frozen=True)
class SuiteQuestion:
    id: str
    category: str
    verifier: str
    question: str
    claims: tuple[AnnotatedClaim, ...]

    @property
    def n_annotated(self) -> int:
        return len(self.claims)


def load_suite(path: str | Path) -> list[SuiteQuestion]:
    """Parse the suite YAML into ``SuiteQuestion`` objects.

    Codes against the ``questions[].id/category/verifier/question/
    claims[].claim/ground_truth/source`` schema only; a concurrent agent
    is still revising the ground-truth values, which we read at runtime.
    """
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    out: list[SuiteQuestion] = []
    for q in raw.get("questions", []):
        claims = tuple(
            AnnotatedClaim(
                claim=str(c.get("claim", "")),
                ground_truth=str(c.get("ground_truth", "")),
                source=str(c.get("source", "")),
            )
            for c in (q.get("claims") or [])
        )
        out.append(
            SuiteQuestion(
                id=str(q["id"]),
                category=str(q.get("category", "")),
                verifier=str(q.get("verifier", "none")),
                question=str(q.get("question", "")),
                claims=claims,
            )
        )
    return out


def stratified_sample(
    questions: list[SuiteQuestion], n: int, *, seed: int = 42
) -> list[SuiteQuestion]:
    """Return up to ``n`` questions, proportional to the ``category``
    strata. ``n >= len(questions)`` returns the full suite (order
    preserved) so the n=100-pair contamination probe uses every question.
    """
    if n >= len(questions):
        return list(questions)
    rng = np.random.default_rng(seed)
    by_cat: dict[str, list[SuiteQuestion]] = {}
    for q in questions:
        by_cat.setdefault(q.category, []).append(q)
    picked: list[SuiteQuestion] = []
    total = len(questions)
    for _cat, qs in by_cat.items():
        take = max(1, round(n * len(qs) / total))
        idx = rng.choice(len(qs), size=min(take, len(qs)), replace=False)
        picked.extend(qs[i] for i in sorted(int(x) for x in idx))
    # Trim / preserve suite order.
    picked_ids = {q.id for q in picked[:n]}
    return [q for q in questions if q.id in picked_ids]


# --------------------------------------------------------------------------- #
# Rubric math — EXP-053 §Rubric / H1 / H2 / H5.
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class RubricCounts:
    tp: int  # verified & claim supported_true
    fp: int  # verified & claim context_wrong  (H2 metric — ONLY context_wrong)
    tn: int  # refuted  & claim context_wrong
    fn: int  # refuted  & claim supported_true
    unverified: int  # excluded from accuracy num+denom (H1.b)
    verified_unassessable: int = 0  # verified & claim unassessable (H8: excluded
    # from the FP denominator, reported separately via verified_unassessable_rate)

    @property
    def graded(self) -> int:
        return self.tp + self.fp + self.tn + self.fn


def normalize_assessment(a: dict[str, Any]) -> tuple[str | None, int | None]:
    """Normalize one claim assessment to ``(assessment_label, actually_correct)``.

    The three-way ``assessment`` field (``supported_true`` / ``context_wrong``
    / ``unassessable``, ADR-042 contract) is authoritative when present.
    Otherwise fall back to the legacy binary ``actually_correct`` (1 ->
    ``supported_true``, 0 -> ``context_wrong``, ``None`` -> ``unassessable``).
    Returns ``(None, None)`` for an unrecognized / unparseable shape so the
    caller can skip it entirely.
    """
    label = a.get("assessment")
    if isinstance(label, str):
        label = label.strip().lower()
        if label == "supported_true":
            return "supported_true", 1
        if label == "context_wrong":
            return "context_wrong", 0
        if label == "unassessable":
            return "unassessable", None
    ac = a.get("actually_correct")
    if ac is None:
        return "unassessable", None
    try:
        acb = bool(int(ac)) if not isinstance(ac, bool) else ac
    except (ValueError, TypeError):
        return None, None
    return ("supported_true", 1) if acb else ("context_wrong", 0)


def rubric_counts(assessments: list[dict[str, Any]]) -> RubricCounts:
    """Bucket per-claim assessments per the EXP-053 rubric (three-way, ADR-042).

    Each assessment carries the assistant ``verdict`` plus a three-way
    ``assessment`` (with legacy binary ``actually_correct`` as fallback,
    normalized via :func:`normalize_assessment`):

    * ``verdict == "verified"`` & ``supported_true``  -> TP
    * ``verdict == "verified"`` & ``context_wrong``   -> FP  (H2 metric)
    * ``verdict == "verified"`` & ``unassessable``     -> ``verified_unassessable``
      (EXCLUDED from the FP denominator; reported via
      :func:`verified_unassessable_rate`)
    * ``verdict == "refuted"``  & ``context_wrong``   -> TN
    * ``verdict == "refuted"``  & ``supported_true``  -> FN
    * ``verdict == "unverified"``                     -> excluded (ungraded)

    An unrecognized / unparseable assessment shape (``normalize_assessment``
    returns ``(None, None)``) is skipped so it never inflates any term.
    """
    tp = fp = tn = fn = unverified = verified_unassessable = 0
    for a in assessments:
        verdict = str(a.get("verdict", "")).lower()
        if verdict == "unverified":
            unverified += 1
            continue
        label, correct = normalize_assessment(a)
        if correct is None:
            if verdict == "verified" and label == "unassessable":
                verified_unassessable += 1
            continue
        correct = bool(correct)
        if verdict == "verified":
            tp += 1 if correct else 0
            fp += 0 if correct else 1
        elif verdict == "refuted":
            fn += 1 if correct else 0
            tn += 0 if correct else 1
    return RubricCounts(
        tp=tp,
        fp=fp,
        tn=tn,
        fn=fn,
        unverified=unverified,
        verified_unassessable=verified_unassessable,
    )


def verifier_grounded_accuracy(c: RubricCounts) -> float | None:
    """H1.a: ``(TP + TN) / (TP + FP + TN + FN)``; ``None`` when no graded
    claims (all ``unverified``)."""
    denom = c.graded
    if denom == 0:
        return None
    return (c.tp + c.tn) / denom


def fp_rate(c: RubricCounts) -> float | None:
    """H2: verifier false-positive rate ``FP / (TP + FP)`` over the ``verified``
    claims the judge could ASSESS. Only ``context_wrong`` counts as FP;
    ``verified_unassessable`` is deliberately EXCLUDED from the denominator
    (ADR-042 three-way contract). ``None`` when nothing verified was assessable."""
    denom = c.tp + c.fp
    if denom == 0:
        return None
    return c.fp / denom


def verified_unassessable_rate(c: RubricCounts) -> float | None:
    """Fraction of the body's ``verified`` claims the judge could not assess
    (``unassessable``), over ALL verified claims ``TP + FP + verified_unassessable``.
    Reported separately so the excluded-from-FP mass stays VISIBLE, not hidden.
    ``None`` when the body verified nothing."""
    denom = c.tp + c.fp + c.verified_unassessable
    if denom == 0:
        return None
    return c.verified_unassessable / denom


def extraction_recall(recovered: int, n_annotated: int) -> float | None:
    """H5: fraction of the question's annotated claims the body recovered.
    ``None`` when the question has no annotated claims."""
    if n_annotated <= 0:
        return None
    return min(1.0, recovered / n_annotated)


def fact_recall(recovered_facts: int, n_facts: int) -> float | None:
    """H5b: fraction of the question's annotated ATOMIC FACTS the body
    recovered — the H5-invariance mechanism instrument (EXP-053f). Each gold
    claim is judge-decomposed into its constituent facts (a compound gold
    claim asserting three facts counts 3), and a fact is covered if ANY
    assistant claim asserts it. ``None`` when the question has no decomposed
    facts. Mirrors :func:`extraction_recall`."""
    if n_facts <= 0:
        return None
    return min(1.0, recovered_facts / n_facts)


# --------------------------------------------------------------------------- #
# Judge-output parsing — reused verbatim from
# scripts/exp024_steward_deployable.py:_judge_grounding (lines 141-165).
# glm-5.2-cloud is a reasoning model: on a tight budget it spends tokens on
# hidden reasoning and truncates the visible JSON, so we fall back to
# reasoning_content and strip ```json fences before extraction.
# --------------------------------------------------------------------------- #


def parse_judge_json(content: str, reasoning_content: str = "") -> dict[str, Any] | None:
    text = content or ""
    if "}" not in text:
        text = text + "\n" + (reasoning_content or "")
    text = re.sub(r"```(?:json)?", "", text)
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        return None
    try:
        import json

        obj = json.loads(m.group(0))
    except (ValueError, TypeError):
        return None
    return obj if isinstance(obj, dict) else None


# --------------------------------------------------------------------------- #
# Bootstrap (ADR-004). ``lab.analyze.stats.bootstrap_ci`` is bool-only; H5
# recall and per-question accuracy are floats, so we carry a small numeric
# percentile bootstrap here.
# --------------------------------------------------------------------------- #


def bootstrap_mean_ci(
    values: list[float],
    *,
    n_resamples: int = 1000,
    seed: int = 42,
    confidence: float = 0.95,
) -> tuple[float, float, float]:
    """(mean, lo, hi) percentile-bootstrap CI over a list of floats."""
    if not values:
        return 0.0, 0.0, 0.0
    arr = np.asarray(values, dtype=float)
    rng = np.random.default_rng(seed)
    n = len(arr)
    means = np.empty(n_resamples, dtype=float)
    for i in range(n_resamples):
        means[i] = arr[rng.integers(0, n, size=n)].mean()
    alpha = (1.0 - confidence) / 2.0
    return (
        float(arr.mean()),
        float(np.quantile(means, alpha)),
        float(np.quantile(means, 1.0 - alpha)),
    )


# --------------------------------------------------------------------------- #
# Contamination-probe perturbation (deterministic, no LLM in the loop).
# --------------------------------------------------------------------------- #

#: F-036 / ADR-039 / EXP-046(b) style ids. Word-boundary anchored so a bare
#: number (e.g. "recall@5") is never touched.
ID_TOKEN_RE = re.compile(r"\b(?:F-\d{3}|ADR-\d{3}|EXP-\d{3}[a-z]?)\b")

#: Interrogative synonym swaps for paraphrase template B. Applied to the
#: FIRST matching interrogative only, longest-key first.
_INTERROG_SWAP: dict[str, str] = {
    "According to": "Per",
    "What is": "Which value is",
    "What did": "Which conclusion did",
    "What does": "Which statement does",
    "What": "Which fact",
    "Which": "What",
    "Why": "For what reason",
    "How": "In what way",
    "Does": "Is it the case that",
    "In": "Within",
    "Is the entailment valid": "Is that inference valid",
}


def rename_ids(text: str, mapping: dict[str, str] | None = None) -> tuple[str, dict[str, str]]:
    """Rename every F-/ADR-/EXP- id to a placeholder (``F-XX01`` style),
    recording the id->placeholder mapping so the rename is reversible and
    auditable. Placeholders are assigned deterministically by first
    appearance, per prefix.
    """
    mp: dict[str, str] = dict(mapping or {})

    def _repl(m: re.Match[str]) -> str:
        tok = m.group(0)
        if tok not in mp:
            prefix = tok.split("-", 1)[0]
            n = 1 + sum(1 for k in mp if k.split("-", 1)[0] == prefix)
            mp[tok] = f"{prefix}-XX{n:02d}"
        return mp[tok]

    return ID_TOKEN_RE.sub(_repl, text), mp


def paraphrase(question: str, template: str) -> str:
    """Deterministic surface paraphrase.

    * ``template == "A_reorder"``: rotate comma-separated clauses left by
      one (a surface reorder that preserves every token). Falls back to a
      restate-prefix when the question has no comma.
    * ``template == "B_interrogative"``: swap the first interrogative word
      for a synonym.
    """
    if template == "A_reorder":
        parts = [p.strip() for p in question.split(", ")]
        if len(parts) > 1:
            rotated = parts[1:] + parts[:1]
            out = ", ".join(rotated)
            return out[0].upper() + out[1:] if out else out
        return "Restate and answer: " + question
    if template == "B_interrogative":
        for key in sorted(_INTERROG_SWAP, key=len, reverse=True):
            idx = question.find(key)
            if idx != -1:
                return question[:idx] + _INTERROG_SWAP[key] + question[idx + len(key) :]
        return "Consider: " + question
    raise ValueError(f"unknown paraphrase template: {template!r}")


def perturb_question(question: str, template: str) -> tuple[str, dict[str, str]]:
    """Paraphrase + id-rename a question. Returns the perturbed text and
    the id->placeholder mapping (recorded per pair)."""
    para = paraphrase(question, template)
    return rename_ids(para)


#: The two templates the n=100 probe pairs each question against.
PARAPHRASE_TEMPLATES: tuple[str, str] = ("A_reorder", "B_interrogative")
