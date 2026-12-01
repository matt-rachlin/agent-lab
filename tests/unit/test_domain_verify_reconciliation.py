"""Tests for V2 Reconciliation (WS2-M1): numeric tie, record match-by-key, set
membership, tolerance, and ABSTAIN on the missing referenced key (third state)."""

from __future__ import annotations

from lab.platform.domain_verify import get
from lab.platform.domain_verify.reconciliation import ReconciliationVerifier


def test_registered_under_canonical_name() -> None:
    v = get("reconciliation")
    assert v.name == "reconciliation"


# --- numeric reconciliation ---------------------------------------------------


def test_numeric_match_by_key() -> None:
    v = ReconciliationVerifier()
    r = v.verify(100.0, {"balance": 100.0, "id": "acct-1"}, ctx={"key": "balance"})
    assert r.supported is True


def test_numeric_mismatch() -> None:
    v = ReconciliationVerifier()
    r = v.verify(100.0, {"balance": 105.0}, ctx={"key": "balance"})
    assert r.supported is False


def test_numeric_against_bare_source() -> None:
    # No key: B itself is the value to tie against.
    v = ReconciliationVerifier()
    assert v.verify(100.0, 100.0).supported is True
    assert v.verify(100.0, 101.0).supported is False


def test_numeric_within_tolerance() -> None:
    v = ReconciliationVerifier(abs_tol=0.005)
    # rounding penny difference ties within tolerance.
    assert v.verify(100.00, {"bal": 100.004}, ctx={"key": "bal"}).supported is True
    assert v.verify(100.00, {"bal": 100.02}, ctx={"key": "bal"}).supported is False


def test_default_key_used_when_ctx_absent() -> None:
    v = ReconciliationVerifier(default_key="amount")
    assert v.verify(50.0, {"amount": 50.0}).supported is True


# --- ABSTAIN: missing referenced key (the third state) ------------------------


def test_abstain_numeric_missing_key() -> None:
    v = ReconciliationVerifier()
    r = v.verify(100.0, {"other": 100.0}, ctx={"key": "balance"})
    assert r.supported is None
    assert "balance" in r.reason


def test_abstain_source_not_a_record_when_key_required() -> None:
    v = ReconciliationVerifier()
    assert v.verify(100.0, 100.0, ctx={"key": "balance"}).supported is None


def test_abstain_source_value_nonnumeric() -> None:
    v = ReconciliationVerifier()
    r = v.verify(100.0, {"balance": "n/a"}, ctx={"key": "balance"})
    assert r.supported is None


def test_abstain_claim_nonnumeric_in_numeric_mode() -> None:
    v = ReconciliationVerifier(mode="numeric")
    assert v.verify("100", {"balance": 100.0}, ctx={"key": "balance"}).supported is None


# --- record match-by-key ------------------------------------------------------


def test_record_match_numeric() -> None:
    v = ReconciliationVerifier()
    a = {"trade_id": "T1", "qty": 500.0}
    b = {"trade_id": "T1", "qty": 500.0}
    assert v.verify(a, b, ctx={"key": "qty"}).supported is True


def test_record_match_string_equality() -> None:
    v = ReconciliationVerifier()
    a = {"cusip": "037833100"}
    b = {"cusip": "037833100"}
    assert v.verify(a, b, ctx={"key": "cusip"}).supported is True
    b2 = {"cusip": "999999999"}
    assert v.verify(a, b2, ctx={"key": "cusip"}).supported is False


def test_record_mismatch_numeric() -> None:
    v = ReconciliationVerifier()
    assert v.verify({"qty": 500.0}, {"qty": 400.0}, ctx={"key": "qty"}).supported is False


def test_abstain_record_missing_key_in_source() -> None:
    v = ReconciliationVerifier()
    r = v.verify({"qty": 500.0}, {"trade_id": "T1"}, ctx={"key": "qty"})
    assert r.supported is None


def test_abstain_record_missing_key_in_claim() -> None:
    v = ReconciliationVerifier()
    assert v.verify({"trade_id": "T1"}, {"qty": 500.0}, ctx={"key": "qty"}).supported is None


def test_abstain_record_mode_needs_key() -> None:
    v = ReconciliationVerifier(mode="record")
    assert v.verify({"qty": 1.0}, {"qty": 1.0}).supported is None


# --- set / membership reconciliation ------------------------------------------


def test_set_subset_supported() -> None:
    v = ReconciliationVerifier()
    r = v.verify(["a", "b"], {"ids": ["a", "b", "c"]}, ctx={"key": "ids"})
    assert r.supported is True


def test_set_missing_member_refuted() -> None:
    v = ReconciliationVerifier()
    r = v.verify(["a", "z"], {"ids": ["a", "b", "c"]}, ctx={"key": "ids"})
    assert r.supported is False
    assert "'z'" in r.reason


def test_set_exact_match() -> None:
    v = ReconciliationVerifier()
    ctx = {"key": "ids", "exact": True}
    assert v.verify(["a", "b", "c"], {"ids": ["a", "b", "c"]}, ctx=ctx).supported is True
    # subset is not exact.
    assert v.verify(["a", "b"], {"ids": ["a", "b", "c"]}, ctx=ctx).supported is False


def test_set_against_bare_collection() -> None:
    v = ReconciliationVerifier()
    assert v.verify(["a"], ["a", "b"]).supported is True


def test_abstain_set_missing_key() -> None:
    v = ReconciliationVerifier()
    r = v.verify(["a", "b"], {"other": ["a", "b"]}, ctx={"key": "ids"})
    assert r.supported is None


def test_abstain_set_source_not_collection() -> None:
    v = ReconciliationVerifier()
    r = v.verify(["a"], {"ids": 5}, ctx={"key": "ids"})
    assert r.supported is None
