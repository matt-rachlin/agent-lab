"""Tests for execution-policy codegen derived from the verification registry.

Pins the derivation rules: REQUIRED -> verifier stage inserted + verified ceiling;
OPTIONAL -> elective + verified ceiling; NONE -> no stage + validity_passed
ceiling (ADR-008). Also checks the claim envelope carries the derived metadata,
and that every registered body derives a policy.
"""

from __future__ import annotations

from lab.bodies._verification_registry import BODY_VERIFICATION
from lab.bodies.execution_policy import (
    all_execution_policies,
    derive_execution_policy,
)
from lab.platform.body_metadata import BodyVerification


def test_required_body_inserts_verifier_and_reaches_verified() -> None:
    p = derive_execution_policy("verifier")
    assert p.posture is BodyVerification.REQUIRED
    assert p.requires_verifier_stage is True
    assert p.verification_elective is False
    assert p.max_trust == "verified"


def test_none_body_capped_below_verified() -> None:
    p = derive_execution_policy("red_team")
    assert p.posture is BodyVerification.NONE
    assert p.requires_verifier_stage is False
    assert p.max_trust == "validity_passed"


def test_optional_body_is_elective() -> None:
    p = derive_execution_policy("router")
    assert p.posture is BodyVerification.OPTIONAL
    assert p.requires_verifier_stage is False
    assert p.verification_elective is True
    assert p.max_trust == "verified"


def test_claim_envelope_carries_derived_metadata() -> None:
    p = derive_execution_policy("coder")
    env = p.claim_envelope(answer="42", citations=["c1"])
    assert env["body"] == "coder"
    assert env["verification_posture"] == "required"
    assert env["requires_verifier_stage"] is True
    assert env["max_trust"] == "verified"
    # raw claim fields pass through
    assert env["answer"] == "42"
    assert env["citations"] == ["c1"]


def test_every_registered_body_derives_a_policy() -> None:
    policies = all_execution_policies()
    assert set(policies) == set(BODY_VERIFICATION)
    # NONE-posture bodies are exactly the ones capped below verified
    capped = {n for n, p in policies.items() if p.max_trust != "verified"}
    none_bodies = {
        n for n, m in BODY_VERIFICATION.items() if m.verification is BodyVerification.NONE
    }
    assert capped == none_bodies


def test_unregistered_body_raises() -> None:
    import pytest

    with pytest.raises(KeyError):
        derive_execution_policy("no_such_body")
