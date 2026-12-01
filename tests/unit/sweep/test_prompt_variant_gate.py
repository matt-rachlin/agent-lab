"""Pins the prompt-variant sweep gate per 2026-06-15 audit P7.12 (A2 §F8)."""

from __future__ import annotations

from lab.sweep.config import (
    ExperimentRef,
    RunConfig,
    SweepConfig,
    TaskRef,
)
from lab.sweep.preflight import check_prompt_variants


def _cfg(**overrides: object) -> SweepConfig:
    base = SweepConfig(
        experiment=ExperimentRef(slug="EXP-TEST"),
        tasks=TaskRef(suite="bfcl-v3-ast"),
        models=["ollama_chat/qwen3:4b"],
        configs=[RunConfig(name="default")],
        seeds=[1, 2, 3, 4, 5, 6, 7, 8],
    )
    for k, v in overrides.items():
        setattr(base, k, v)
    return base


def test_warn_fires_for_importance_7_without_variants() -> None:
    cfg = _cfg(target_importance=7)
    warnings = check_prompt_variants(cfg)
    assert len(warnings) == 1
    assert "[preflight WARN]" in warnings[0]
    assert "prompt_variants" in warnings[0]
    assert "F-013" in warnings[0]


def test_warn_fires_for_importance_8_with_too_few_variants() -> None:
    cfg = _cfg(target_importance=8, prompt_variants=["only one", "two"])
    warnings = check_prompt_variants(cfg)
    assert len(warnings) == 1
    assert "prompt_variants" in warnings[0]


def test_no_warn_when_variants_sufficient() -> None:
    cfg = _cfg(
        target_importance=8,
        prompt_variants=[
            "variant A",
            "variant B",
            "variant C",
        ],
    )
    assert check_prompt_variants(cfg) == []


def test_no_warn_when_importance_below_threshold() -> None:
    cfg = _cfg(target_importance=5)
    assert check_prompt_variants(cfg) == []


def test_no_warn_when_importance_missing() -> None:
    cfg = _cfg()
    assert check_prompt_variants(cfg) == []


def test_exception_bypasses_gate() -> None:
    cfg = _cfg(
        target_importance=9,
        prompt_robustness_exception="confirmation pass — battery already ran",
    )
    warnings = check_prompt_variants(cfg)
    # Bypass emits an informational note, NOT a WARN.
    assert len(warnings) == 1
    assert "bypassed via exception" in warnings[0]
    assert "[preflight WARN]" not in warnings[0]


def test_importance_field_fallback() -> None:
    """Sweep YAMLs may write `importance:` instead of `target_importance:`."""
    cfg = _cfg(importance=7)
    warnings = check_prompt_variants(cfg)
    assert len(warnings) == 1


def test_bfcl_prompt_variants_canonical_module() -> None:
    """The shared BFCL variant list is the F-013 reference set."""
    from lab.core.prompt_variants import BFCL_SYSTEM_PROMPT_VARIANTS

    assert len(BFCL_SYSTEM_PROMPT_VARIANTS) >= 3
    # The bfcl_battery module imports the canonical name.
    from lab.eval.bfcl_battery import _VARIANTS as battery_variants

    assert battery_variants is BFCL_SYSTEM_PROMPT_VARIANTS
