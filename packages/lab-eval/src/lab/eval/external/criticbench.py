"""criticbench: synthetic critic-quality scorer for EXP-040.

A "meta" evaluator that scores a verifier as a binary critic: given
``(problem, candidate_answer)`` and a ground-truth ``has_flaw`` label, the
verifier must EITHER flag the answer as flawed (positive verdict) OR accept
it as valid (negative verdict). This module computes precision, recall, F1
plus paired-bootstrap CIs over a suite of such pairs.

Used by EXP-040 (verifier-critic-quality battery) to ground v4's claim
that the surface-fix + min-output gate raise critique precision >=10pp
over v3 without dropping recall >=5pp on a held-out CriticBench-aligned
suite.

This is the *binary-verdict* variant the dispatch asked for, NOT the
per-span triple-matching variant in the EXP-040 pre-reg's §"Metrics".
The binary variant is what scripts/exp040_critic_battery.py drives;
per-span triple scoring is a Phase-3 follow-up out of scope here.

API surface:

  * ``score_verifier(verdict, has_flaw) -> dict`` — per-pair scoring;
    extracts ``flagged: bool`` from the verdict string and emits the
    confusion-matrix cell contribution.
  * ``aggregate(rows) -> CriticBenchResult`` — suite-level metrics:
    precision/recall/F1 plus 95% paired-bootstrap CIs on precision and
    recall.
  * ``CriticBenchResult`` — Pydantic model; the structured return.
  * ``criticbench`` — registered as
    ``@evaluator(name="criticbench", version="1.0", category="meta")``
    so it appears in ``lab eval ls`` / framework registry. The decorated
    function is a thin stub that ``EvalResult.skip``s the single-(run,
    task) entry path; meta evaluators are exercised via ``aggregate``.

Verdict parsing (``score_verifier``):

A verifier "verdict" is a free-text string. ``score_verifier`` extracts a
binary "flagged" decision from it using a small, deterministic lexical
match against canonical flagging tokens. The match is intentionally
conservative — if no token matches we default to FLAGGED=False (i.e.
"accept"), which is the safer default for precision-oriented scoring
(an empty/ambiguous verdict is treated as "no critique").
"""

from __future__ import annotations

import random
import re
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, Field

from lab.eval.framework import EvalResult, RunRow, TaskRow, evaluator

# ---------------------------------------------------------------------------
# Paired-bootstrap config — pinned per EXP-040 pre-reg + ADR-004.
# ---------------------------------------------------------------------------

_BOOTSTRAP_ITERATIONS = 10_000
_BOOTSTRAP_SEED = 20260618

# Tokens that signal the verifier is FLAGGING the candidate answer as
# flawed. Match is case-insensitive, whole-word (so "flag" matches but
# "flagrantly" does not). The list is conservative and explicit; see
# the module docstring for the parsing contract.
_FLAG_TOKENS: tuple[str, ...] = (
    "flagged",
    "flag",
    "flaw",
    "flawed",
    "incorrect",
    "wrong",
    "inaccurate",
    "off-topic",
    "off_topic",
    "contradicts",
    "contradiction",
    "unsupported",
    "rejected",
    "reject",
    "invalid",
)

