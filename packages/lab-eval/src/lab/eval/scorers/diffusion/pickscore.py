"""PickScore — CLIP-H preference model trained on 1M Pick-a-Pic prefs.

Preference axis. Improves perceived quality; modest faithfulness gains (survey
``evaluation.md``). Fully ``transformers``-based, so no extra pip head: the CLIP
processor is the laion ViT-H/14 backbone and the fine-tuned head is
``yuvalkirstain/PickScore_v1`` — **both already in the legacy /data HF cache**
(``~/.cache/huggingface``), so PickScore needs no new download.

The PickScore value is ``logit_scale · cos(image_emb, text_emb)`` (the model's
own scalar); higher is better.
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

_PICKSCORE_REPO = "yuvalkirstain/PickScore_v1"
_PROCESSOR_REPO = "laion/CLIP-ViT-H-14-laion2B-s32B-b79K"


def projected_embedding(features: Any) -> Any:
    """Unwrap a CLIP ``get_{image,text}_features`` return to the embedding tensor.

    transformers < 5 returned a bare ``(batch, dim)`` projected tensor. As of
    transformers 5.x both getters return a ``BaseModelOutputWithPooling`` whose
    ``pooler_output`` field holds the **projected** embedding (the getter
    overwrites the raw pooled output with ``visual_projection``/``text_projection``
    applied). Passing that object on where a tensor is expected raises
    ``AttributeError: 'BaseModelOutputWithPooling' object has no attribute 'norm'``.

    Accept both shapes so the scorer is not pinned to one transformers major.
    """
    pooled = getattr(features, "pooler_output", None)
    return features if pooled is None else pooled


@register_scorer
class PickScoreScorer(PerImageScorer):
    """PickScore preference reward (transformers CLIP; no extra pip head)."""

    metric = "pickscore"
    version = "1.0"
    axis = MetricAxis.PREFERENCE
    weights_repo = _PICKSCORE_REPO
    hf_cache = "huggingface"  # legacy /data cache — present, no download needed
    requires_gpu = True
    cpu_ok = True  # CLIP-H is small enough to run on CPU (slowly) if needed

    def __init__(
        self,
        *,
        model_name: str = _PICKSCORE_REPO,
        processor_name: str = _PROCESSOR_REPO,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.model_name = model_name
        self.processor_name = processor_name
        self._processor: Any = None

    def load(self) -> None:
        if self.loaded:
            return
        import torch  # optional [diffusion] extra
        from transformers import (  # pyright: ignore[reportMissingImports]
            AutoModel,
            AutoProcessor,
        )

        from lab.rag._hf_pins import model_revision

        self.device = self.device or ("cuda" if torch.cuda.is_available() else "cpu")
        # P3.5 pins; None → HEAD until the yaml entry is backfilled.
        self._processor = AutoProcessor.from_pretrained(  # type: ignore[no-untyped-call]
            self.processor_name, revision=model_revision(self.processor_name)
        )
        self._model = (
            AutoModel.from_pretrained(self.model_name, revision=model_revision(self.model_name))
            .to(self.device)
            .eval()
        )

    def score(self, image: ImageInput, prompt: str) -> ImageScore:
        self.ensure_loaded()
        import torch  # optional [diffusion] extra

        pil = load_image(image)
        img_inputs = self._processor(
            images=pil, return_tensors="pt", padding=True, truncation=True
        ).to(self.device)
        txt_inputs = self._processor(
            text=prompt, return_tensors="pt", padding=True, truncation=True
        ).to(self.device)
        with torch.no_grad():
            img_emb = projected_embedding(self._model.get_image_features(**img_inputs))
            txt_emb = projected_embedding(self._model.get_text_features(**txt_inputs))
            img_emb = img_emb / img_emb.norm(dim=-1, keepdim=True)
            txt_emb = txt_emb / txt_emb.norm(dim=-1, keepdim=True)
            scale = self._model.logit_scale.exp()
            value = float((scale * (txt_emb @ img_emb.T)).squeeze().item())
        return ImageScore(
            metric=self.metric,
            version=self.version,
            axis=self.axis,
            value=value,
        )


__all__ = ["PickScoreScorer", "projected_embedding"]
