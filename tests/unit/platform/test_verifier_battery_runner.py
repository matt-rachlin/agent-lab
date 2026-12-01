"""Tests for the conservative DB battery runner (audit X-2).

The critical guarantee: the generic runner can NEVER on its own certify a
candidate to `verified` — a false certification must be structurally impossible.
"""

from __future__ import annotations

import pytest

from lab.platform import verifier
from lab.platform.verifier import BatteryConfig, _live_battery_runner, verdict


def test_conservative_runner_never_certifies_even_with_full_coverage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Pretend the DB reports MORE than enough coverage.
    monkeypatch.setattr(
        verifier,
        "read_battery_coverage",
        lambda _run_id: (99, 99, {"a": 9, "b": 9}),
    )
    br = _live_battery_runner("run-x", BatteryConfig())
    # The generic runner defaults effect-stability + regrade-paths to unproven, so
    # it can NEVER reach 'holds' — the structural anti-false-certification guarantee.
    v = verdict(br)
    assert v.outcome != "holds"
    assert v.outcome in ("inconclusive", "artefact-suspected")


def test_conservative_runner_inconclusive_on_thin_coverage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(verifier, "read_battery_coverage", lambda _r: (8, 1, {"a": 1}))
    v = verdict(_live_battery_runner("run-y", BatteryConfig()))
    assert v.outcome == "inconclusive"


def test_finding_specific_runner_can_certify_when_effects_proven() -> None:
    """A bespoke driver that PROVES the effects (survived every component) →
    holds. This is the only path to `verified`."""
    from lab.platform.verifier import BatteryResult

    proven = BatteryResult(
        n_seeds=16,
        seed_effect_holds=True,
        n_prompt_variants=5,
        variant_effect_holds=True,
        n_regrade_paths=2,
        regraders_agree=True,
        anchors_per_class={"a": 2, "b": 2},
        anchor_consistent=True,
    )
    assert verdict(proven).outcome == "holds"
