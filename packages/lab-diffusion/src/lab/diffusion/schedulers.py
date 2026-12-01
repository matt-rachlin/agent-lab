"""Sampler / scheduler policy table by model family (acceleration.md §2).

The right ODE/SDE solver depends on the model's training regime, not taste:

* **UNet models (SD1.5 / SDXL):** ``DPM++ 2M Karras`` at 20-30 steps is the
  industry-standard quality/speed pick (``DPMSolverMultistepScheduler`` +
  ``use_karras_sigmas=True``, ``algorithm_type="dpmsolver++"``).
* **Distilled UNet (DMD2 / LCM):** the LCM scheduler at 4-8 steps, CFG ~1.0.
  Lightning / Hyper distills pair with Euler or TCD.
* **Flow-matching models (Flux, SD3.x, Sana):** rectified-flow, NOT DDPM — use
  ``FlowMatchEulerDiscreteScheduler``. Karras-noise DPM schedulers are for the
  UNet/eps world and are mismatched here.

This module is **pure policy data** — it names diffusers scheduler classes as
strings and returns a :class:`SchedulerPolicy` descriptor. The single runtime
function :func:`apply_scheduler` imports diffusers lazily (inside the function)
so the module stays importable in the torch-less gate venv. The mapping is keyed
on the registry ``family`` field plus a distill hint, so a new model family is a
one-line table addition, not a call-site change.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - typing only, never imported at runtime in the gate
    from diffusers import DiffusionPipeline  # pyright: ignore[reportMissingImports]

__all__ = [
    "DEFAULT_STEPS",
    "SchedulerPolicy",
    "apply_scheduler",
    "scheduler_for",
]


@dataclass(frozen=True, slots=True)
class SchedulerPolicy:
    """A resolved scheduler choice for one model family.

    Attributes:
        scheduler_class: the diffusers scheduler class name to instantiate from
            the pipeline's existing scheduler config
            (``<cls>.from_config(pipe.scheduler.config, **config_overrides)``).
            ``None`` is a sentinel meaning **keep the pipeline's own default
            scheduler** (no swap) — required for families whose distilled sampler
            is a bespoke class the pipeline call is coupled to (e.g. Sana-Sprint's
            ``SCMScheduler``, whose ``set_timesteps`` takes ``max_timesteps`` that
            a generic ``FlowMatchEulerDiscreteScheduler`` rejects).
        config_overrides: kwargs merged into ``from_config`` (e.g.
            ``use_karras_sigmas=True``).
        default_steps: the family's default inference-step count when the request
            does not pin one.
        default_guidance: default classifier-free-guidance scale (distills want
            ~1.0; UNet wants ~5-7; flow models vary).
        regime: human-readable training regime for logging/debugging.
    """

    scheduler_class: str | None
    default_steps: int
    default_guidance: float
    regime: str
    config_overrides: dict[str, Any] = field(default_factory=dict)


#: Fallback step counts when a family is unknown and the request pins nothing.
DEFAULT_STEPS: int = 20

# ── Family policy table ──────────────────────────────────────────────────────
# Keyed on the registry `family` value (see the per-model YAMLs). A distilled
# variant is selected separately via `scheduler_for(..., distill=...)`.
_UNET_DPM = SchedulerPolicy(
    scheduler_class="DPMSolverMultistepScheduler",
    default_steps=25,
    default_guidance=6.0,
    regime="unet-eps (DPM++ 2M Karras)",
    config_overrides={"use_karras_sigmas": True, "algorithm_type": "dpmsolver++"},
)

_FLOW_EULER = SchedulerPolicy(
    scheduler_class="FlowMatchEulerDiscreteScheduler",
    default_steps=20,
    default_guidance=3.5,
    regime="rectified-flow (FlowMatchEuler)",
)

# Z-Image-Turbo is a distilled flow model: few-step, low guidance, and its stock
# scheduler *is* FlowMatchEulerDiscreteScheduler — so the swap is a config-preserving
# no-op re-instantiation, which is safe.
_FLOW_DISTILL = SchedulerPolicy(
    scheduler_class="FlowMatchEulerDiscreteScheduler",
    default_steps=4,
    default_guidance=1.0,
    regime="distilled rectified-flow (FlowMatchEuler, few-step)",
)

# Sana-Sprint is a continuous-time consistency (SCM / TrigFlow) distill: its
# SanaSprintPipeline.__call__ passes ``max_timesteps`` straight into its bespoke
# ``SCMScheduler.set_timesteps`` — a generic FlowMatchEuler rejects that kwarg
# (BUG A, 2026-07-15). So this family KEEPS its pipeline-default scheduler (no
# swap); the sentinel ``scheduler_class=None`` tells :func:`apply_scheduler` not
# to touch it. Steps/guidance still come from here (native defaults: 2 steps,
# guidance 4.5).
_SANA_SPRINT = SchedulerPolicy(
    scheduler_class=None,
    default_steps=2,
    default_guidance=4.5,
    regime="Sana-Sprint SCM/TrigFlow distill (pipeline-default scheduler, no swap)",
)

# Wan 2.1 / 2.2 (+ VACE). Ships a native ``UniPCMultistepScheduler`` configured
# ``prediction_type="flow_prediction"``, ``use_flow_sigmas=True``,
# **``flow_shift=5.0``** — and flow_shift is the single most quality-critical
# sampling knob on Wan. The generic _FLOW_EULER swap SILENTLY DROPS it
# (FlowMatchEulerDiscreteScheduler names it ``shift`` and defaults it to 1.0), so
# Wan takes the same no-swap route as Sana-Sprint via the ``scheduler_class=None``
# sentinel. guidance 5.0 is the Wan diffusers example's T2V value at 480p; the
# _FLOW_EULER default of 3.5 is a Flux/SD3 *image*-model number that visibly
# under-drives prompt adherence here.
_WAN = SchedulerPolicy(
    scheduler_class=None,
    default_steps=20,
    default_guidance=5.0,
    regime="Wan flow-matching (native UniPC, flow_shift=5.0 — pipeline-default scheduler, no swap)",
)

# LTX-Video 2B **distilled**. Trained for CFG-free sampling, so guidance is 1.0:
# any CFG > 1 on a distill both doubles the cost (an uncond pass) and degrades the
# output — 3.5 was simply wrong. ~8 steps is the Lightricks recipe (the checkpoint's
# own ``allowed_inference_steps`` metadata pins an 8-sigma schedule), and the
# 20-step _FLOW_EULER default would erase the family's entire reason to exist.
# Keeps its shipped scheduler (the exact one the distill was trained against).
#
# NOTE the 8 steps here land on diffusers 0.39's generic linear sigma schedule
# (``np.linspace(1.0, 1/steps, steps)`` + the pipeline's resolution-dependent
# ``mu`` shift), which is close to but not identical to the distill's trained
# sigmas: ``LTXPipeline.__call__`` builds its own sigmas unconditionally and
# ``retrieve_timesteps`` rejects passing both, so the public ``timesteps=`` seam is
# unreachable on 0.39. Recorded so the gap stays visible rather than folklore.
_LTX_DISTILL = SchedulerPolicy(
    scheduler_class=None,
    default_steps=8,
    default_guidance=1.0,
    regime="LTX-Video 2B distilled (CFG-free, 8-step; pipeline-default scheduler, no swap)",
)

_FAMILY_POLICY: dict[str, SchedulerPolicy] = {
    "sdxl": _UNET_DPM,
    "sd15": _UNET_DPM,
    "flux": _FLOW_EULER,
    "sd3": _FLOW_EULER,
    "sana": _SANA_SPRINT,  # keep native SCMScheduler (no swap) — BUG A fix
    "z-image": _FLOW_DISTILL,  # Z-Image-Turbo is a distilled flow model
    "wan": _WAN,  # keep native UniPC (flow_shift=5.0) — no swap
    "ltx": _LTX_DISTILL,  # CFG-free 8-step distill — no swap
}

# Distilled UNet LoRAs (applied on top of an SDXL base) want their own scheduler.
_DISTILL_POLICY: dict[str, SchedulerPolicy] = {
    "dmd2": SchedulerPolicy(
        scheduler_class="LCMScheduler",
        default_steps=4,
        default_guidance=1.0,
        regime="DMD2 4-step distill (LCM scheduler, CFG~1)",
    ),
    "lcm": SchedulerPolicy(
        scheduler_class="LCMScheduler",
        default_steps=6,
        default_guidance=1.0,
        regime="LCM distill",
    ),
    "hyper": SchedulerPolicy(
        scheduler_class="TCDScheduler",
        default_steps=4,
        default_guidance=1.0,
        regime="Hyper-SD 4-step distill (TCD scheduler)",
    ),
    "lightning": SchedulerPolicy(
        scheduler_class="EulerDiscreteScheduler",
        default_steps=4,
        default_guidance=1.0,
        regime="SDXL-Lightning distill (Euler, sgm_uniform)",
        config_overrides={"timestep_spacing": "trailing"},
    ),
}


def scheduler_for(family: str, *, distill: str | None = None) -> SchedulerPolicy:
    """Return the :class:`SchedulerPolicy` for ``family`` (+ optional distill).

    ``distill`` names an applied distillation LoRA (``dmd2`` / ``lcm`` /
    ``hyper`` / ``lightning``); when set, its scheduler wins over the base family
    (a 4-step DMD2 SDXL run uses the LCM scheduler, not DPM++). An unknown family
    falls back to the flow-matching Euler policy — the safe default for the
    2025-26 model wave, which is overwhelmingly rectified-flow.
    """
    if distill is not None:
        key = distill.strip().lower()
        if key in _DISTILL_POLICY:
            return _DISTILL_POLICY[key]
    return _FAMILY_POLICY.get(family.strip().lower(), _FLOW_EULER)


def apply_scheduler(pipe: DiffusionPipeline, policy: SchedulerPolicy) -> None:
    """Swap ``pipe``'s scheduler to ``policy`` in place (runtime; imports diffusers).

    Instantiates ``policy.scheduler_class`` from the pipeline's existing scheduler
    config (preserving prediction type, betas, etc.) with ``config_overrides``
    merged in, and assigns it back onto the pipeline. A ``scheduler_class`` of
    ``None`` is the explicit no-swap sentinel — the pipeline's bespoke default is
    kept (Sana-Sprint's SCMScheduler). A pipeline whose named scheduler class is
    unknown to the installed diffusers is likewise left untouched (the pipeline's
    own default is used) rather than raising — the policy is an optimization, not
    a correctness gate.
    """
    if policy.scheduler_class is None:  # no-swap sentinel: keep the pipeline default
        return

    import diffusers  # pyright: ignore[reportMissingImports]

    cls = getattr(diffusers, policy.scheduler_class, None)
    if cls is None:  # installed diffusers lacks this scheduler; keep the default
        return
    pipe.scheduler = cls.from_config(pipe.scheduler.config, **policy.config_overrides)
