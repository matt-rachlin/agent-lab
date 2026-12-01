"""GenerationRequest / GenerationResult validation tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from lab.diffusion.request import (
    ControlSignal,
    GenerationRequest,
    GenerationResult,
    Intent,
    JobState,
    Modality,
)
from pydantic import ValidationError


def test_valid_request_defaults() -> None:
    req = GenerationRequest(prompt="a red cube on grass")
    assert req.modality is Modality.IMAGE
    assert req.intent is Intent.INTERNAL
    assert req.consent_real_person is False
    assert req.seeds == []
    assert req.refs == []


def test_full_request() -> None:
    req = GenerationRequest(
        modality=Modality.IMAGE,
        prompt="hero shot",
        negative_prompt="blurry",
        refs=[Path("/home/user/ref.png")],
        control_signals=[ControlSignal(kind="canny", path=Path("/home/user/edge.png"), weight=0.8)],
        seeds=[1, 2, 3],
        steps=20,
        width=1024,
        height=1024,
        backend="diffusers_local",
        model_id="z-image-turbo",
        intent=Intent.COMMERCIAL,
        consent_real_person=True,
    )
    assert req.seeds == [1, 2, 3]
    assert req.control_signals[0].kind == "canny"


def test_empty_prompt_rejected() -> None:
    with pytest.raises(ValidationError):
        GenerationRequest(prompt="   ")


def test_negative_seed_rejected() -> None:
    with pytest.raises(ValidationError):
        GenerationRequest(prompt="x", seeds=[-1])


def test_nonpositive_steps_rejected() -> None:
    with pytest.raises(ValidationError):
        GenerationRequest(prompt="x", steps=0)


def test_nonpositive_size_rejected() -> None:
    with pytest.raises(ValidationError):
        GenerationRequest(prompt="x", width=-8)


def test_control_signal_weight_bounds() -> None:
    with pytest.raises(ValidationError):
        ControlSignal(kind="depth", path=Path("/home/user/d.png"), weight=5.0)
    with pytest.raises(ValidationError):
        ControlSignal(kind="", path=Path("/home/user/d.png"))


def test_result_shape() -> None:
    res = GenerationResult(
        job_id="job-1",
        status=JobState.SUCCEEDED,
        model_id="z-image-turbo",
        backend="diffusers_local",
        seeds=[7],
        artifact_shas=["deadbeef"],
        gpu_lease_held_ms=1234,
    )
    assert res.status is JobState.SUCCEEDED
    assert res.cost_usd is None
    assert res.artifact_shas == ["deadbeef"]
