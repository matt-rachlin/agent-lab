"""ImageReward — BLIP-based human-preference reward (preference axis).

Trained on 137k expert comparisons; best faithfulness of the CLIP-class rewards
(survey ``evaluation.md``). Weights: ``THUDM/ImageReward`` (cached at
``~/.cache/huggingface-diffusion``), loaded via the official ``image-reward``
pip package (imported as ``ImageReward``). Higher is better; the raw scale is
roughly centred on 0 (positive = preferred).
"""

from __future__ import annotations

import tempfile
from typing import Any

from lab.eval.scorers.diffusion.base import (
    ImageInput,
    ImageScore,
    MetricAxis,
    PerImageScorer,
    load_image,
    register_scorer,
)

_IR_REPO = "THUDM/ImageReward"


@register_scorer
class ImageRewardScorer(PerImageScorer):
    """ImageReward preference reward via the ``ImageReward`` package (lazy)."""

    metric = "imagereward"
    version = "1.0"
    axis = MetricAxis.PREFERENCE
    weights_repo = _IR_REPO
    hf_cache = "huggingface-diffusion"
    pip_head = "image-reward"  # `import ImageReward`
    requires_gpu = True
    cpu_ok = False

    def load(self) -> None:
        if self.loaded:
            return
        try:
            import ImageReward as RM  # type: ignore[import-not-found]  # pyright: ignore[reportMissingImports]
        except ImportError as exc:  # pragma: no cover - env-dependent
            raise ImportError(
                "ImageReward needs the `image-reward` package (import name "
                "`ImageReward`); install it into .venv-diffusion. Weights live at "
                "~/.cache/huggingface-diffusion (THUDM/ImageReward)."
            ) from exc
        self._model = RM.load("ImageReward-v1.0", device=self.device)

    def score(self, image: ImageInput, prompt: str) -> ImageScore:
        self.ensure_loaded()
        pil = load_image(image)
        with tempfile.NamedTemporaryFile(suffix=".png") as tmp:
            pil.save(tmp.name)
            raw: Any = self._model.score(prompt, tmp.name)
        return ImageScore(
            metric=self.metric,
            version=self.version,
            axis=self.axis,
            value=float(raw),
        )


__all__ = ["ImageRewardScorer"]
