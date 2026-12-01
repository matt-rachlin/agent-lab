"""Tests for V4 Numeric-recompute (WS2-M1): correct/incorrect recompute,
tolerance boundaries, the supported operations, and ABSTAIN on missing or
non-numeric inputs (the third state)."""

from __future__ import annotations

from lab.platform.domain_verify import get
from lab.platform.domain_verify.recompute import NumericRecomputeVerifier


def test_registered_under_canonical_name() -> None:
    v = get("numeric_recompute")
    assert v.name == "numeric_recompute"


# --- correct / incorrect ------------------------------------------------------


def test_foot_correct_supported() -> None:
    v = NumericRecomputeVerifier()
    r = v.verify(1234.50, {"op": "foot", "inputs": [1000.00, 200.00, 34.50]})
    assert r.supported is True
    assert r.evidence[0].detail["recomputed"] == 1234.50


def test_foot_incorrect_refuted() -> None:
    v = NumericRecomputeVerifier()
    r = v.verify(1234.51, {"op": "foot", "inputs": [1000.00, 200.00, 34.50]})
    assert r.supported is False


def test_sum_and_crossfoot_aliases() -> None:
    v = NumericRecomputeVerifier()
    for op in ("sum", "foot", "cross_foot", "crossfoot", "total"):
        assert v.verify(6.0, {"op": op, "inputs": [1, 2, 3]}).supported is True


def test_product_difference_mean_ratio() -> None:
    v = NumericRecomputeVerifier()
    assert v.verify(24.0, {"op": "product", "inputs": [2, 3, 4]}).supported is True
    assert v.verify(5.0, {"op": "difference", "inputs": [10, 3, 2]}).supported is True
    assert v.verify(2.0, {"op": "mean", "inputs": [1, 2, 3]}).supported is True
    assert v.verify(2.5, {"op": "ratio", "inputs": [5, 2]}).supported is True


def test_op_is_case_insensitive() -> None:
    v = NumericRecomputeVerifier()
    assert v.verify(6.0, {"op": "SUM", "inputs": [1, 2, 3]}).supported is True


def test_claim_as_mapping() -> None:
    v = NumericRecomputeVerifier()
    assert v.verify({"value": 6.0}, {"op": "sum", "inputs": [1, 2, 3]}).supported is True
    assert v.verify({"claimed": 6.0}, {"op": "sum", "inputs": [1, 2, 3]}).supported is True


# --- tolerance boundaries -----------------------------------------------------


def test_abs_tolerance_boundary() -> None:
    # Exactly-representable halves so the boundary test is not a float artifact.
    v = NumericRecomputeVerifier(abs_tol=0.5)
    # delta exactly at the tolerance is supported (<=).
    assert v.verify(1.5, {"op": "sum", "inputs": [1.0]}).supported is True
    # just beyond is refuted.
    assert v.verify(2.0, {"op": "sum", "inputs": [1.0]}).supported is False


def test_rel_tolerance() -> None:
    v = NumericRecomputeVerifier(abs_tol=0.0, rel_tol=0.001)  # 0.1%
    # recomputed = 1000; 0.1% = 1.0; claim off by 1.0 is on the boundary.
    assert v.verify(1001.0, {"op": "sum", "inputs": [1000.0]}).supported is True
    assert v.verify(1002.0, {"op": "sum", "inputs": [1000.0]}).supported is False


def test_default_tolerance_is_tight() -> None:
    v = NumericRecomputeVerifier()
    assert v.verify(6.0000001, {"op": "sum", "inputs": [1, 2, 3]}).supported is False


# --- ABSTAIN (third state) ----------------------------------------------------


def test_abstain_on_missing_inputs() -> None:
    v = NumericRecomputeVerifier()
    assert v.verify(6.0, {"op": "sum"}).supported is None


def test_abstain_on_empty_inputs() -> None:
    v = NumericRecomputeVerifier()
    assert v.verify(0.0, {"op": "sum", "inputs": []}).supported is None


def test_abstain_on_nonnumeric_input() -> None:
    v = NumericRecomputeVerifier()
    r = v.verify(6.0, {"op": "sum", "inputs": [1, "two", 3]})
    assert r.supported is None
    assert "non-numeric" in r.reason


def test_abstain_on_nonnumeric_claim() -> None:
    v = NumericRecomputeVerifier()
    assert v.verify("lots", {"op": "sum", "inputs": [1, 2, 3]}).supported is None


def test_abstain_on_missing_or_unknown_op() -> None:
    v = NumericRecomputeVerifier()
    assert v.verify(6.0, {"inputs": [1, 2, 3]}).supported is None
    assert v.verify(6.0, {"op": "matrix_inverse", "inputs": [1, 2, 3]}).supported is None


def test_abstain_on_non_mapping_sources() -> None:
    v = NumericRecomputeVerifier()
    assert v.verify(6.0, [1, 2, 3]).supported is None


def test_abstain_on_ratio_div_by_zero() -> None:
    v = NumericRecomputeVerifier()
    r = v.verify(1.0, {"op": "ratio", "inputs": [5, 0]})
    assert r.supported is None
    assert "denominator" in r.reason


def test_abstain_on_ratio_wrong_arity() -> None:
    v = NumericRecomputeVerifier()
    assert v.verify(1.0, {"op": "ratio", "inputs": [5, 2, 1]}).supported is None


def test_bool_is_not_numeric() -> None:
    # A bool must not be silently coerced to 0/1 in a financial recompute.
    v = NumericRecomputeVerifier()
    assert v.verify(True, {"op": "sum", "inputs": [1, 2, 3]}).supported is None
    assert v.verify(6.0, {"op": "sum", "inputs": [True, 2, 3]}).supported is None
