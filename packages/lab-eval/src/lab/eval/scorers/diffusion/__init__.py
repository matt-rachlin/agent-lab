"""Diffusion scorer suite — the Phase-3 measurement layer (plan §2.2).

Importing this package registers every scorer (the ``@register_scorer`` class
decorators run) so :func:`lab.eval.scorers.diffusion.base.list_scorers` and
:meth:`~lab.eval.scorers.diffusion.suite.TwoAxisSuite.from_metrics` see the full
set. All heavy deps are lazy — importing the package is torch-free.

Scorer inventory (metric → axis → runtime need):

| metric          | axis           | weights (HF)                         | pip head                   | CPU-ok |
|-----------------|----------------|--------------------------------------|----------------------------|--------|
| ``vqascore``    | alignment      | Qwen2.5-VL-3B (huggingface-diffusion)| —                          | no     |
| ``hpsv2``       | preference     | xswu/HPSv2 (huggingface-diffusion)   | hpsv2                      | no     |
| ``imagereward`` | preference     | THUDM/ImageReward (hf-diffusion)     | image-reward               | no     |
| ``pickscore``   | preference     | yuvalkirstain/PickScore_v1 (legacy)  | —                          | yes    |
| ``aesthetic_v2_5`` | preference  | siglip-so400m (hf-diffusion)         | aesthetic-predictor-v2-5   | yes    |
| ``cmmd``        | distributional | CLIP-L/14-336 (needs-download)       | —                          | no     |

The runtime venv is ``.venv-diffusion`` (never ``.venv``/``.venv-interp``).
"""

from __future__ import annotations

from lab.eval.scorers.diffusion.aesthetic import AestheticV25Scorer
from lab.eval.scorers.diffusion.base import (
    BaseScorer,
    DistributionalScorer,
    ImageInput,
    ImageScore,
    MetricAxis,
    PerImageScorer,
    get_scorer,
    get_scorer_class,
    list_scorers,
    load_image,
    register_scorer,
    scorer_inventory,
)
from lab.eval.scorers.diffusion.cmmd import CMMDScorer, clip_mmd
from lab.eval.scorers.diffusion.hpsv2 import HPSv2Scorer
from lab.eval.scorers.diffusion.imagereward import ImageRewardScorer
from lab.eval.scorers.diffusion.pickscore import PickScoreScorer
from lab.eval.scorers.diffusion.suite import TwoAxisSuite, TwoAxisViolation
from lab.eval.scorers.diffusion.vqascore import (
    VQASCORE_QUESTION,
    VQAScoreScorer,
    yes_probability,
)

__all__ = [
    "VQASCORE_QUESTION",
    "AestheticV25Scorer",
    "BaseScorer",
    "CMMDScorer",
    "DistributionalScorer",
    "HPSv2Scorer",
    "ImageInput",
    "ImageRewardScorer",
    "ImageScore",
    "MetricAxis",
    "PerImageScorer",
    "PickScoreScorer",
    "TwoAxisSuite",
    "TwoAxisViolation",
    "VQAScoreScorer",
    "clip_mmd",
    "get_scorer",
    "get_scorer_class",
    "list_scorers",
    "load_image",
    "register_scorer",
    "scorer_inventory",
    "yes_probability",
]
