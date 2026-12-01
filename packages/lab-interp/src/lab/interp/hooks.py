"""Activation-cache hooks + causal interventions over HookedTransformer.

Public surface:
    - ``install_activation_cache(model_name, layers=..., hook_points=...)``
      → returns an :class:`ActivationCacheHandle` wrapping a TransformerLens
      ``HookedTransformer`` plus a caches dict.
    - :class:`ActivationCacheHandle`:
        * ``forward(prompt)`` → cached activations ``dict[str, torch.Tensor]``
          (read-only observation).
        * ``logits(prompt)`` → clean output logits ``[batch, seq, vocab]``.
        * ``run_with_intervention(prompt, interventions)`` → logits under a
          forward-pass intervention (the causal path; ADR-054 §2).
    - Intervention builders: :func:`zero_ablation`, :func:`mean_ablation`,
      :func:`patch_activation`, :func:`add_direction`.

TransformerLens is imported lazily so this module imports clean on a box
where the optional ``interp`` extra is not installed. The first call to
``install_activation_cache`` is what fails with a clear ``RuntimeError``
if the dep is missing.

Memory budget (RTX 3080 Ti, 12 GB):
    qwen2.5-7b in bf16 fits via TransformerLens at the edge of the budget
    (~14 GB headline → ~11 GB with attention/MLP folding); qwen3-14b does
    NOT fit and will OOM at load. See ``docs/runbooks/mech-interp-hooks.md``.
"""

from __future__ import annotations

import contextlib
import importlib
from collections.abc import Callable
from types import TracebackType
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:  # pragma: no cover - typing-only import
    import torch  # pyright: ignore[reportMissingImports]

#: A forward-pass intervention: ``(hook_point, fn)`` where ``fn(activation,
#: hook)`` returns the (possibly modified) activation — the TransformerLens
#: forward-hook contract. Build these with the ``*_ablation`` /
#: ``patch_activation`` / ``add_direction`` helpers below and pass a list of
#: them to :meth:`ActivationCacheHandle.run_with_intervention`.
Intervention = tuple[str, Callable[[Any, Any], Any]]


_TL_IMPORT_ERROR = (
    "transformer_lens not installed. In the lab workspace run `just interp-setup` "
    "and execute interp scripts with `.venv-interp/bin/python` (a separate venv, "
    "kept out of .venv so the mypy gate stays lean); elsewhere `pip install "
    "transformer-lens`."
)


def _load_transformer_lens() -> Any:
    """Import ``transformer_lens`` lazily; raise a clear error if missing."""
    try:
        return importlib.import_module("transformer_lens")
    except ImportError as exc:  # pragma: no cover - exercised via patched import
        raise RuntimeError(_TL_IMPORT_ERROR) from exc


