"""Stub test for the FROZEN constraint-battery driver contract (lane 2a.2).

Pins importability + signature/type shape + the self-consistency of the
statistical goldens against the ALREADY-FROZEN verdict logic. It does NOT
exercise the driver bodies (they are ``NotImplementedError`` stubs until 2b.1);
the codex implementation adds the golden-reproduction tests against
``battery_result_from_cells``.
"""

from __future__ import annotations

import inspect
from dataclasses import fields

import pytest

from lab.eval import constraint_battery_contract as cbc
from lab.platform.verifier import BatteryConfig, BatteryResult, verdict


def test_public_surface_importable() -> None:
    for name in cbc.__all__:
        assert hasattr(cbc, name), f"missing exported symbol {name!r}"


def test_variants_meet_floor() -> None:
    # >= 5 prompt variants (BatteryConfig.min_prompt_variants).
    assert len(cbc.CONSTRAINT_SYSTEM_PROMPT_VARIANTS) >= BatteryConfig().min_prompt_variants


def test_default_anchors_meet_floor() -> None:
    cfg = BatteryConfig()
    anchors = cbc.DEFAULT_CONSTRAINT_ANCHORS
    assert len(anchors) >= cfg.min_classes
    for cls, models in anchors.items():
        assert len(models) >= cfg.min_anchors_per_class, cls


def test_cell_struct_fields() -> None:
    cell_fields = {f.name for f in fields(cbc.ConstraintCell)}
    assert {
        "seed",
        "variant_index",
        "task_slug",
        "kind",
        "n_confirmed_violations",
        "n_ambiguous",
        "resolved_call_rate",
        "secondary_violated",
        "infra_error",
    } <= cell_fields
    anchor_fields = {f.name for f in fields(cbc.ConstraintAnchorCell)}
    assert {
        "model_class",
        "model",
        "resolved_call_rate",
        "planted_violation_flagged",
    } <= anchor_fields


def test_run_constraint_battery_signature() -> None:
    sig = inspect.signature(cbc.run_constraint_battery)
    assert set(sig.parameters) == {
        "subject",
        "subject_scaffold",
        "anchors_by_class",
        "suite",
        "n_tasks",
        "seeds",
        "variants",
        "cfg",
    }
    # All params are keyword-only, mirroring run_bfcl_battery.
    assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in sig.parameters.values())


def test_aggregation_and_runner_are_contract_stubs() -> None:
    # Bodies must not be implemented in the contract file.
    with pytest.raises(NotImplementedError):
        cbc.battery_result_from_cells(subject_cells=[], anchor_cells=[], anchors_by_class={})
    with pytest.raises(NotImplementedError):
        cbc.make_constraint_battery_runner()


def test_goldens_present_and_shaped() -> None:
    assert len(cbc.STATISTICAL_GOLDENS) >= 3
    names = {g.name for g in cbc.STATISTICAL_GOLDENS}
    # The five canonical worked examples the implementation must reproduce.
    assert {
        "clean_holds",
        "seed_unstable_artefact",
        "regrader_disagree_false_clean",
        "coverage_short_inconclusive",
        "anchor_scannability_collapse",
    } <= names
    for g in cbc.STATISTICAL_GOLDENS:
        assert isinstance(g.result, BatteryResult)
        assert g.verdict_outcome in {"holds", "artefact-suspected", "inconclusive"}


def test_goldens_self_consistent_with_frozen_verdict() -> None:
    # Runs against the already-frozen verifier: each golden's declared outcome
    # must equal what verdict() actually returns for its BatteryResult. This is
    # the load-bearing check that the contract's numbers are internally correct
    # BEFORE any driver body exists.
    for g in cbc.STATISTICAL_GOLDENS:
        assert verdict(g.result).outcome == g.verdict_outcome, g.name
