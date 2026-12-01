"""Shared contract for diffusion image scorers.

Two orthogonal metric *axes* (survey ``evaluation.md`` "two-axis rule"):

- **alignment** — prompt-following (VQAScore, GenEval-style). "Did it draw what
  the prompt asked for?"
- **preference** — human-preference / aesthetic reward (HPSv2, PickScore,
  ImageReward, Aesthetic v2.5). "Do people like how it looks?"
- **distributional** — set-level realism vs a reference set (CMMD). Never a bare
  FID; see :mod:`lab.eval.scorers.diffusion.cmmd`.

Optimising one axis silently degrades the other (the reward-hacking signature),
so a valid diffusion eval reports at least one alignment metric AND at least one
preference metric — enforced by :class:`lab.eval.scorers.diffusion.suite.TwoAxisSuite`.

Every scorer is **lazily loaded**: constructing the object is torch-free; the
GPU-heavy backbone is imported and built only on :meth:`BaseScorer.load` (called
implicitly on first :meth:`PerImageScorer.score`). This keeps the whole package
importable in the torch-less gate venv while the real work runs in
``.venv-diffusion``.
"""

from __future__ import annotations

import enum
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Union

import numpy as np
from numpy.typing import NDArray

if TYPE_CHECKING:
    from PIL.Image import Image as PILImage

#: What a per-image scorer accepts as its image argument. A ``str``/``Path`` is a
#: file path; ``bytes`` are raw encoded image bytes; a PIL image or an HWC uint8
#: numpy array are passed through. Resolution to a PIL image happens lazily in
#: :func:`load_image` so this alias never forces a Pillow import at module load.
ImageInput = Union[str, Path, bytes, "PILImage", NDArray[Any]]


class MetricAxis(enum.StrEnum):
    """The evaluation axis a scorer measures (see module docstring)."""

    ALIGNMENT = "alignment"
    PREFERENCE = "preference"
    DISTRIBUTIONAL = "distributional"


@dataclass(frozen=True, slots=True)
class ImageScore:
    """One scorer's verdict on an image (or an image set, for distributional).

    ``metric``/``version`` name the versioned metric artifact (pinned in a
    pre-registration — see the EXP index). ``axis`` is the two-axis classifier.
    ``value`` is the metric value (higher-is-better for alignment/preference;
    lower-is-better for the ``distributional`` CMMD distance). ``extra`` carries
    metric-specific detail (raw yes/no probs, per-element checks, sample counts)
    for the ``gen_scores`` row / trace.
    """

    metric: str
    version: str
    axis: MetricAxis
    value: float
    extra: dict[str, Any] = field(default_factory=dict)


def load_image(image: ImageInput) -> PILImage:
    """Resolve any :data:`ImageInput` to an RGB PIL image (lazy Pillow import).

    Imported inside the function so the module stays torch/PIL-free at import
    time. Accepts a path, raw bytes, an existing PIL image, or an HWC uint8
    numpy array.
    """
    import io

    from PIL import Image  # pyright: ignore[reportMissingImports]  # optional [diffusion] extra

    if isinstance(image, Image.Image):
        return image.convert("RGB")
    if isinstance(image, (str, Path)):
        return Image.open(Path(image)).convert("RGB")
    if isinstance(image, bytes):
        return Image.open(io.BytesIO(image)).convert("RGB")
    if isinstance(image, np.ndarray):
        return Image.fromarray(image).convert("RGB")
    raise TypeError(f"unsupported image input type: {type(image)!r}")


