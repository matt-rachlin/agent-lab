"""Scorers — image/audio/video quality metrics for the generative domain.

Distinct from :mod:`lab.eval.framework` evaluators, which score ``(RunRow,
TaskRow)`` pairs pulled from Postgres. A *scorer* here operates on **rendered
media** (a PIL image / path / bytes, or two *sets* of images for a
distributional metric) plus the prompt, and is the measurement layer for the
diffusion campaign (plan §2.2 "Eval extensions", Phase 3).

The diffusion scorer suite lives under :mod:`lab.eval.scorers.diffusion`; import
it for the individual metric classes (``VQAScoreScorer``, ``HPSv2Scorer``, …),
the shared :class:`~lab.eval.scorers.diffusion.base.BaseScorer` contract, and the
:class:`~lab.eval.scorers.diffusion.suite.TwoAxisSuite` validating suite.

Nothing here imports torch/transformers/PIL at module load — every GPU-heavy
dependency is imported lazily inside ``load()`` / ``score()`` so the module is
safe to import in the torch-less gate venv.
"""

from __future__ import annotations

__all__: list[str] = []