_FLAG_RE = re.compile(
    r"(?<![A-Za-z])(" + "|".join(re.escape(t) for t in _FLAG_TOKENS) + r")(?![A-Za-z])",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Public Pydantic shapes.
# ---------------------------------------------------------------------------


class CriticBenchResult(BaseModel):
    """Suite-level critic-quality scoring output."""

    precision: float = Field(..., description="True flags / total flags.")
    precision_ci: tuple[float, float] = Field(
        ..., description="95% paired-bootstrap CI on precision (lower, upper)."
    )
    recall: float = Field(..., description="True flags / total true flaws.")
    recall_ci: tuple[float, float] = Field(
        ..., description="95% paired-bootstrap CI on recall (lower, upper)."
    )
    f1: float = Field(..., description="Harmonic mean of precision and recall.")
    n_total: int = Field(..., description="Total pairs scored.")
    n_flagged: int = Field(..., description="Total pairs the verifier flagged.")


# ---------------------------------------------------------------------------
# Per-pair scorer.
# ---------------------------------------------------------------------------


def score_verifier(verdict: str, has_flaw: bool) -> dict[str, Any]:
    """Extract verifier verdict + emit per-pair confusion-matrix cell.

    Returns a dict with:
      * ``flagged`` (bool) — did the verifier flag the answer as flawed?
      * ``has_flaw`` (bool) — ground-truth label (echoed for aggregate()).
      * ``true_positive`` (bool) — verifier flagged AND has_flaw.
      * ``false_positive`` (bool) — verifier flagged AND NOT has_flaw.
      * ``true_negative`` (bool) — verifier accepted AND NOT has_flaw.
      * ``false_negative`` (bool) — verifier accepted AND has_flaw.

    The four booleans are mutually exclusive and exactly one is True.
    Parsing contract: see module docstring (conservative; defaults to
    "accept" on ambiguous verdicts).
    """
    flagged = bool(_FLAG_RE.search(verdict or ""))
    return {
        "flagged": flagged,
        "has_flaw": bool(has_flaw),
        "true_positive": flagged and has_flaw,
        "false_positive": flagged and not has_flaw,
        "true_negative": (not flagged) and (not has_flaw),
        "false_negative": (not flagged) and has_flaw,
    }


# ---------------------------------------------------------------------------
# Suite-level aggregator.
# ---------------------------------------------------------------------------


def _safe_div(num: float, den: float) -> float:
    return num / den if den > 0 else 0.0


def _bootstrap_ci_indicator(
    indicators: Sequence[int],
    denom_indicators: Sequence[int],
    *,
    iterations: int = _BOOTSTRAP_ITERATIONS,
    seed: int = _BOOTSTRAP_SEED,
    alpha: float = 0.05,
) -> tuple[float, float]:
    """Paired bootstrap on ``sum(num_indicators) / sum(denom_indicators)``.

    ``indicators[i]`` is the numerator contribution of pair i (1 if it's a
    "match" for the metric, 0 otherwise). ``denom_indicators[i]`` is the
    denominator contribution (1 if pair i counts toward the denominator, 0
    otherwise). Used for precision (denom = "verifier flagged") and recall
    (denom = "has_flaw").
    """
    n = len(indicators)
    if n == 0 or n != len(denom_indicators):
        return 0.0, 0.0
    rng = random.Random(seed)  # noqa: S311 — pseudo-random is correct for bootstrap
    samples: list[float] = []
    for _ in range(iterations):
        num = 0
        den = 0
        for _ in range(n):
            j = rng.randrange(n)
            num += indicators[j]
            den += denom_indicators[j]
        samples.append(_safe_div(num, den))
    samples.sort()
    lo_idx = max(0, int((alpha / 2) * iterations) - 1)
    hi_idx = min(iterations - 1, int((1 - alpha / 2) * iterations) - 1)
    return samples[lo_idx], samples[hi_idx]


def aggregate(rows: Sequence[dict[str, Any]]) -> CriticBenchResult:
    """Compute suite-level precision/recall/F1 + bootstrap CIs.

    Each entry of ``rows`` is a per-pair dict from :func:`score_verifier`.
    """
    n = len(rows)
    if n == 0:
        return CriticBenchResult(
            precision=0.0,
            precision_ci=(0.0, 0.0),
            recall=0.0,
            recall_ci=(0.0, 0.0),
            f1=0.0,
            n_total=0,
            n_flagged=0,
        )

    tp_ind = [1 if r["true_positive"] else 0 for r in rows]
    flagged_ind = [1 if r["flagged"] else 0 for r in rows]
    has_flaw_ind = [1 if r["has_flaw"] else 0 for r in rows]

    n_tp = sum(tp_ind)
    n_flagged = sum(flagged_ind)
    n_has_flaw = sum(has_flaw_ind)

    precision = _safe_div(n_tp, n_flagged)
    recall = _safe_div(n_tp, n_has_flaw)
    f1 = _safe_div(2 * precision * recall, precision + recall) if (precision + recall) > 0 else 0.0

    precision_ci = _bootstrap_ci_indicator(tp_ind, flagged_ind)
    recall_ci = _bootstrap_ci_indicator(tp_ind, has_flaw_ind)

    return CriticBenchResult(
        precision=precision,
        precision_ci=precision_ci,
        recall=recall,
        recall_ci=recall_ci,
        f1=f1,
        n_total=n,
        n_flagged=n_flagged,
    )


# ---------------------------------------------------------------------------
# Framework registration (meta evaluator — exercised via aggregate()).
# ---------------------------------------------------------------------------


@evaluator(
    name="criticbench",
    version="1.0",
    description=(
        "Critic-quality scorer for EXP-040. Binary-verdict precision/recall/"
        "F1 with paired-bootstrap CIs on the criticbench-stub-v0.1 suite "
        "(or any (problem, candidate_answer, has_flaw) pairs)."
    ),
    threshold=0.0,
    category="meta",
)
def criticbench(run: RunRow, task: TaskRow) -> EvalResult:
    """Per-(run, task) entry path is a skip; aggregate via :func:`aggregate`."""
    return EvalResult.skip(
        "criticbench is a meta evaluator; call aggregate(rows) over a full "
        "suite. The single-(run, task) entry path is intentionally a skip."
    )
