"""lab.bodies.judge_ensemble — N-judge majority vote (F-015 mitigation).

F-015 (qwen-judging-qwen) measured FPR=0.250 when subject and judge share
family. The single-judge evaluator `llm_judge_quality` warns on self-
family but cannot avoid it without alternates. This body fixes that by
dispatching N different judges in parallel and majority-voting the
verdict.

Three-stage pipeline (linear, fanout in stage 1):
    [parallel_judges]  N concurrent judge calls (each on a different model)
        → [aggregate]   pure-logic majority vote + dissent + same-family warning
        → final verdict

The body emits a structured :class:`EnsembleVerdict` carrying:
- ``score`` — mean of judge scores (continuous)
- ``passed`` — True iff > 50% of judges scored above the rubric threshold
- ``unanimous`` — all judges agreed on the binary pass/fail
- ``dissent`` — per-judge breakdown for the operator's audit
- ``self_family_warnings`` — judges whose family matches the subject

Used directly via the API, or wired into a future evaluator that
replaces single-judge calls in EXP-029/EXP-030.

Tier per ADR-026: classified per judge_model. Judges are usually
tier-1 (cloud — that's where the F-015 alternates live), so the body
defaults to tier-1.
"""

from lab.bodies.judge_ensemble.ensemble_body import (
    EnsembleVerdict,
    judge_with_ensemble,
)

__all__ = ["EnsembleVerdict", "judge_with_ensemble"]
