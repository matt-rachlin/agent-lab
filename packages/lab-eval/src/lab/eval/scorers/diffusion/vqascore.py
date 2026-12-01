"""VQAScore — the primary text-image *alignment* metric (survey ``evaluation.md``).

VQAScore poses the image + prompt to a VLM as a yes/no question — "Does this
figure show '{prompt}'?" — and takes the model's probability of answering
**"Yes"** as the alignment score. It is SOTA on compositional reasoning
(counting, attribute binding, spatial relations) where CLIPScore saturates, and
is the alignment number Google/ByteDance/NVIDIA report on GenAI-Bench.

Backbone here: **Qwen2.5-VL-3B-Instruct** (cached at
``~/.cache/huggingface-diffusion``), the small-VRAM backbone the t2v_metrics
authors recommend for a 12 GB card (the original CLIP-FlanT5-XXL is 40 GB-class).

The load-bearing, unit-testable piece is :func:`yes_probability`: given the
next-token logits at the answer position and the token id(s) that spell "Yes",
recover P("Yes"). The default is the paper formulation — full-vocabulary softmax
mass on the Yes token — with an optional yes/no renormalisation.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np
from numpy.typing import NDArray

from lab.eval.scorers.diffusion.base import (
    ImageInput,
    ImageScore,
    MetricAxis,
    PerImageScorer,
    load_image,
    register_scorer,
)

#: The yes/no question template. ``{prompt}`` is the caption under test.
VQASCORE_QUESTION = "Does this figure show '{prompt}'? Please answer yes or no."

_QWEN_VL_3B = "Qwen/Qwen2.5-VL-3B-Instruct"


def _softmax(logits: NDArray[np.float64]) -> NDArray[np.float64]:
    """Numerically-stable softmax over a 1-D logit vector."""
    z = logits - np.max(logits)
    e = np.exp(z)
    total = float(e.sum())
    if total == 0.0:  # pragma: no cover - unreachable after the max-shift
        raise ValueError("softmax denominator is zero")
    return e / total


def yes_probability(
    logits: NDArray[np.float64] | Sequence[float],
    yes_token_ids: Sequence[int],
    no_token_ids: Sequence[int] | None = None,
    *,
    normalize_over_yes_no: bool = False,
) -> float:
    """Extract P("Yes") from answer-position logits — the VQAScore value.

    ``logits`` is the ``(vocab,)`` next-token logit vector at the answer
    position. ``yes_token_ids`` are the vocab id(s) that spell an affirmative
    first token (e.g. ``"Yes"``, ``"yes"``, ``" Yes"``); their softmax
    probabilities are summed.

    - Default (``normalize_over_yes_no=False``): P("Yes") over the **full
      vocabulary** — the paper's VQAScore.
    - ``normalize_over_yes_no=True``: P(Yes) / (P(Yes) + P(No)) using
      ``no_token_ids`` — the two-way-renormalised variant some implementations
      prefer; returns ``0.0`` if both are absent from the softmax mass.
    """
    arr = np.asarray(logits, dtype=np.float64)
    if arr.ndim != 1:
        raise ValueError(f"logits must be 1-D (vocab,); got shape {arr.shape}")
    if not yes_token_ids:
        raise ValueError("yes_token_ids must be non-empty")
    probs = _softmax(arr)
    p_yes = float(probs[list(yes_token_ids)].sum())
    if normalize_over_yes_no:
        if not no_token_ids:
            raise ValueError("no_token_ids required when normalize_over_yes_no=True")
        p_no = float(probs[list(no_token_ids)].sum())
        denom = p_yes + p_no
        return p_yes / denom if denom > 0.0 else 0.0
    return p_yes


@register_scorer
class VQAScoreScorer(PerImageScorer):
    """VQAScore with a Qwen2.5-VL-3B backbone (alignment axis).

    On :meth:`load` the Qwen2.5-VL processor + model are built; :meth:`score`
    renders the yes/no question, runs a single forward pass, and reads
    :func:`yes_probability` off the final-position logits.
    """

    metric = "vqascore"
    version = "1.0-qwen2.5-vl-3b"
    axis = MetricAxis.ALIGNMENT
    weights_repo = _QWEN_VL_3B
    hf_cache = "huggingface-diffusion"
    requires_gpu = True
    cpu_ok = False

    def __init__(
        self,
        *,
        model_name: str = _QWEN_VL_3B,
        normalize_over_yes_no: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.model_name = model_name
        self.normalize_over_yes_no = normalize_over_yes_no
        self._processor: Any = None
        self._yes_ids: list[int] = []
        self._no_ids: list[int] = []

    def load(self) -> None:
        if self.loaded:
            return
        import torch  # optional [diffusion] extra
        from transformers import (  # pyright: ignore[reportMissingImports]
            AutoProcessor,
            Qwen2_5_VLForConditionalGeneration,
        )

        from lab.rag._hf_pins import model_revision

        self.device = self.device or ("cuda" if torch.cuda.is_available() else "cpu")
        bf16 = torch.bfloat16  # pyright: ignore[reportPrivateImportUsage]
        _rev = model_revision(self.model_name)  # P3.5 pin; None → HEAD until backfilled
        self._processor = AutoProcessor.from_pretrained(  # type: ignore[no-untyped-call]
            self.model_name,
            revision=_rev,  # pyright: ignore[reportArgumentType]  # stub demands str; None (HEAD) is valid at runtime
        )
        model: Any = Qwen2_5_VLForConditionalGeneration.from_pretrained(  # pyright: ignore[reportArgumentType]  # transformers classmethod stub variance
            self.model_name,
            dtype=bf16,
            revision=_rev,  # pyright: ignore[reportArgumentType]  # stub demands str; None (HEAD) is valid at runtime
        )
        self._model = model.to(self.device).eval()
        self._yes_ids = self._token_ids_for(("Yes", "yes", " Yes", " yes"))
        self._no_ids = self._token_ids_for(("No", "no", " No", " no"))

    def _token_ids_for(self, surfaces: Sequence[str]) -> list[int]:
        """First-token ids for each affirmative/negative surface form."""
        tok = self._processor.tokenizer
        ids: set[int] = set()
        for s in surfaces:
            enc = tok.encode(s, add_special_tokens=False)
            if enc:
                ids.add(int(enc[0]))
        return sorted(ids)

    def score(self, image: ImageInput, prompt: str) -> ImageScore:
        self.ensure_loaded()
        import torch  # optional [diffusion] extra

        pil = load_image(image)
        question = VQASCORE_QUESTION.format(prompt=prompt)
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "image", "image": pil},
                    {"type": "text", "text": question},
                ],
            }
        ]
        text = self._processor.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True
        )
        inputs = self._processor(text=[text], images=[pil], return_tensors="pt").to(self.device)
        with torch.no_grad():
            out = self._model(**inputs)
        # Logits at the final position predict the first answer token.
        last_logits: NDArray[np.float64] = (
            out.logits[0, -1, :].float().cpu().numpy().astype(np.float64)
        )
        p_yes = yes_probability(
            last_logits,
            self._yes_ids,
            self._no_ids,
            normalize_over_yes_no=self.normalize_over_yes_no,
        )
        return ImageScore(
            metric=self.metric,
            version=self.version,
            axis=self.axis,
            value=p_yes,
            extra={
                "question": question,
                "normalize_over_yes_no": self.normalize_over_yes_no,
            },
        )


__all__ = ["VQASCORE_QUESTION", "VQAScoreScorer", "yes_probability"]
