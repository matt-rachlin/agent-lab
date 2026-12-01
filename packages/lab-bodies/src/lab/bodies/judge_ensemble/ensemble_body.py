"""Judge-ensemble body — N parallel judges + majority-vote aggregate.

Direct mitigation for F-015 (single-family judge bias). The single-judge
`llm_judge_quality` evaluator's `warn_if_same_family` only warns; this
body refuses to act on a single judge that shares family with the
subject by dispatching N judges from different families and voting.

The aggregate stage is pure-logic — given the per-judge ``(score,
reasoning)`` tuples it computes mean score, majority-vote pass/fail,
unanimity flag, and a same-family dissent breakdown.

Caller wires the judge functions in: each `JudgeFn` takes a prompt and
returns ``(score, reasoning)``. Typically these are
:func:`lab.eval.judge.make_judge` instances bound to different model ids.
That keeps the body decoupled from any particular eval framework.
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field

from lab.bodies._model_family import model_family as _family

JudgeFn = Callable[[str], tuple[float, str | None]]


@dataclass
class JudgeOutcome:
    """One judge's verdict on a (prompt) pair."""

    judge_id: str
    score: float
    reasoning: str | None
    passed: bool
    same_family_warning: bool = False
    error: str | None = None


@dataclass
class EnsembleVerdict:
    """Output of `judge_with_ensemble`."""

    score: float  # mean of per-judge scores
    passed: bool  # majority of judges scored >= threshold
    unanimous: bool  # every judge agreed on the binary pass/fail
    n_judges: int
    n_pass: int
    n_fail: int
    n_errored: int
    # n_eff = count of distinct judge families (effective sample size for
    # bias-mitigation purposes per "Nine Judges, Two Effective Votes"
    # arXiv:2605.29800 — 9-judge cross-family panel collapses to n_eff ~ 2.2).
    n_eff: int = 1
    families: list[str] = field(default_factory=list)
    self_family_warnings: list[str] = field(default_factory=list)
    judges: list[JudgeOutcome] = field(default_factory=list)


def _aggregate(
    outcomes: list[JudgeOutcome],
    *,
    threshold: float,
    subject_model: str | None,
) -> EnsembleVerdict:
    """Pure-logic aggregator. Outcomes-in, verdict-out."""
    successful = [o for o in outcomes if o.error is None]
    n_errored = len(outcomes) - len(successful)
    if not successful:
        return EnsembleVerdict(
            score=0.0,
            passed=False,
            unanimous=False,
            n_judges=len(outcomes),
            n_pass=0,
            n_fail=0,
            n_errored=n_errored,
            judges=outcomes,
        )
    mean_score = sum(o.score for o in successful) / len(successful)
    pass_votes = [o for o in successful if o.passed]
    fail_votes = [o for o in successful if not o.passed]
    majority_pass = len(pass_votes) > len(fail_votes)
    unanimous = not pass_votes or not fail_votes
    self_family: list[str] = []
    if subject_model:
        s_family = _family(subject_model)
        if s_family:
            for o in successful:
                if _family(o.judge_id) == s_family:
                    o.same_family_warning = True
                    self_family.append(o.judge_id)
    _ = threshold  # kept for symmetry; per-judge threshold is in `o.passed`

    # Family diversity diagnostic. n_eff is the count of distinct judge
    # families among successful outcomes — a crude but useful proxy for
    # effective panel size (per "Nine Judges, Two Effective Votes"
    # arXiv:2605.29800). Unknown-family judges contribute as a single
    # "unknown" bucket so the metric stays interpretable.
    fam_set: list[str] = []
    for o in successful:
        fam = _family(o.judge_id) or "unknown"
        if fam not in fam_set:
            fam_set.append(fam)
    n_eff = len(fam_set)

    return EnsembleVerdict(
        score=mean_score,
        passed=majority_pass,
        unanimous=unanimous,
        n_judges=len(outcomes),
        n_pass=len(pass_votes),
        n_fail=len(fail_votes),
        n_errored=n_errored,
        n_eff=n_eff,
        families=fam_set,
        self_family_warnings=self_family,
        judges=outcomes,
    )


def _run_single_judge(
    *,
    judge_id: str,
    judge_fn: JudgeFn,
    prompt: str,
    threshold: float,
) -> JudgeOutcome:
    try:
        score, reasoning = judge_fn(prompt)
    except Exception as exc:
        return JudgeOutcome(
            judge_id=judge_id,
            score=0.0,
            reasoning=None,
            passed=False,
            error=f"{type(exc).__name__}: {exc}",
        )
    passed = score >= threshold
    return JudgeOutcome(
        judge_id=judge_id,
        score=float(score),
        reasoning=reasoning,
        passed=passed,
    )


def judge_with_ensemble(
    *,
    prompt: str,
    judges: dict[str, JudgeFn],
    threshold: float = 0.7,
    subject_model: str | None = None,
    max_workers: int = 3,
) -> EnsembleVerdict:
    """Run the same ``prompt`` past every (judge_id, judge_fn) in `judges`
    concurrently; return the aggregated :class:`EnsembleVerdict`.

    Args:
        prompt: the rubric-grading prompt (one judge prompt, replayed).
        judges: ``{judge_id: judge_fn}`` mapping. `judge_id` should be
            the model litellm id (e.g. ``"glm-5.1-cloud"``); used for
            family-classification and operator audit.
        threshold: per-judge pass threshold (default 0.7).
        subject_model: the model whose output is being judged; used to
            warn when a judge in the ensemble shares the subject's family.
        max_workers: thread pool size for the parallel judges.

    A single ensemble call's verdict is binding when:
        - n_judges >= 3, AND
        - n_pass + n_fail >= n_judges - 1 (≤1 errored), AND
        - self_family_warnings does not include every successful judge
          (i.e. at least one cross-family judge participated).

    The caller decides whether to re-run on a softer ensemble when these
    aren't met; the verdict struct surfaces all three signals.
    """
    outcomes: list[JudgeOutcome] = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = {
            pool.submit(
                _run_single_judge,
                judge_id=jid,
                judge_fn=jfn,
                prompt=prompt,
                threshold=threshold,
            ): jid
            for jid, jfn in judges.items()
        }
        for fut in as_completed(futs):
            outcomes.append(fut.result())
    # Stable order by judge_id for deterministic test assertions.
    outcomes.sort(key=lambda o: o.judge_id)
    return _aggregate(outcomes, threshold=threshold, subject_model=subject_model)


__all__ = ["EnsembleVerdict", "JudgeFn", "JudgeOutcome", "_aggregate", "judge_with_ensemble"]
