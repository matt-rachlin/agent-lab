"""lab.bodies.iterated_debate — MAD-style multi-agent debate (Liang 2024).

Two- to three-round debate body: N debaters propose, critique each other,
then a judge picks the winner. Implements two anti-amplification controls
(F-015 / debate-amplification literature):

- **Cross-family enforcement** (`require_cross_family=True` by default):
  uses `lab.eval._judge_family` to refuse a panel where every debater
  belongs to the same family. Same-family panels tend to converge on
  shared priors rather than expose disagreement.
- **Disagreement-decay anti-pattern detector**: per-round
  ``disagreement_score`` (mean pairwise Jaccard distance over tokens)
  is logged. If the score monotonically decreases AND family overlap
  exceeds the threshold, the body emits a UserWarning that debate may
  be amplifying shared priors rather than improving the answer.

Optional `red_team_seat=True` swaps one debater for a red-team probe so
the final round always carries an adversarial voice.

Final adjudication is done by `judge_ensemble.judge_with_ensemble`
unless a single `judge_model` is named in `DebateConfig`. Tier per
ADR-026: union of debater + judge tiers.
"""

from lab.bodies.iterated_debate.body import (
    DebateConfig,
    DebateOutcome,
    DebateRound,
    DebaterResponse,
    iterated_debate,
)

__all__ = [
    "DebateConfig",
    "DebateOutcome",
    "DebateRound",
    "DebaterResponse",
    "iterated_debate",
]
