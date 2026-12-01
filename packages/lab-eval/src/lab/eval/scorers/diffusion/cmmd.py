"""CMMD — CLIP-MMD (Jayasumana et al., "Rethinking FID", CVPR 2024).

The distributional metric for a *small-sample* local lab. FID needs 20k-50k
samples for a stable estimate and rank-reverses below that (survey
``evaluation.md``); CMMD is an **unbiased, distribution-free** squared-MMD over
CLIP embeddings with a Gaussian RBF kernel, so it is well-behaved at the hundreds
-to-low-thousands sample counts this box actually produces.

**Never report a bare FID here.** The rule (survey + ADR): for <10k images use
CMMD (this module) with bootstrap CIs, or skip distributional metrics entirely in
favour of per-image reward/alignment scores. There is deliberately no FID path in
this package.

The kernel/scale constants follow the reference port
(``sayakpaul/cmmd-pytorch``): ``sigma=10`` → ``gamma = 1/(2·sigma²) = 0.005`` and a
``scale=1000`` multiplier applied to the raw MMD². The :func:`clip_mmd` core is
pure numpy and hand-checkable on synthetic embeddings; :class:`CMMDScorer` adds
the lazy CLIP embedding extraction.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

import numpy as np
from numpy.typing import NDArray

from lab.eval.scorers.diffusion.base import (
    DistributionalScorer,
    ImageInput,
    ImageScore,
    MetricAxis,
    load_image,
    register_scorer,
)

if TYPE_CHECKING:
    from PIL.Image import Image as PILImage

#: RBF bandwidth (reference port default).
_SIGMA = 10.0
#: Post-scale on the raw MMD² (reference port default) — keeps values readable.
_SCALE = 1000.0
#: CMMD's canonical backbone is CLIP ViT-L/14-336 (the paper's choice). It is NOT
#: in either on-box cache today → first use triggers a download; documented in the
#: scorer inventory as needs-download.
_DEFAULT_CLIP = "openai/clip-vit-large-patch14-336"


def _rbf_gram(a: NDArray[np.float64], b: NDArray[np.float64], gamma: float) -> NDArray[np.float64]:
    """Gaussian-RBF Gram matrix ``k(a_i, b_j) = exp(-gamma · ||a_i - b_j||²)``.

    Expands ``||a-b||² = ||a||² - 2·a·b + ||b||²`` so the whole matrix is three
    BLAS calls; matches the reference port exactly.
    """
    a_sq = np.sum(a * a, axis=1)  # (n,)
    b_sq = np.sum(b * b, axis=1)  # (m,)
    # (n, m) squared distances, clamped at 0 to kill tiny negative round-off.
    dist_sq = a_sq[:, None] - 2.0 * (a @ b.T) + b_sq[None, :]
    np.maximum(dist_sq, 0.0, out=dist_sq)
    gram: NDArray[np.float64] = np.exp(-gamma * dist_sq)
    return gram


def clip_mmd(
    reference: NDArray[np.float64] | Sequence[Sequence[float]],
    generated: NDArray[np.float64] | Sequence[Sequence[float]],
    *,
    sigma: float = _SIGMA,
    scale: float = _SCALE,
) -> float:
    """Squared MMD (RBF kernel) between two embedding sets — the CMMD distance.

    ``reference``/``generated`` are ``(n, d)`` / ``(m, d)`` arrays of (CLIP)
    embeddings. Lower is better (0 ⇔ identical distributions). Pure numpy,
    deterministic, unit-testable against a hand-computed value.
    """
    x = np.asarray(reference, dtype=np.float64)
    y = np.asarray(generated, dtype=np.float64)
    if x.ndim != 2 or y.ndim != 2:
        raise ValueError(f"embeddings must be 2-D (n, d); got {x.shape} and {y.shape}")
    if x.shape[1] != y.shape[1]:
        raise ValueError(f"embedding dim mismatch: {x.shape[1]} != {y.shape[1]}")
    if x.shape[0] == 0 or y.shape[0] == 0:
        raise ValueError("both embedding sets must be non-empty")
    gamma = 1.0 / (2.0 * sigma * sigma)
    k_xx = _rbf_gram(x, x, gamma)
    k_yy = _rbf_gram(y, y, gamma)
    k_xy = _rbf_gram(x, y, gamma)
    mmd2 = float(k_xx.mean() + k_yy.mean() - 2.0 * k_xy.mean())
    return scale * mmd2


@register_scorer
class CMMDScorer(DistributionalScorer):
    """CMMD over CLIP embeddings — the two-set realism metric.

    :meth:`score_sets` embeds both sets with a lazily-loaded CLIP image encoder
    and returns the :func:`clip_mmd` distance. The embedding step is the GPU part;
    the distance itself is CPU numpy.
    """

    metric = "cmmd"
    version = "1.0"
    axis = MetricAxis.DISTRIBUTIONAL
    weights_repo = _DEFAULT_CLIP
    hf_cache = "huggingface"  # CLIP-L/14-336 — needs-download (see _DEFAULT_CLIP note)
    requires_gpu = True
    cpu_ok = False  # the formula is CPU; the CLIP embedder is not (practically)

    def __init__(self, *, clip_model: str = _DEFAULT_CLIP, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.clip_model = clip_model
        self._processor: Any = None

    def load(self) -> None:
        if self.loaded:
            return
        import torch  # optional [diffusion] extra; ignored by mypy/pyright cfg
        from transformers import (  # pyright: ignore[reportMissingImports]
            CLIPModel,
            CLIPProcessor,
        )

        from lab.rag._hf_pins import model_revision

        self.device = self.device or ("cuda" if torch.cuda.is_available() else "cpu")
        _rev = model_revision(self.clip_model)  # P3.5 pin; None → HEAD until backfilled
        model: Any = CLIPModel.from_pretrained(self.clip_model, revision=_rev)  # pyright: ignore[reportArgumentType]  # transformers classmethod stub variance
        self._model = model.to(self.device).eval()
        self._processor = CLIPProcessor.from_pretrained(
            self.clip_model,
            revision=_rev,  # type: ignore[arg-type]  # pyright: ignore[reportArgumentType]  # stub demands str; None (HEAD) is valid at runtime
        )

    def _embed(self, images: Sequence[ImageInput]) -> NDArray[np.float64]:
        import torch  # optional [diffusion] extra

        pil: list[PILImage] = [load_image(i) for i in images]
        inputs = self._processor(images=pil, return_tensors="pt").to(self.device)
        with torch.no_grad():
            feats = self._model.get_image_features(**inputs)
        arr: NDArray[np.float64] = feats.float().cpu().numpy().astype(np.float64)
        return arr

    def score_sets(
        self, reference: Sequence[ImageInput], generated: Sequence[ImageInput]
    ) -> ImageScore:
        self.ensure_loaded()
        ref = self._embed(reference)
        gen = self._embed(generated)
        value = clip_mmd(ref, gen)
        return ImageScore(
            metric=self.metric,
            version=self.version,
            axis=self.axis,
            value=value,
            extra={
                "n_reference": len(reference),
                "n_generated": len(generated),
                "clip_model": self.clip_model,
                "lower_is_better": True,
            },
        )


__all__ = ["CMMDScorer", "clip_mmd"]
