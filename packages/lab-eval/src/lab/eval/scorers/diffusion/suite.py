"""The two-axis scorer-suite contract (survey ``evaluation.md`` "two-axis rule").

Prompt-following ≠ preference. Optimising an alignment metric (VQAScore/GenEval)
degrades a preference metric (HPSv2/PickScore/ImageReward) and vice-versa — a
single scalar is reward-hackable. So **any diffusion eval run must report at
least one alignment metric AND at least one preference metric.**

That rule is encoded here as a *validating class*, not a convention or a comment:
constructing a :class:`TwoAxisSuite` that lacks either axis raises
:class:`TwoAxisViolation`. A sweep driver builds its suite through this class, so
a preference-only (or alignment-only) configuration cannot reach the GPU.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from lab.eval.scorers.diffusion.base import (
    BaseScorer,
    DistributionalScorer,
    ImageInput,
    ImageScore,
    MetricAxis,
    PerImageScorer,
    get_scorer,
)


class TwoAxisViolation(ValueError):
    """Raised when a scorer suite fails the alignment+preference contract."""


@dataclass(frozen=True)
class TwoAxisSuite:
    """A validated bundle of scorers that satisfies the two-axis rule.

    Construct via :meth:`from_metrics` (by metric name) or directly with scorer
    instances. Validation runs in ``__post_init__``: the suite must carry ≥1
    ``ALIGNMENT`` scorer and ≥1 ``PREFERENCE`` scorer, else
    :class:`TwoAxisViolation`. ``DISTRIBUTIONAL`` scorers (CMMD) are allowed and
    encouraged but never *satisfy* either required axis on their own.
    """

    scorers: tuple[BaseScorer, ...]

    def __post_init__(self) -> None:
        if not self.scorers:
            raise TwoAxisViolation("a scorer suite must contain at least one scorer")
        axes = {s.axis for s in self.scorers}
        missing: list[str] = []
        if MetricAxis.ALIGNMENT not in axes:
            missing.append("alignment (e.g. vqascore)")
        if MetricAxis.PREFERENCE not in axes:
            missing.append("preference (e.g. hpsv2 / pickscore / imagereward)")
        if missing:
            have = sorted(s.metric for s in self.scorers)
            raise TwoAxisViolation(
                "two-axis rule violated: a diffusion eval must report ≥1 alignment "
                "AND ≥1 preference metric. Missing: " + "; ".join(missing) + f". Suite has: {have}."
            )

    @classmethod
    def from_metrics(cls, metrics: Sequence[str], **scorer_kwargs: Any) -> TwoAxisSuite:
        """Build a suite from registered metric names (validated on construction)."""
        return cls(tuple(get_scorer(m, **scorer_kwargs) for m in metrics))

    @property
    def alignment_scorers(self) -> list[PerImageScorer]:
        return [
            s
            for s in self.scorers
            if s.axis is MetricAxis.ALIGNMENT and isinstance(s, PerImageScorer)
        ]

    @property
    def preference_scorers(self) -> list[PerImageScorer]:
        return [
            s
            for s in self.scorers
            if s.axis is MetricAxis.PREFERENCE and isinstance(s, PerImageScorer)
        ]

    @property
    def distributional_scorers(self) -> list[DistributionalScorer]:
        return [s for s in self.scorers if isinstance(s, DistributionalScorer)]

    @property
    def metrics(self) -> list[str]:
        return [s.metric for s in self.scorers]

    def score_image(self, image: ImageInput, prompt: str) -> list[ImageScore]:
        """Run every per-image scorer in the suite over one ``(image, prompt)``.

        Distributional scorers are skipped here — they need two *sets* and are
        driven via :attr:`distributional_scorers` / ``score_sets`` at the
        run-aggregation level, not per image.
        """
        results: list[ImageScore] = []
        for scorer in self.scorers:
            if isinstance(scorer, PerImageScorer):
                results.append(scorer.score(image, prompt))
        return results


__all__ = ["TwoAxisSuite", "TwoAxisViolation"]