class BaseScorer(ABC):
    """Common metadata + lazy-load lifecycle shared by every diffusion scorer.

    Subclasses set the :data:`ClassVar` metadata block; instances hold the
    lazily-built model handle in :attr:`_model`. The metadata is what the ship
    report's "scorer inventory" is generated from — which weights, which HF
    cache, whether an extra pip head is required, and whether it can run CPU-only.
    """

    #: Metric name (the ``gen_scores.metric`` value; stable across versions).
    metric: ClassVar[str]
    #: Metric version string — pin this in the pre-registration.
    version: ClassVar[str]
    #: Which two-axis bucket this metric belongs to.
    axis: ClassVar[MetricAxis]

    #: HF repo id whose weights back this scorer (``None`` for pure-formula).
    weights_repo: ClassVar[str | None] = None
    #: Which HF cache the weights live in — ``"huggingface-diffusion"`` (Phase-3
    #: download) or ``"huggingface"`` (the legacy /data cache).
    hf_cache: ClassVar[str | None] = None
    #: An extra pip package (beyond the ``[diffusion]`` extra) this scorer needs;
    #: ``None`` when transformers/diffusers suffice. Flagged in the inventory.
    pip_head: ClassVar[str | None] = None
    #: Whether the scorer needs a GPU for a practical runtime (all learned
    #: backbones do; CMMD's *formula* is CPU, its *embedder* is GPU).
    requires_gpu: ClassVar[bool] = True
    #: Whether the scorer can produce a real value with no GPU at all.
    cpu_ok: ClassVar[bool] = False

    def __init__(self, *, device: str | None = None, model_root: Path | None = None) -> None:
        #: Torch device string ("cuda"/"cpu"); resolved lazily in :meth:`load`.
        self.device = device
        #: Override for the HF cache root (defaults to ``hf_cache``'s location).
        self.model_root = model_root
        #: The lazily-built backbone; ``None`` until :meth:`load`.
        self._model: Any = None

    @property
    def loaded(self) -> bool:
        return self._model is not None

    @abstractmethod
    def load(self) -> None:
        """Import the heavy deps and build the backbone. Idempotent."""

    def ensure_loaded(self) -> None:
        if not self.loaded:
            self.load()


class PerImageScorer(BaseScorer):
    """A scorer that grades one ``(image, prompt)`` pair (alignment/preference)."""

    @abstractmethod
    def score(self, image: ImageInput, prompt: str) -> ImageScore:
        """Score one image against its prompt. Calls :meth:`ensure_loaded`."""

    def score_batch(self, images: Sequence[ImageInput], prompts: Sequence[str]) -> list[ImageScore]:
        """Score a batch — default is a serial loop over :meth:`score`.

        Subclasses may override for a true batched forward pass; the default
        keeps every scorer usable without one.
        """
        if len(images) != len(prompts):
            raise ValueError(f"images/prompts length mismatch: {len(images)} != {len(prompts)}")
        self.ensure_loaded()
        return [self.score(img, p) for img, p in zip(images, prompts, strict=True)]


class DistributionalScorer(BaseScorer):
    """A set-level scorer: compares a *generated* set to a *reference* set (CMMD)."""

    @abstractmethod
    def score_sets(
        self, reference: Sequence[ImageInput], generated: Sequence[ImageInput]
    ) -> ImageScore:
        """Compute the distributional distance between two image sets."""


# ---------------------------------------------------------------------------
# Scorer registry — metric name → class, mirroring the framework's decorator
# registry pattern but for media scorers.
# ---------------------------------------------------------------------------

_SCORERS: dict[str, type[BaseScorer]] = {}


def register_scorer(cls: type[BaseScorer]) -> type[BaseScorer]:
    """Class decorator: register ``cls`` under its :attr:`BaseScorer.metric`."""
    metric = cls.metric
    if metric in _SCORERS and _SCORERS[metric] is not cls:
        raise ValueError(f"scorer metric {metric!r} already registered")
    _SCORERS[metric] = cls
    return cls


def get_scorer_class(metric: str) -> type[BaseScorer]:
    try:
        return _SCORERS[metric]
    except KeyError:
        raise KeyError(
            f"unknown scorer metric {metric!r}; registered: {sorted(_SCORERS)}"
        ) from None


def get_scorer(metric: str, **kwargs: Any) -> BaseScorer:
    """Instantiate the scorer registered under ``metric`` (torch-free)."""
    return get_scorer_class(metric)(**kwargs)


def list_scorers() -> dict[str, type[BaseScorer]]:
    """Return a copy of the metric→class registry."""
    return dict(_SCORERS)


def scorer_inventory() -> list[dict[str, Any]]:
    """Structured metadata for every registered scorer (drives the ship report)."""
    rows: list[dict[str, Any]] = []
    for metric, cls in sorted(_SCORERS.items()):
        rows.append(
            {
                "metric": metric,
                "version": cls.version,
                "axis": cls.axis.value,
                "weights_repo": cls.weights_repo,
                "hf_cache": cls.hf_cache,
                "pip_head": cls.pip_head,
                "requires_gpu": cls.requires_gpu,
                "cpu_ok": cls.cpu_ok,
            }
        )
    return rows


__all__ = [
    "BaseScorer",
    "DistributionalScorer",
    "ImageInput",
    "ImageScore",
    "MetricAxis",
    "PerImageScorer",
    "get_scorer",
    "get_scorer_class",
    "list_scorers",
    "load_image",
    "register_scorer",
    "scorer_inventory",
]