class ActivationCacheHandle:
    """Context manager wrapping a ``HookedTransformer`` + activation caches.

    The handle owns a single ``HookedTransformer`` instance. It supports
    two modes over the same model:

    * **Observation** — :meth:`forward` runs ``run_with_cache`` (filtered to
      the configured hook points) and returns the captured activations.
    * **Intervention** — :meth:`run_with_intervention` runs the model with
      forward hooks that ablate / patch / steer chosen activations, and
      returns the output *logits* so the caller can measure the behavioral
      delta versus a clean :meth:`logits` run. This is the causal path the
      ADR-054 §2 validation bar is defined over; observation alone is
      correlational.

    On ``close()`` (or ``__exit__``) the model reference is dropped so the
    caller can free GPU memory promptly via ``torch.cuda.empty_cache()``.
    """

    def __init__(
        self,
        model: Any,
        *,
        hook_points: list[str] | None = None,
        lease_cm: Any | None = None,
    ) -> None:
        self._model = model
        # Empty list ⇒ cache everything TransformerLens would cache by default.
        self._hook_points: list[str] = list(hook_points or [])
        self._closed = False
        # Optional GPU-lease context manager to release when the handle closes.
        self._lease_cm = lease_cm

    @property
    def model(self) -> Any:
        """The underlying ``HookedTransformer`` (or test double)."""
        if self._closed:
            raise RuntimeError("ActivationCacheHandle is closed")
        return self._model

    @property
    def hook_points(self) -> list[str]:
        return list(self._hook_points)

    def _require_open(self) -> Any:
        if self._closed or self._model is None:
            raise RuntimeError("ActivationCacheHandle is closed")
        return self._model

    def forward(
        self, prompt: str, names_filter: list[str] | None = None
    ) -> dict[str, torch.Tensor]:
        """Run the model on ``prompt`` and return the captured activations.

        Returns a dict keyed by hook-point name.

        ``names_filter`` (when given) restricts ``run_with_cache`` to exactly
        those hook points — the caller supplies the precise set it will read.
        This is the memory-critical knob at 4B: an unfiltered cache accumulates
        EVERY hook point (attention scores/patterns, q/k/v/z, mlp pre/post, all
        residual sites) across all layers on GPU simultaneously — ~GBs next to
        an 8 GB fp16 weight set, which OOMs the 12 GB card. Passing only the
        patched components (resid_post/attn_out/mlp_out) cuts the cache to a few
        hundred MB. When ``names_filter`` is ``None`` the handle falls back to
        the ``hook_points`` configured at install time (or, if that is also
        empty, TransformerLens' default all-hooks cache).
        """
        model = self._require_open()

        effective_filter: list[str] | None = names_filter or self._hook_points or None
        # ``run_with_cache`` is the standard TransformerLens entry point.
        # We discard the logits here — use :meth:`logits` when you want them.
        _logits, cache = model.run_with_cache(prompt, names_filter=effective_filter)

        # Normalize the cache into a plain dict for stable typing across
        # TransformerLens versions (cache is dict-like, but not always
        # ``dict[str, Tensor]`` at the type level).
        return {str(name): tensor for name, tensor in cache.items()}

    def logits(self, prompt: str) -> torch.Tensor:
        """Clean forward pass; return output logits ``[batch, seq, vocab]``.

        Unlike :meth:`forward` (which caches activations and drops logits),
        this returns the model's output distribution so callers can measure
        *behavior* — the quantity the causal-validation bar (ADR-054 §2) is
        defined over. Compare against :meth:`run_with_intervention` on the
        same prompt to get a clean-vs-intervened delta.
        """
        model = self._require_open()
        return cast("torch.Tensor", model(prompt))

    def run_with_intervention(self, prompt: str, interventions: list[Intervention]) -> torch.Tensor:
        """Forward pass with ``interventions`` applied; return logits.

        Each intervention is a ``(hook_point, fn)`` pair (:data:`Intervention`)
        where ``fn(activation, hook)`` returns the modified activation — the
        TransformerLens forward-hook contract. Build them with
        :func:`zero_ablation`, :func:`mean_ablation`, :func:`patch_activation`,
        or :func:`add_direction`.

        Returns logits ``[batch, seq, vocab]``. A *targeted, predicted*
        change in these logits versus the clean :meth:`logits` run is what
        the causal-validation bar requires — a probe read-out on its own is
        only correlational evidence.
        """
        model = self._require_open()
        fwd_hooks = list(interventions)
        return cast("torch.Tensor", model.run_with_hooks(prompt, fwd_hooks=fwd_hooks))

    def close(self) -> None:
        """Drop the model reference so GPU memory can be reclaimed."""
        self._model = None
        self._closed = True
        if self._lease_cm is not None:
            with contextlib.suppress(Exception):
                self._lease_cm.__exit__(None, None, None)
            self._lease_cm = None

    def __enter__(self) -> ActivationCacheHandle:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()


def install_activation_cache(
    model_name: str,
    *,
    layers: list[int] | None = None,
    hook_points: list[str] | None = None,
    device: str | None = None,
    dtype: str | None = None,
    no_processing: bool = False,
) -> ActivationCacheHandle:
    """Load ``model_name`` via TransformerLens and return a cache handle.

    Args:
        model_name: HookedTransformer model id (e.g. ``"qwen2.5-7b"``).
        layers: If given, expand to per-layer residual-stream hook points
            (``"blocks.{i}.hook_resid_post"``). Mutually compatible with
            ``hook_points`` — both lists are unioned.
        hook_points: Explicit TransformerLens hook-point names to capture.
        device: Torch device for the model (e.g. ``"cpu"``, ``"cuda"``).
            When ``None`` (default), TransformerLens picks — cuda if
            available, else cpu. Pass ``"cpu"`` to force a deterministic,
            GPU-independent load (used by the live smoke so it never
            competes for the 12 GB budget).
        dtype: Optional torch dtype string (e.g. ``"float16"``). When ``None``
            (default) TransformerLens loads at its own default (fp32 for most
            models). Pass ``"float16"`` to halve both the GPU footprint AND the
            CPU-side weight-processing intermediates — the memory-safe path for
            4B+ models on a 12 GB / 62 GB box (a bare fp32 4B load
            OOM-killed Postgres here). Only forwarded to TransformerLens when
            set, so the default call site is byte-identical to before.
        no_processing: When ``True``, load via
            ``HookedTransformer.from_pretrained_no_processing`` instead of
            ``from_pretrained``. This SKIPS the fp32-heavy weight processing
            (LayerNorm folding, weight centering, etc.) that spikes CPU RAM at
            load. The residual stream is then in the model's *unfolded* basis
            (LN weights are NOT folded into the following matrices). Only enable
            this when the analysis is basis-agnostic (e.g. a within-basis
            cross-model logit diff where BOTH models use the same unfolded
            basis) — TransformerLens itself recommends ``no_processing`` for
            reduced-precision loads. Default ``False`` keeps the folded,
            processed representation existing callers (gpt2 IOI circuits)
            depend on.

    Raises:
        RuntimeError: if ``transformer_lens`` is not installed.

    Back-compat: ``dtype``/``no_processing`` default to the pre-existing
    behavior (``from_pretrained``, TL-default dtype). With both at their
    defaults and ``device=None`` the call is exactly
    ``HookedTransformer.from_pretrained(model_name)`` — unchanged for
    ``scripts/exp064*`` / ``exp069`` (gpt2, folded) and the mocked unit test.
    """
    tl = _load_transformer_lens()
    HookedTransformer = tl.HookedTransformer

    points: list[str] = list(hook_points or [])
    if layers:
        points.extend(f"blocks.{i}.hook_resid_post" for i in layers)
    # Deduplicate while preserving order.
    seen: set[str] = set()
    deduped: list[str] = []
    for name in points:
        if name not in seen:
            seen.add(name)
            deduped.append(name)

    # Pass ``device``/``dtype`` only when set, so callers (and the mocked unit
    # test) that don't specify them see the plain ``from_pretrained(model_name)``
    # call TransformerLens' own default-device/dtype logic expects.
    loader = (
        HookedTransformer.from_pretrained_no_processing
        if no_processing
        else HookedTransformer.from_pretrained
    )
    kwargs: dict[str, Any] = {}
    if device is not None:
        kwargs["device"] = device
    if dtype is not None:
        kwargs["dtype"] = dtype

    # GPU coordination: a 4B+ model load monopolizes the 12 GB card. Acquire the
    # lease *before* the load and attach it to the handle so it is released when
    # the handle closes.
    lease_cm: Any | None = None
    if device in (None, "cuda"):
        try:
            import torch  # pyright: ignore[reportMissingImports]

            if torch.cuda.is_available() or device == "cuda":
                from lab.platform.gpu_coordination import with_gpu_for

                lease_cm = with_gpu_for(f"interp-{model_name}", vram_threshold_mb=11000).__enter__()
        except Exception:
            # torch or coordination unavailable — proceed without a lease. Tests
            # and CPU-only installs still work.
            lease_cm = None

    try:
        model = loader(model_name, **kwargs)
    except Exception:
        if lease_cm is not None:
            lease_cm.__exit__(None, None, None)
        raise
    return ActivationCacheHandle(model, hook_points=deduped, lease_cm=lease_cm)


