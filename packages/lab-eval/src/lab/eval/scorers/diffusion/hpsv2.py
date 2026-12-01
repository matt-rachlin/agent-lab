"""HPSv2 — Human Preference Score v2 (preference axis).

OpenCLIP ViT-H/14 fine-tuned on 798k debiased human choices; the widely-reported
standard preference number. Weights: ``xswu/HPSv2`` (cached at
``~/.cache/huggingface-diffusion``); the ViT-H/14 backbone is the laion
``CLIP-ViT-H-14-laion2B`` in the legacy cache.

Runtime path: the official ``hpsv2`` pip package if importable (it wraps the
open_clip backbone + the ``HPS_v2.1_compressed.pt`` checkpoint); the class flags
clearly when that package is absent so ``.venv-diffusion`` bootstrap can add it.
The value is a human-preference reward (higher is better).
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

_HPS_REPO = "xswu/HPSv2"


@register_scorer
class HPSv2Scorer(PerImageScorer):
    """HPSv2 preference reward via the ``hpsv2`` package (lazy import)."""

    metric = "hpsv2"
    version = "2.1"
    axis = MetricAxis.PREFERENCE
    weights_repo = _HPS_REPO
    hf_cache = "huggingface-diffusion"
    pip_head = "hpsv2"  # official scoring package; flagged if absent
    requires_gpu = True
    cpu_ok = False

    def load(self) -> None:
        if self.loaded:
            return
        try:
            import hpsv2  # type: ignore[import-not-found]  # pyright: ignore[reportMissingImports]
        except ImportError as exc:  # pragma: no cover - env-dependent
            raise ImportError(
                "HPSv2 needs the `hpsv2` package (pip_head='hpsv2'); install it into "
                ".venv-diffusion. Weights live at ~/.cache/huggingface-diffusion "
                "(xswu/HPSv2)."
            ) from exc
        self._model = hpsv2

    def score(self, image: ImageInput, prompt: str) -> ImageScore:
        self.ensure_loaded()
        pil = load_image(image)
        # hpsv2.score wants a path or PIL image; pass a temp PNG for stability.
        with tempfile.NamedTemporaryFile(suffix=".png") as tmp:
            pil.save(tmp.name)
            raw: Any = self._model.score(tmp.name, prompt, hps_version="v2.1")
        value = float(raw[0]) if isinstance(raw, (list, tuple)) else float(raw)
        return ImageScore(
            metric=self.metric,
            version=self.version,
            axis=self.axis,
            value=value,
            extra={"hps_version": "v2.1"},
        )


__all__ = ["HPSv2Scorer"]
