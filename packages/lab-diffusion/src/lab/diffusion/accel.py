"""Per-family acceleration + VRAM-offload policy (acceleration.md, ADR-073 §1).

Hardware frame: RTX 3080 Ti (12 GB, Ampere **sm_86**, bf16 yes / **no FP8 tensor
cores**), 64 GB RAM. That fixes several choices as data, not preference:

* **Attention backend:** PyTorch **SDPA** (FlashAttention-2 under the hood) is the
  Ampere workhorse. SageAttention on sm_86 falls back to the legacy kernel
  (~10-15%, not the 2-5x headline) so it is opt-in, never default.
* **DiT caching (TeaCache / first-block-cache):** ~2-3x on Flux-class DiT with
  negligible quality loss — the top free win after quantization. UNet (SDXL) uses
  DeepCache territory instead, so TeaCache is gated to the DiT families. NOTE: the
  cache is applied only if the installed diffusers exposes the hook; diffusers
  0.39 does not ship a first-party TeaCache, so this stays a policy flag the
  backend honours best-effort (see :func:`supports_teacache`).
* **torch.compile:** ``mode="max-autotune"`` is ~20-35% on Ampere but the JIT
  warmup can add minutes and does not amortise under process-per-job (ADR-076) —
  so it is **opt-in** (default off), for a long-lived service worker only.
* **Offload posture** (``AccelPolicy.offload``) — a **ladder**, cheapest rung
  first. The rung is chosen by *the largest single component's resident
  footprint vs the card*, and the aggressive rung is the fallback, never the
  default (the 2026-07-15 over-offload fix — before it, both big families sat on
  the bottom rung unconditionally and left ~7 GB of a 12 GB card idle):

    1. ``"none"`` — everything resident; :func:`apply_accel` does the
       ``.to("cuda")`` itself. Needs *total* footprint < card.
    2. ``"model"`` — ``enable_model_cpu_offload`` (ADR-073 default): one whole
       component on the card at a time, the rest parked in RAM. Needs only the
       *largest* component < card. One PCIe move per component per generation.
    3. ``"group"`` — ``enable_group_offload``: streams sub-component layer groups,
       so peak VRAM is a few layers + activations. Fits almost anything, and pays
       for it on **every step** — the last resort.

  **fp8 layerwise casting is not a rung** — it is the lever that lets a family
  *climb* to a cheaper rung, by halving a tower that would otherwise not fit
  (see ``AccelPolicy.layerwise_fp8``). Z-Image needs it to reach rung 2; FLUX
  reaches rung 2 without it.

  Measured on this box (2026-07-15, 1024^2, sampling only, uncontended):

  ==========  ==============================  =========================
  family      before (group/leaf)             after
  ==========  ==============================  =========================
  z-image     49.3 s @ 4.9 GB                 26.3 s @ 8.2 GB (fp8, 1.87x)
  flux        88.3 s @ 4.4 GB                 62.5 s @ 10.4 GB (1.41x, same sha)
  ==========  ==============================  =========================

  **Do NOT make the rung depend on *live* free VRAM.** It is tempting, and it is
  a reproducibility bug: a co-tenant would silently change the posture between
  runs, and an fp8 rung change alters image bytes — so a sweep's seeds would stop
  being comparable for reasons invisible in the trace. The ladder keys on the
  card's *total* VRAM (a fixed property of the box) and each family's measured
  footprint, both constants, so one family always gets one posture.

  ``block_level`` group offload is deliberately unused: measured on Z-Image it is
  both **slower and hungrier** than ``leaf_level`` (57.9 s @ 5.3 GB at 1 block/
  group, 62.6 s @ 11.0 GB at 4) — it is not an intermediate rung, so the ladder
  steps straight from ``"model"`` to ``leaf_level``.

  Plus VAE tiling/slicing for hi-res across all postures.

**Reproducibility.** Offload postures are numerically neutral — verified: every
``none``/``model``/``group`` posture yields a byte-identical artifact sha for a
fixed seed. fp8 casting is **storage** quantization and is NOT bit-exact, so a
family whose policy sets ``layerwise_fp8`` (today: z-image) produces different
bytes than it did under the old posture. Seeds stay comparable *within* one
posture, which is what a sweep arm needs; they are not comparable across an fp8
policy change. Quality was held to a no-collapse bar rather than assumed —
Z-Image VQAScore 0.962 before vs 0.962 after (see the ``_ZIMAGE`` entry).

Pure policy data + stdlib. The runtime application (:func:`apply_accel`) imports
nothing heavy itself — it calls methods that already exist on the pipeline object
— so this module is safe to import in the torch-less gate venv.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - typing only
    from diffusers import DiffusionPipeline  # pyright: ignore[reportMissingImports]

__all__ = [
    "AccelPolicy",
    "accel_for",
    "apply_accel",
    "supports_teacache",
]

#: DiT (flow-matching transformer) families where TeaCache-class DiT caching pays.
_DIT_FAMILIES: frozenset[str] = frozenset({"flux", "sd3", "sana", "z-image"})


@dataclass(frozen=True, slots=True)
class AccelPolicy:
    """Resolved acceleration + offload posture for one model family.

    Attributes:
        family: the registry family this policy is for.
        attention_backend: ``"sdpa"`` (default Ampere) or ``"sage"`` (opt-in).
        teacache: request DiT block caching (honoured best-effort — see
            :func:`supports_teacache`).
        torch_compile: opt-in ``torch.compile(mode="max-autotune")`` — default
            off (warmup does not amortise under process-per-job).
        offload: offload posture — ``"model"`` (``enable_model_cpu_offload``,
            ADR-073 default), ``"group"`` (``enable_group_offload`` for a family
            too big for component-level offload), or ``"none"`` (fully resident;
            :func:`apply_accel` does the ``.to("cuda")``).
        layerwise_fp8: names of pipeline components to fp8-cast for **storage**
            (empty = off). This is the lever that lets a tower whose bf16 weights
            exceed the card drop to a cheaper offload rung — see the module
            docstring's ladder. Cast only what must shrink: every cast component
            perturbs outputs, so a component that already fits is left alone.
        group_offload_type: granularity when ``offload == "group"`` —
            ``"leaf_level"`` (lowest VRAM: individual layers stream) or
            ``"block_level"`` (coarser; pair with ``group_num_blocks``).
        group_num_blocks: blocks per group for ``block_level`` (``None`` = the
            diffusers default; ignored for ``leaf_level``).
        group_use_stream: use a CUDA prefetch stream (needs pinned RAM; the box's
            64 GB affords it) to hide the offload transfer latency.
        group_to_disk_path: optional disk directory for disk-backed offload when
            even RAM is tight (``None`` = CPU-RAM backed).
        vae_tiling: tile the VAE decode for hi-res (avoids a VAE VRAM spike).
        vae_slicing: slice the VAE decode across a batch.
    """

    family: str
    attention_backend: str = "sdpa"
    teacache: bool = False
    torch_compile: bool = False
    offload: str = "model"
    layerwise_fp8: tuple[str, ...] = ()
    group_offload_type: str = "leaf_level"
    group_num_blocks: int | None = None
    group_use_stream: bool = True
    group_to_disk_path: str | None = None
    vae_tiling: bool = True
    vae_slicing: bool = True


# ── Family policy table ──────────────────────────────────────────────────────
# The rung each family sits on is *derived* from its largest component's resident
# footprint vs the card (see the ladder in the module docstring), and every entry
# below cites the measurement that put it there. Measured 2026-07-15, 1024^2,
# RTX 3080 Ti (11.63 GiB usable), sampling seconds only (load excluded).

# SDXL fits 12 GB natively (fp16 UNet ~5 GB) — model cpu offload is a light
# insurance default (~10% latency) that keeps headroom for the VAE + an LLM
# co-tenant's tail. Measured 13.6 s/img @ 5.0 GB peak — unchanged by this work.
_SDXL = AccelPolicy(family="sdxl", teacache=False, offload="model")

# Sana-Sprint is a small distilled DiT (~1.6B / 0.6B); TeaCache-eligible, plain
# model offload fits comfortably on 12 GB. Measured 10.5 s/img @ 4.3 GB peak.
_SANA = AccelPolicy(family="sana", teacache=True, offload="model")

# FLUX.1-dev Q5_K_S. MEASURED components: transformer (GGUF Q5) 8.27 GB, T5-XXL
# text_encoder_2 9.52 GB bf16, CLIP-L text_encoder 0.25 GB, vae 0.17 GB. The
# largest single component (T5 at 9.52 GB) DOES fit the 11.63 GiB card, so the
# component-level rung needs no fp8 at all here — and skipping fp8 keeps FLUX
# BIT-EXACT against the previous posture (verified: identical artifact sha):
#   leaf-level group (was): 88.3 s @ 4.4 GB peak
#   model offload (now)   : 62.5 s @ 10.4 GB peak, same sha  <- 1.41x, free
# NOTE the headroom cost: peak rises to ~10.4 GB of 11.63 GiB. That is safe under
# ADR-076 (single-model-resident + the GPU lease) but leaves ~1.2 GB, so this
# family is the first to feel a co-tenant. fp8-casting T5 would cut peak to ~8.5
# GB, but it is NOT applied: it would forfeit bit-exactness for a family whose
# transformer is already quantized (a second lossy pass on the quality anchor),
# and the GGUF transformer must never be cast on top of its own quantization —
# note it still reports dtype=bfloat16, so only this explicit cast set (not the
# dtype guard in _apply_layerwise_fp8) keeps it safe.
_FLUX = AccelPolicy(family="flux", teacache=True, offload="model")

# Z-Image-Turbo — the family this policy was rebuilt around (2026-07-15).
# MEASURED component footprints at bf16: transformer 12.31 GB, text_encoder
# (Qwen3Model) 8.04 GB, vae 0.17 GB. The transformer ALONE exceeds the 11.63 GiB
# card, so `offload="model"` genuinely OOMs at bf16 — the original BUG B call was
# correct, and leaf-level group offload was a *correct* fix for the wrong problem:
# it made the weights fit by streaming them per-layer every step (49.3 s/img at a
# mere 4.9 GB peak — 7 GB of the card left idle to pay for PCIe traffic).
#
# fp8 storage casting attacks the actual constraint: transformer 12.31 -> ~6.2 GB
# and text_encoder 8.04 -> ~4.0 GB, which fits the component-level rung with room
# to spare. Both towers are cast because under `offload="model"` each is moved
# across PCIe once per generation, so halving BOTH halves that traffic.
#   leaf-level group (was): 49.3 s @ 4.9 GB, VQAScore 0.962
#   fp8 + model offload   : 26.3 s @ 8.2 GB, VQAScore 0.962   <- 1.87x, this entry
#   fp8(transformer only) : 31.8 s @ 8.9 GB, VQAScore 0.952
# fp8 casting is NOT bit-exact (see the module docstring's reproducibility note).
_ZIMAGE = AccelPolicy(
    family="z-image",
    teacache=True,
    offload="model",
    layerwise_fp8=("transformer", "text_encoder"),
)

# Video families (wan = Wan 2.1/2.2 + VACE, ltx = LTX-Video). Added 2026-07-15 —
# before this, neither had an entry, so both fell to accel_for()'s default
# `offload="model"` rung, which **OOMs**. MEASURED component footprints (param
# counts read off the safetensors headers):
#
# ==============  =======================  =====================  ==============
# component       wan21-1.3b               wan22-ti2v-5b          ltx-video-2b
# ==============  =======================  =====================  ==============
# text_encoder    umt5-xxl 5.68B/10.58GiB  umt5-xxl 5.68B/10.58G  T5-xxl 4.76B
# transformer     1.42B / 2.64 GiB         5.00B / 9.31 GiB       ~2B
# vae             0.13B / 0.24 GiB         0.70B / 1.31 GiB       ~0.8B
# ==============  =======================  =====================  ==============
#
# The **text encoder is the binding constraint, not the transformer** — the one
# place these families invert the image-model intuition this table was built on.
# umt5-xxl at bf16 is 10.58 GiB against an 11.63 GiB card already carrying ~0.3
# GiB of desktop, so the largest-component-resident rung dies *inside the text
# encoder* with ~20 MiB left. Both Wan tiers share that encoder, so the constraint
# is family-wide and independent of tier.
#
# **fp8 — the lever this table uses for exactly this shape of problem — is
# STRUCTURALLY unavailable on the T5/UMT5 families.** transformers'
# T5/UMT5 ``DenseGatedActDense.forward`` does ``hidden_states.to(self.wo.weight
# .dtype)``: it reads the *storage* dtype while the weight is still fp8 and casts
# the activations to fp8; the layerwise-casting hook then upcasts ``wo.weight``
# back to bf16, and the matmul dies with ``expected mat1 and mat2 to have the same
# dtype: Float8_e4m3fn != BFloat16`` (reproduced 2026-07-15). That is structural to
# the transformers T5 lineage, not a tuning error — a cast set naming
# ``text_encoder`` here would CRASH, not merely underperform. So the ladder must
# skip the fp8 rung for these families and step straight to group offload, which
# fits any tower by streaming leaves.
#
# Measured with this posture (wan21-1.3b, 832x480, 33 frames, 20 steps):
# **121.6 s, peak 1.97 GiB allocated / 4.24 GiB reserved** — a real, coherent,
# moving clip. The low peak is the known cost of the group rung (see _ZIMAGE's
# "leaves ~7 GB idle to pay for PCIe traffic"), accepted here because the cheaper
# rung does not fit at all. A per-component posture (group the text encoder, keep
# the transformer resident) would be strictly better; AccelPolicy cannot express
# it today — the recommended follow-up.
_WAN = AccelPolicy(
    family="wan", offload="group", group_offload_type="leaf_level", group_use_stream=True
)
_LTX = AccelPolicy(
    family="ltx", offload="group", group_offload_type="leaf_level", group_use_stream=True
)

_FAMILY_POLICY: dict[str, AccelPolicy] = {
    "sdxl": _SDXL,
    "sd15": _SDXL,
    "flux": _FLUX,
    # SD3 is a DiT with a T5-XXL tower like Flux, but its transformer is NOT
    # pre-quantized, so it does not inherit Flux's GGUF-shaped cast set. Untested
    # on this box (no SD3 arm in EXP-080) — it keeps the conservative group rung
    # rather than inheriting a posture nothing has measured.
    "sd3": AccelPolicy(family="sd3", teacache=True, offload="group"),
    "sana": _SANA,
    "z-image": _ZIMAGE,
    "wan": _WAN,
    "ltx": _LTX,
}


def accel_for(family: str) -> AccelPolicy:
    """Return the :class:`AccelPolicy` for ``family`` (safe default if unknown).

    An unknown family gets a conservative DiT-off, cpu-offload-on posture — the
    posture that fits the widest range of models on 12 GB without assuming a
    caching hook the pipeline may not have, and without assuming an fp8 cast set
    nobody has measured for it.
    """
    key = family.strip().lower()
    return _FAMILY_POLICY.get(key, AccelPolicy(family=key, teacache=key in _DIT_FAMILIES))


def supports_teacache() -> bool:
    """True iff the installed diffusers exposes a first-party TeaCache hook.

    diffusers 0.39 does not ship one, so this returns False there and the backend
    skips the (unavailable) cache rather than erroring. Kept as a probe so a later
    diffusers bump that adds the hook lights it up without a call-site change.
    """
    try:
        import diffusers  # pyright: ignore[reportMissingImports]

        return hasattr(diffusers, "apply_teacache") or hasattr(diffusers, "TeaCacheConfig")
    except ImportError:  # pragma: no cover - torch-less gate never calls this
        return False


def _apply_group_offload(pipe: DiffusionPipeline, policy: AccelPolicy) -> bool:
    """Enable diffusers group offloading on ``pipe`` per ``policy``; return success.

    Pipeline-level ``enable_group_offload`` group-offloads *every* model component
    (transformer + text-encoder + VAE), which is what a family like Z-Image needs:
    its transformer alone fills the card, and its text-encoder is multi-GB too.

    ``onload_device`` is passed as the string ``"cuda"`` (diffusers coerces it) so
    this stays importable in the torch-less gate — no ``import torch`` here.
    Returns ``False`` (rather than raising) if the pipeline lacks the method or the
    installed diffusers rejects the kwargs, so the caller can fall back to model
    offload — the policy is an optimization, not a correctness gate.
    """
    if not hasattr(pipe, "enable_group_offload"):
        return False
    kwargs: dict[str, Any] = {
        "onload_device": "cuda",
        "offload_type": policy.group_offload_type,
        "use_stream": policy.group_use_stream,
    }
    if policy.group_num_blocks is not None:
        kwargs["num_blocks_per_group"] = policy.group_num_blocks
    if policy.group_to_disk_path is not None:
        kwargs["offload_to_disk_path"] = policy.group_to_disk_path
    try:
        pipe.enable_group_offload(**kwargs)
    except (TypeError, ValueError, RuntimeError):
        return False
    return True


#: Layers left in compute dtype when fp8-casting a *transformers* text tower by
#: hand. A transformers model carries no ``_skip_layerwise_casting_patterns``, so
#: diffusers' ``"auto"`` would skip *nothing* — these names are supplied instead.
#:
#: Normalization + embedding layers are both precision-critical (fp8 rounding
#: there shows up as visible drift) and, for embeddings, outright fatal: an fp8
#: embedding makes the lookup return fp8, and the first op that mixes it with a
#: float activation dies on ``RuntimeError: Promotion for Float8 Types is not
#: supported``. That is not hypothetical — it is exactly how T5-XXL failed here
#: on 2026-07-15, because T5 names its embedding ``shared`` rather than
#: ``embed_tokens``. Hence the deliberately broad embedding coverage: a *missed*
#: embedding name is a crash, not a slow path.
_TRANSFORMERS_SKIP_PATTERN: tuple[str, ...] = (
    "norm",
    "embed_tokens",
    "embeddings",
    "shared",  # T5's embedding (FLUX text_encoder_2)
    "wte",
    "rotary",
    "lm_head",
)


def _apply_layerwise_fp8(pipe: DiffusionPipeline, policy: AccelPolicy) -> list[str]:
    """fp8-cast the weight-bearing components of ``pipe``; return those cast.

    **Storage**, not compute: weights sit in ``float8_e4m3fn`` in VRAM and are
    upcast per-layer to the component's original compute dtype on the fly. That
    is why this is a win on Ampere **sm_86 despite it having no FP8 tensor
    cores** — no fp8 math is ever issued, only fp8 *residency* (roughly halving
    a bf16 tower). ``compute_dtype`` is read back off the component itself
    (``comp.dtype``, i.e. the ``torch_dtype`` the backend loaded it with) rather
    than re-derived here, so this module keeps its family dtype table out.

    Two dispatch paths, because a pipeline mixes model lineages. A diffusers
    ``ModelMixin`` (the DiT/UNet) exempts its own precision-critical layers via
    ``_skip_layerwise_casting_patterns`` and we do not override that. A
    *transformers* tower (Z-Image's text encoder is a ``Qwen3Model``; FLUX's is a
    ``T5EncoderModel``) has no such attribute, so diffusers' ``"auto"`` would skip
    **nothing** — those get :data:`_TRANSFORMERS_SKIP_PATTERN` supplied by hand.

    Note the dtype guard below does NOT detect an already-quantized tower: a GGUF
    transformer still reports ``dtype=bfloat16``. Only the per-family cast set in
    the policy table keeps a double-quantization off the table.

    ``torch`` is imported lazily *inside* the function so the module stays
    importable in the torch-less gate venv. Best-effort: a component that
    rejects the cast is skipped rather than raising — posture is an
    optimization, never a correctness gate.
    """
    if not policy.layerwise_fp8:
        return []
    try:
        import torch
    except ImportError:  # pragma: no cover - torch-less gate never calls this
        return []

    # Local aliases: torch's dtypes are re-exports pyright refuses to see through
    # (the repo-wide reportPrivateImportUsage convention).
    fp8 = torch.float8_e4m3fn  # pyright: ignore[reportPrivateImportUsage]
    bf16 = torch.bfloat16  # pyright: ignore[reportPrivateImportUsage]
    fp16 = torch.float16  # pyright: ignore[reportPrivateImportUsage]

    cast: list[str] = []
    for name in policy.layerwise_fp8:
        comp = getattr(pipe, name, None)
        if comp is None:
            continue
        compute_dtype = getattr(comp, "dtype", None)
        if compute_dtype is None or compute_dtype not in (bf16, fp16):
            continue  # an unexpected dtype — leave it alone
        try:
            if hasattr(comp, "enable_layerwise_casting"):
                # diffusers ModelMixin (the DiT/UNet, the VAE): honours the model's
                # own _skip_layerwise_casting_patterns.
                comp.enable_layerwise_casting(storage_dtype=fp8, compute_dtype=compute_dtype)
            else:
                # A *transformers* tower (Z-Image's text encoder is a Qwen3Model,
                # not a ModelMixin) — same hook, applied generically. It carries no
                # _skip_layerwise_casting_patterns, so "auto" would skip nothing;
                # name the precision-critical layers explicitly instead.
                from diffusers.hooks import (  # pyright: ignore[reportMissingImports]
                    apply_layerwise_casting,
                )

                apply_layerwise_casting(
                    comp,
                    storage_dtype=fp8,
                    compute_dtype=compute_dtype,
                    skip_modules_pattern=_TRANSFORMERS_SKIP_PATTERN,
                )
        except (TypeError, ValueError, RuntimeError, NotImplementedError, ImportError):
            continue
        cast.append(name)
    return cast


def _enable_vae_saver(pipe: DiffusionPipeline, *, pipe_method: str, vae_method: str) -> str | None:
    """Enable one VAE memory saver; return the applied step's label, else ``None``.

    Tries the **pipeline-level** convenience shim first (``pipe.enable_vae_tiling``),
    then falls back to the same lever on the **VAE component itself**
    (``pipe.vae.enable_tiling``).

    The fallback is not cosmetic. The pipeline shims are defined only on the image
    pipelines: ``WanPipeline``, ``WanImageToVideoPipeline`` and ``LTXPipeline``
    define **neither** (verified against the installed diffusers 0.39), so a plain
    ``hasattr(pipe, "enable_vae_tiling")`` guard silently skipped the single biggest
    VRAM lever the video decode has — the temporal VAE decodes every frame at once,
    and an untiled 33-frame 832x480 decode tries to allocate **7.71 GiB in one
    block** and OOMs *after sampling has already succeeded* (reproduced
    2026-07-15), the most expensive possible place to fail. The video VAEs
    (``AutoencoderKLWan``, ``AutoencoderKLLTXVideo``) do carry the component-level
    ``enable_tiling()`` / ``enable_slicing()``, so reaching past the missing shim
    fixes it.

    Best-effort like every other step here: a pipeline/VAE exposing neither method
    simply skips. The returned label distinguishes the two routes so the applied
    list stays honest about which one ran.
    """
    fn = getattr(pipe, pipe_method, None)
    if callable(fn):
        fn()
        return pipe_method.removeprefix("enable_")
    vae = getattr(pipe, "vae", None)
    vae_fn = getattr(vae, vae_method, None) if vae is not None else None
    if callable(vae_fn):
        try:
            vae_fn()
        except (RuntimeError, ValueError, TypeError):  # pragma: no cover - defensive
            return None
        return f"vae_component:{vae_method.removeprefix('enable_')}"
    return None


def _make_resident(pipe: DiffusionPipeline) -> bool:
    """Move the whole pipeline onto the card for the ``offload="none"`` posture.

    The backend never calls ``.to("cuda")`` itself (an offload posture installs
    accelerate hooks that a later ``.to()`` must not fight), so without this the
    ``"none"`` posture would silently leave the pipeline on CPU and *sample on
    the CPU* — correct output, catastrophic latency. Owning residency here keeps
    the policy self-contained and the call site free of posture logic.
    """
    if not hasattr(pipe, "to"):
        return False
    try:
        pipe.to("cuda")
    except (RuntimeError, ValueError, TypeError):
        return False
    return True


def apply_accel(pipe: DiffusionPipeline, policy: AccelPolicy) -> list[str]:
    """Apply ``policy`` to ``pipe`` in place; return the list of steps that ran.

    Every step is best-effort and guarded: a pipeline that lacks a given method
    simply skips it. The VAE savers additionally fall back from the pipeline-level
    shim to the VAE component itself (:func:`_enable_vae_saver`) — the video
    pipelines define no ``enable_vae_tiling``, and skipping it there OOMs the
    decode. Offload is applied *last*
    because ``enable_model_cpu_offload`` / group hooks install accelerate hooks
    that later ``.to(device)`` calls must not fight — the backend never calls
    ``.to("cuda")`` when an offload posture is on. A ``"group"`` posture that the
    pipeline can't honour falls back to model offload. Returns the applied-step
    names for logging / the peak-VRAM debug capture.
    """
    applied: list[str] = []

    if policy.vae_slicing:
        step = _enable_vae_saver(
            pipe, pipe_method="enable_vae_slicing", vae_method="enable_slicing"
        )
        if step is not None:
            applied.append(step)
    if policy.vae_tiling:
        step = _enable_vae_saver(pipe, pipe_method="enable_vae_tiling", vae_method="enable_tiling")
        if step is not None:
            applied.append(step)

    if policy.teacache and supports_teacache():
        # Only reachable on a diffusers that ships the hook; 0.39 does not, so
        # this is a forward-compatible no-op today.
        applied.append("teacache")

    # fp8 storage casting before any residency/offload hook: it rewrites the
    # weights in place, so it must land while they are still plain modules.
    for name in _apply_layerwise_fp8(pipe, policy):
        applied.append(f"layerwise_fp8:{name}")

    # Offload posture last (installs accelerate/group hooks).
    if policy.offload == "group":
        if _apply_group_offload(pipe, policy):
            applied.append("group_offload")
        elif hasattr(pipe, "enable_model_cpu_offload"):  # fall back if group unsupported
            pipe.enable_model_cpu_offload()
            applied.append("cpu_offload")
    elif policy.offload == "model" and hasattr(pipe, "enable_model_cpu_offload"):
        pipe.enable_model_cpu_offload()
        applied.append("cpu_offload")
    elif policy.offload == "none" and _make_resident(pipe):
        applied.append("resident_cuda")

    return applied