# --- Intervention builders -------------------------------------------------
#
# Each returns an :data:`Intervention` — a ``(hook_point, fn)`` pair whose
# ``fn`` follows the TransformerLens forward-hook contract
# ``fn(activation, hook) -> activation``. The ``hook`` argument (the
# HookPoint) is part of that contract and is intentionally unused here.


def zero_ablation(hook_point: str) -> Intervention:
    """Zero out the activation at ``hook_point`` (destroy the component)."""

    def _hook(activation: Any, hook: Any) -> Any:
        return activation * 0.0

    return (hook_point, _hook)


def mean_ablation(hook_point: str, mean: torch.Tensor) -> Intervention:
    """Replace the activation at ``hook_point`` with ``mean``.

    Mean-ablation (substituting a dataset mean) is usually a cleaner
    counterfactual than zero-ablation because it stays on the activation
    manifold. ``mean`` must broadcast to the activation's shape.
    """

    def _hook(activation: Any, hook: Any) -> Any:
        return mean.to(activation.dtype)

    return (hook_point, _hook)


def patch_activation(hook_point: str, replacement: torch.Tensor) -> Intervention:
    """Activation patching: overwrite ``hook_point`` with ``replacement``.

    ``replacement`` is typically a cached activation from a *different*
    prompt (via :meth:`ActivationCacheHandle.forward`), so the model runs
    the current prompt with one component swapped in from the other — the
    classic causal-tracing / interchange move.
    """

    def _hook(activation: Any, hook: Any) -> Any:
        return replacement

    return (hook_point, _hook)


def add_direction(hook_point: str, direction: torch.Tensor, coeff: float = 1.0) -> Intervention:
    """Steering: add ``coeff * direction`` to the activation at ``hook_point``."""

    def _hook(activation: Any, hook: Any) -> Any:
        return activation + coeff * direction

    return (hook_point, _hook)


def head_ablation(layer: int, heads: list[int]) -> Intervention:
    """Zero specific attention heads at ``layer`` (their per-head output).

    Targets ``blocks.{layer}.attn.hook_z`` — the per-head attention output
    ``[batch, seq, n_heads, d_head]`` — and zeroes the slices for ``heads``,
    removing exactly those heads' write to the residual stream while leaving
    every other head intact. This is the head-level granularity ``zero_ablation``
    (whole-tensor) can't express, and the primitive circuit-ablation studies
    need (e.g. IOI name movers, EXP-063). Heads at different layers compose
    as separate interventions in the list passed to
    :meth:`ActivationCacheHandle.run_with_intervention`.
    """
    hook_point = f"blocks.{layer}.attn.hook_z"
    targets = list(heads)

    def _hook(activation: Any, hook: Any) -> Any:
        activation[:, :, targets, :] = 0.0
        return activation

    return (hook_point, _hook)


__all__ = [
    "ActivationCacheHandle",
    "Intervention",
    "add_direction",
    "head_ablation",
    "install_activation_cache",
    "mean_ablation",
    "patch_activation",
    "zero_ablation",
]
