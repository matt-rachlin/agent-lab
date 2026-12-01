"""Scheduler policy-table tests (acceleration.md §2). Pure, CPU-only, no torch."""

from __future__ import annotations

from lab.diffusion.schedulers import SchedulerPolicy, apply_scheduler, scheduler_for


def test_unet_family_gets_dpm_karras() -> None:
    policy = scheduler_for("sdxl")
    assert policy.scheduler_class == "DPMSolverMultistepScheduler"
    assert policy.config_overrides.get("use_karras_sigmas") is True
    assert policy.default_steps >= 20


def test_flow_family_gets_flow_match_euler() -> None:
    policy = scheduler_for("flux")
    assert policy.scheduler_class == "FlowMatchEulerDiscreteScheduler"
    assert policy.config_overrides == {}


def test_zimage_distilled_flow_is_few_step_flow_euler() -> None:
    # Z-Image-Turbo's stock scheduler *is* FlowMatchEuler, so the swap is a safe
    # config-preserving no-op re-instantiation.
    policy = scheduler_for("z-image")
    assert policy.scheduler_class == "FlowMatchEulerDiscreteScheduler"
    assert policy.default_steps <= 8
    assert policy.default_guidance <= 1.5


def test_sana_sprint_keeps_pipeline_default_scheduler() -> None:
    # BUG A (2026-07-15): Sana-Sprint's SanaSprintPipeline is coupled to its
    # bespoke SCMScheduler (set_timesteps takes max_timesteps). Swapping in a
    # generic FlowMatchEulerDiscreteScheduler raises a TypeError at generate time.
    # The policy must pin the no-swap sentinel (scheduler_class is None) so
    # apply_scheduler leaves the pipeline's native scheduler in place.
    policy = scheduler_for("sana")
    assert policy.scheduler_class is None  # no-swap sentinel
    assert policy.default_steps <= 4
    assert policy.default_guidance > 0


def test_distill_hint_overrides_family() -> None:
    # A DMD2 distill LoRA on an SDXL base uses the LCM scheduler, not DPM++.
    policy = scheduler_for("sdxl", distill="dmd2")
    assert policy.scheduler_class == "LCMScheduler"
    assert policy.default_steps == 4
    assert policy.default_guidance == 1.0


def test_hyper_and_lightning_distills() -> None:
    assert scheduler_for("sdxl", distill="hyper").scheduler_class == "TCDScheduler"
    assert scheduler_for("sdxl", distill="lightning").scheduler_class == "EulerDiscreteScheduler"


def test_unknown_family_falls_back_to_flow_euler() -> None:
    policy = scheduler_for("totally-new-model")
    assert isinstance(policy, SchedulerPolicy)
    assert policy.scheduler_class == "FlowMatchEulerDiscreteScheduler"


def test_unknown_distill_falls_through_to_family() -> None:
    # An unrecognised distill hint must not mask the family policy.
    policy = scheduler_for("sdxl", distill="nonexistent")
    assert policy.scheduler_class == "DPMSolverMultistepScheduler"


class _SchedSpyPipe:
    """A pipe whose scheduler attribute must stay untouched for a no-swap policy."""

    def __init__(self) -> None:
        self.scheduler = object()


def test_apply_scheduler_no_swap_sentinel_leaves_pipeline_default() -> None:
    # A None scheduler_class must return before importing diffusers or touching
    # the pipe (torch-less-safe): the Sana-Sprint no-swap path.
    pipe = _SchedSpyPipe()
    original = pipe.scheduler
    policy = scheduler_for("sana")
    assert policy.scheduler_class is None
    apply_scheduler(pipe, policy)  # must not raise / must not swap
    assert pipe.scheduler is original
