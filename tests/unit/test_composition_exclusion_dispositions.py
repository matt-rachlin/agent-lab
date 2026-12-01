"""C5 / COMP-12 — the six reconciled exclusions carry one machine-readable disposition.

Asserts: every one of the six former exclusions has exactly one disposition; the
registry disposition and the ``BODY_VERIFICATION`` rationale agree (no silent
divergence); unavailable-by-construction bodies fail any attempted verified
promotion (fail-closed); and the verifier-wired/wireable bodies are promotable.
"""

from __future__ import annotations

import pytest

from lab.bodies._verification_registry import (
    BODY_VERIFICATION,
    EXCLUSION_DISPOSITIONS,
    CompositionDisposition,
    NonPromotableBodyError,
    assert_promotable_to_verified,
    disposition_of,
    is_promotable_to_verified,
)
from lab.bodies._verifier_wiring import unverifiable_emission
from lab.platform.body_metadata import BodyVerification

SIX_EXCLUSIONS = [
    "supervisor",
    "mixture_of_agents",
    "chain_of_agents",
    "plan_then_execute",
    "blackboard_researcher",
    "gui_act",
]

UNAVAILABLE = {"mixture_of_agents", "blackboard_researcher", "gui_act"}
WIRED_OR_WIREABLE = {"supervisor", "chain_of_agents", "plan_then_execute"}


def test_all_six_have_exactly_one_disposition() -> None:
    assert set(EXCLUSION_DISPOSITIONS) == set(SIX_EXCLUSIONS)
    for body in SIX_EXCLUSIONS:
        disp = disposition_of(body)
        assert isinstance(disp, CompositionDisposition)


@pytest.mark.parametrize("body", SIX_EXCLUSIONS)
def test_registry_disposition_and_rationale_agree(body: str) -> None:
    """No silent divergence: the machine-readable rationale names the disposition."""
    md = BODY_VERIFICATION[body]
    # All six still emit claims (REQUIRED posture) and now carry a rationale.
    assert md.verification is BodyVerification.REQUIRED
    assert md.verification_rationale is not None
    disp = disposition_of(body)
    assert disp is not None
    assert f"DISPOSITION={disp.value}" in md.verification_rationale


@pytest.mark.parametrize("body", sorted(UNAVAILABLE))
def test_unavailable_bodies_fail_closed_on_promotion(body: str) -> None:
    assert is_promotable_to_verified(body) is False
    with pytest.raises(NonPromotableBodyError):
        assert_promotable_to_verified(body)
    # The shared helper returns an explicit fail-closed (valid=False) verdict.
    verdict = unverifiable_emission(body_name=body, reason="probe")
    assert verdict.valid is False
    assert "unverifiable_by_construction" in verdict.reason


@pytest.mark.parametrize("body", sorted(WIRED_OR_WIREABLE))
def test_wired_or_wireable_bodies_are_promotable(body: str) -> None:
    assert is_promotable_to_verified(body) is True
    # No raise.
    assert_promotable_to_verified(body)
    # unverifiable_emission refuses to fabricate a fail-closed verdict for a
    # body that has a real verifier path.
    with pytest.raises(ValueError, match="not"):
        unverifiable_emission(body_name=body)


def test_no_required_unwired_entry_is_silent() -> None:
    """Every one of the six now documents its disposition — none is a silent
    REQUIRED-unwired gap (the COMP-12 completeness bar)."""
    for body in SIX_EXCLUSIONS:
        md = BODY_VERIFICATION[body]
        assert md.verification_rationale is not None
        assert "DISPOSITION=" in md.verification_rationale


def test_unverifiable_emission_rejects_unknown_body() -> None:
    with pytest.raises(ValueError, match="no composition disposition"):
        unverifiable_emission(body_name="not_a_body")
