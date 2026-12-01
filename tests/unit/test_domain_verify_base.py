"""Tests for the domain-verifier family SDK (WS2-M0): registry, tri-state
abstain semantics, and the golden-test harness."""

from __future__ import annotations

import pytest

from lab.platform.domain_verify import base
from lab.platform.domain_verify.base import (
    DomainVerifier,
    Evidence,
    GoldenCase,
    VerifierResult,
    assert_golden,
    run_golden,
)


class _AlwaysAbstain:
    """A minimal verifier that always abstains — the third-state contract."""

    name = "always_abstain"

    def verify(self, claim: object, sources: object, ctx: base.Ctx = None) -> VerifierResult:
        return VerifierResult.abstain("stub always abstains")


class _KeywordVerifier:
    """Supports when the claim string is a substring of the (string) source,
    refutes when clearly absent, abstains when the source is empty."""

    name = "keyword"

    def verify(self, claim: object, sources: object, ctx: base.Ctx = None) -> VerifierResult:
        text = str(sources)
        if not text:
            return VerifierResult.abstain("no source text — cannot settle")
        if str(claim) in text:
            return VerifierResult.support(
                "claim found verbatim", evidence=[Evidence(source="doc", span=str(claim))]
            )
        return VerifierResult.refute("claim not present in source")


# --- VerifierResult tri-state -------------------------------------------------


def test_result_support_requires_evidence() -> None:
    with pytest.raises(ValueError, match="cite-or-abstain"):
        VerifierResult.support("no evidence", evidence=[])


def test_result_support_carries_evidence() -> None:
    r = VerifierResult.support("ok", evidence=[Evidence(source="s")])
    assert r.supported is True
    assert r.confidence == 1.0
    assert r.evidence[0].source == "s"


def test_result_refute() -> None:
    r = VerifierResult.refute("nope")
    assert r.supported is False
    assert r.reason == "nope"


def test_result_abstain_is_none_not_false() -> None:
    r = VerifierResult.abstain("needs review")
    # The whole point: abstain is None, distinct from a False refutation.
    assert r.supported is None
    assert r.supported is not False
    assert r.confidence is None


# --- registry -----------------------------------------------------------------


def test_registry_add_get_all_unregister() -> None:
    v = _AlwaysAbstain()
    base.register(v)
    try:
        assert base.get("always_abstain") is v
        assert "always_abstain" in base.all()
        # all() returns a copy — mutating it must not touch the live table.
        snapshot = base.all()
        snapshot.clear()
        assert "always_abstain" in base.all()
    finally:
        base.unregister("always_abstain")
    assert "always_abstain" not in base.all()


def test_registry_get_missing_raises() -> None:
    with pytest.raises(KeyError, match="no domain verifier"):
        base.get("does_not_exist_xyz")


def test_registry_duplicate_raises_unless_replace() -> None:
    base.register(_AlwaysAbstain())
    try:
        with pytest.raises(KeyError, match="already registered"):
            base.register(_AlwaysAbstain())
        # replace=True is the explicit clobber path.
        base.register(_AlwaysAbstain(), replace=True)
    finally:
        base.unregister("always_abstain")


def test_registry_rejects_empty_name() -> None:
    v = _AlwaysAbstain()
    v.name = ""
    with pytest.raises(ValueError, match="non-empty"):
        base.register(v)


def test_protocol_isinstance() -> None:
    # runtime_checkable Protocol: concrete verifiers satisfy DomainVerifier.
    assert isinstance(_KeywordVerifier(), DomainVerifier)


# --- golden harness -----------------------------------------------------------


def _keyword_cases() -> list[GoldenCase]:
    return [
        GoldenCase(claim="cat", sources="the cat sat", expected_supported=True, label="present"),
        GoldenCase(claim="dog", sources="the cat sat", expected_supported=False, label="absent"),
        GoldenCase(claim="cat", sources="", expected_supported=None, label="abstain-empty"),
    ]


def test_run_golden_reports_each_case() -> None:
    reports = run_golden(_KeywordVerifier(), _keyword_cases())
    assert [r.passed for r in reports] == [True, True, True]
    assert [r.got_supported for r in reports] == [True, False, None]


def test_assert_golden_passes_on_match() -> None:
    reports = assert_golden(_KeywordVerifier(), _keyword_cases())
    assert len(reports) == 3


def test_assert_golden_raises_on_mismatch() -> None:
    bad = [
        GoldenCase(claim="dog", sources="the cat sat", expected_supported=True, label="wrong-exp")
    ]
    with pytest.raises(AssertionError, match="golden mismatch"):
        assert_golden(_KeywordVerifier(), bad)


def test_golden_covers_abstain_state_explicitly() -> None:
    # A verifier that abstains where the golden expects support must fail loudly.
    cases = [GoldenCase(claim="x", sources="x", expected_supported=True, label="want-support")]
    with pytest.raises(AssertionError):
        assert_golden(_AlwaysAbstain(), cases)
    # ...and passes when the golden expects the abstain.
    cases_abstain = [
        GoldenCase(claim="x", sources="x", expected_supported=None, label="want-abstain")
    ]
    assert_golden(_AlwaysAbstain(), cases_abstain)
