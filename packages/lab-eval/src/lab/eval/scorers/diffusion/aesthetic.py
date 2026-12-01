"""Aesthetic Predictor v2.5 — SigLIP-backed aesthetic scalar (preference axis).

SigLIP SoViT-400M backbone + an MLP head, scoring 1-10 aesthetic quality across
broad domains incl. illustration (5.5+ ≈ "great"). Backbone
``google/siglip-so400m-patch14-384`` is cached at ``~/.cache/huggingface-diffusion``;
the MLP head ships in the ``aesthetic-predictor-v2-5`` pip package (import name
``aesthetic_predictor_v2_5``) — a **lazy import**, flagged clearly if not
installed so the ``.venv-diffusion`` bootstrap can add it.

This is a *no-reference* aesthetic score (no prompt needed); the ``prompt``
argument is accepted for interface uniformity and ignored.
"""

from __future__ import annotations

from typing import Any

from lab.eval.scorers.diffusion.base import (
    ImageInput,
    ImageScore,
    MetricAxis,
    PerImageScorer,
    load_image,
    register_scorer,
)

_SIGLIP_BACKBONE = "google/siglip-so400m-patch14-384"


@register_scorer
class AestheticV25Scorer(PerImageScorer):
    """Aesthetic Predictor v2.5 (SigLIP backbone + pip MLP head)."""

    metric = "aesthetic_v2_5"
    version = "2.5"
    axis = MetricAxis.PREFERENCE
    weights_repo = _SIGLIP_BACKBONE
    hf_cache = "huggingface-diffusion"
    pip_head = "aesthetic-predictor-v2-5"  # `import aesthetic_predictor_v2_5`
    requires_gpu = True
    cpu_ok = True  # SigLIP-400M runs on CPU if needed

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._preprocessor: Any = None

    def load(self) -> None:
        if self.loaded:
            return
        import torch  # optional [diffusion] extra

        try:
            from aesthetic_predictor_v2_5 import (  # type: ignore[import-not-found]  # pyright: ignore[reportMissingImports]
                convert_v2_5_from_siglip,
            )
        except ImportError as exc:  # pragma: no cover - env-dependent
            raise ImportError(
                "Aesthetic v2.5 needs the `aesthetic-predictor-v2-5` package "
                "(import name `aesthetic_predictor_v2_5`); install it into "
                ".venv-diffusion. SigLIP backbone is cached at "
                "~/.cache/huggingface-diffusion (google/siglip-so400m-patch14-384)."
            ) from exc

        self.device = self.device or ("cuda" if torch.cuda.is_available() else "cpu")
        bf16 = torch.bfloat16  # pyright: ignore[reportPrivateImportUsage]
        model, preprocessor = convert_v2_5_from_siglip(
            low_cpu_mem_usage=True, trust_remote_code=True
        )
        self._model = model.to(bf16).to(self.device).eval()
        self._preprocessor = preprocessor

    def score(self, image: ImageInput, prompt: str = "") -> ImageScore:
        self.ensure_loaded()
        import torch  # optional [diffusion] extra

        bf16 = torch.bfloat16  # pyright: ignore[reportPrivateImportUsage]
        pil = load_image(image)
        pixel_values = (
            self._preprocessor(images=pil, return_tensors="pt")
            .pixel_values.to(bf16)
            .to(self.device)
        )
        with torch.no_grad():
            value = float(self._model(pixel_values).logits.squeeze().float().cpu().item())
        return ImageScore(
            metric=self.metric,
            version=self.version,
            axis=self.axis,
            value=value,
            extra={"scale": "1-10", "no_reference": True},
        )


__all__ = ["AestheticV25Scorer"]
