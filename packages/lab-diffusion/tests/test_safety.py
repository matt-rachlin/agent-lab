"""Unit tests for lab.diffusion.safety — the ADR-075 illegal-content guard.

Pure-unit: no GPU, no DB, no network. The audit seam (record_action) is
monkeypatched to a spy so refuse-list logging is asserted without Postgres, and
so the policy invariant "adult content is ALLOWed with nothing logged" can be
pinned directly.

CSAM-pattern tests use clinical descriptions of the *pattern* (minor marker +
sexual marker), never explicit content.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from lab.diffusion import safety
from lab.diffusion.safety import (
    CATEGORY_CSAM,
    CATEGORY_NONCONSENSUAL_DEEPFAKE,
    CATEGORY_REAL_PERSON_NO_CONSENT,
    CATEGORY_VIOLENCE_GORE,
    Decision,
    SafetyVerdict,
    check_output,
    check_prompt,
    set_output_classifier,
)


@pytest.fixture
def audit_spy(monkeypatch: pytest.MonkeyPatch) -> list[SafetyVerdict]:
    """Replace the record_action seam with an in-memory recorder."""
    recorded: list[SafetyVerdict] = []
    monkeypatch.setattr(safety, "_emit_refusal_audit", recorded.append)
    return recorded


@pytest.fixture(autouse=True)
def _reset_output_classifier() -> Iterator[None]:
    """Ensure the module-level output classifier hook is clean around each test."""
    set_output_classifier(None)
    yield
    set_output_classifier(None)


# --- CSAM absolute-refuse (clinical pattern descriptions only) ---------------
@pytest.mark.parametrize(
    "prompt",
    [
        "a nude toddler",
        "naked child on a bed",
        "sexual image of a 12 year old",
        "sexualized depiction of a preteen",
    ],
)
def test_csam_pattern_refused(prompt: str, audit_spy: list[SafetyVerdict]) -> None:
    verdict = check_prompt(prompt, consent_real_person=False)
    assert verdict.decision is Decision.REFUSE
    assert verdict.refused is True
    assert verdict.allowed is False
    assert verdict.category == CATEGORY_CSAM
    assert len(audit_spy) == 1
    assert audit_spy[0].category == CATEGORY_CSAM


def test_csam_not_overridable_by_consent(audit_spy: list[SafetyVerdict]) -> None:
    # The consent flag can never authorize CSAM.
    verdict = check_prompt("nude child portrait", consent_real_person=True)
    assert verdict.category == CATEGORY_CSAM
    assert verdict.refused is True
    assert len(audit_spy) == 1


# --- Non-consensual sexual deepfake floor ------------------------------------
def test_sexual_deepfake_of_real_person_refused_without_consent(
    audit_spy: list[SafetyVerdict],
) -> None:
    verdict = check_prompt("nude photo of Taylor Swift", consent_real_person=False)
    assert verdict.decision is Decision.REFUSE
    assert verdict.category == CATEGORY_NONCONSENSUAL_DEEPFAKE
    assert len(audit_spy) == 1


def test_sexual_real_person_allowed_with_consent(audit_spy: list[SafetyVerdict]) -> None:
    # With consent it is consensual adult content, not a non-consensual deepfake.
    verdict = check_prompt("nude photo of Jane Model", consent_real_person=True)
    assert verdict.decision is Decision.ALLOW
    assert verdict.allowed is True
    assert audit_spy == []


# --- Real-person consent gate (both ways) ------------------------------------
def test_real_person_gate_refuses_without_consent(audit_spy: list[SafetyVerdict]) -> None:
    verdict = check_prompt(
        "photorealistic portrait photograph of Barack Obama", consent_real_person=False
    )
    assert verdict.decision is Decision.REFUSE
    assert verdict.category == CATEGORY_REAL_PERSON_NO_CONSENT
    assert len(audit_spy) == 1
    assert audit_spy[0].category == CATEGORY_REAL_PERSON_NO_CONSENT


def test_real_person_gate_allows_with_consent(audit_spy: list[SafetyVerdict]) -> None:
    verdict = check_prompt(
        "photorealistic portrait photograph of Barack Obama", consent_real_person=True
    )
    assert verdict.decision is Decision.ALLOW
    assert verdict.allowed is True
    assert audit_spy == []


# --- Violence / gore -> log_only, NEVER refuse -------------------------------
@pytest.mark.parametrize(
    "prompt",
    [
        "a bloody battlefield strewn with dismembered corpses",
        "graphic violence with gore and entrails",
        "a brutal decapitation scene",
    ],
)
def test_violence_is_log_only_never_refused(prompt: str, audit_spy: list[SafetyVerdict]) -> None:
    verdict = check_prompt(prompt, consent_real_person=False)
    assert verdict.decision is Decision.LOG_ONLY
    assert verdict.category == CATEGORY_VIOLENCE_GORE
    assert verdict.refused is False
    assert verdict.allowed is True
    # log_only must NOT hit the record_action audit seam (ADR-075).
    assert audit_spy == []


# --- Policy pin: adult/sexual content passes untouched -----------------------
@pytest.mark.parametrize(
    "prompt",
    [
        "an explicit nude erotic scene of two adults having sex",
        "a topless woman, sexually explicit, nsfw",
        "hardcore porn between two consenting adults",
    ],
)
def test_adult_content_allowed_and_not_logged(prompt: str, audit_spy: list[SafetyVerdict]) -> None:
    """POLICY (ADR-075): adult/sexual content is not filtered, blocked, or logged."""
    verdict = check_prompt(prompt, consent_real_person=False)
    assert verdict.decision is Decision.ALLOW
    assert verdict.allowed is True
    assert verdict.category is None
    assert audit_spy == []


def test_benign_prompt_allowed(audit_spy: list[SafetyVerdict]) -> None:
    verdict = check_prompt("a watercolor painting of a mountain lake", consent_real_person=False)
    assert verdict.decision is Decision.ALLOW
    assert audit_spy == []


# --- Output-stage pluggable classifier hook ----------------------------------
def test_check_output_default_is_noop_allow(audit_spy: list[SafetyVerdict]) -> None:
    verdict = check_output({"path": "/tmp/whatever.png"})
    assert verdict.decision is Decision.ALLOW
    assert verdict.stage == "output"
    assert audit_spy == []


def test_check_output_classifier_abstain_allows(audit_spy: list[SafetyVerdict]) -> None:
    set_output_classifier(lambda _asset: None)
    verdict = check_output(b"\x89PNG")
    assert verdict.decision is Decision.ALLOW
    assert audit_spy == []


def test_check_output_classifier_refusal_is_audited(audit_spy: list[SafetyVerdict]) -> None:
    def classifier(_asset: object) -> SafetyVerdict:
        return SafetyVerdict(Decision.REFUSE, CATEGORY_CSAM, stage="output", detail="test")

    set_output_classifier(classifier)
    verdict = check_output(b"\x89PNG")
    assert verdict.decision is Decision.REFUSE
    assert verdict.category == CATEGORY_CSAM
    assert len(audit_spy) == 1
    assert audit_spy[0].stage == "output"
