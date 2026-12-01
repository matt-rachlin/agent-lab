"""Pins the model_pin warn-only behavior per 2026-06-15 audit P3.8."""

from __future__ import annotations

from lab.sweep.config import (
    ExperimentRef,
    ModelDefaults,
    ModelPin,
    RunConfig,
    SweepConfig,
    TaskRef,
)
from lab.sweep.preflight import check_model_pin


def _bare_cfg() -> SweepConfig:
    return SweepConfig(
        experiment=ExperimentRef(slug="EXP-TEST"),
        tasks=TaskRef(suite="hard"),
        models=["ollama_chat/qwen3:4b"],
        configs=[RunConfig(name="default")],
        seeds=[0],
    )


def _pinned_cfg() -> SweepConfig:
    cfg = _bare_cfg()
    cfg.model_defaults = {
        "ollama_chat/qwen3:4b": ModelDefaults(
            model_pin=ModelPin(
                litellm_name="ollama_chat/qwen3:4b",
                artifact_sha="sha256:abc",
                quantization="Q4_K_M",
                chat_template_sha="sha256:tmpl",
                system_prompt_sha="sha256:sys",
            ),
        ),
    }
    return cfg


def test_missing_pin_yields_warning_not_error() -> None:
    cfg = _bare_cfg()
    warnings = check_model_pin(cfg)
    # Warn-only: returns a list (never raises) and the list is non-empty.
    assert isinstance(warnings, list)
    assert warnings, "expected at least one warning for unpinned sweep"
    assert any("no model_pin" in w for w in warnings)


def test_partial_pin_yields_per_field_warnings() -> None:
    cfg = _bare_cfg()
    cfg.model_defaults = {
        "ollama_chat/qwen3:4b": ModelDefaults(
            model_pin=ModelPin(artifact_sha="sha256:abc"),  # missing other 3
        ),
    }
    warnings = check_model_pin(cfg)
    # The pin exists, but 3 required fields are absent → 3 warnings.
    assert len(warnings) == 3
    assert all("missing model_pin." in w for w in warnings)
    assert any("quantization" in w for w in warnings)
    assert any("chat_template_sha" in w for w in warnings)
    assert any("system_prompt_sha" in w for w in warnings)


def test_pinned_sweep_no_warnings() -> None:
    warnings = check_model_pin(_pinned_cfg())
    assert warnings == []


def test_model_pin_field_optional_on_existing_yaml() -> None:
    """A sweep YAML lacking model_pin must still validate (back-compat)."""
    cfg = _bare_cfg()
    assert cfg.model_defaults == {}
    # ModelDefaults without model_pin must also validate.
    md = ModelDefaults()
    assert md.model_pin is None
