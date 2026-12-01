"""Envelope + CrossingSchema: allowlist validation, the no-free-string invariant,
and the EvidenceRef "pointer never content" rule.

Spec: docs/plans/plan-result-minimization-boundary-2026-07-12.md §4 + §8 (F1).
"""

from __future__ import annotations

from enum import StrEnum

import pytest
from pydantic import ValidationError

from lab.platform.result_boundary.envelope import (
    MAX_BOUNDED_STR_LEN,
    BoundedStr,
    Crossing,
    CrossingSchema,
    EnumVal,
    EvidenceRef,
    FieldSpec,
    FieldType,
    Token,
    ViolationReason,
)


def _schema() -> CrossingSchema:
    return CrossingSchema(
        schema_id="policy_v1",
        fields={
            "gl_ok": FieldSpec(type=FieldType.BOOL),
            "count": FieldSpec(type=FieldType.INT),
            "ratio": FieldSpec(type=FieldType.FLOAT),
            "form": FieldSpec(type=FieldType.ENUM, enum_values=frozenset({"CG0001", "CG0002"})),
            "expected": FieldSpec(type=FieldType.TOKEN),
            "note": FieldSpec(type=FieldType.BOUNDED_STR, max_len=64),
            "matter": FieldSpec(type=FieldType.INT, required=True),
        },
    )


def test_clean_fields_validate() -> None:
    v = _schema().validate_fields(
        {
            "gl_ok": True,
            "count": 3,
            "ratio": 1.5,
            "form": "CG0001",
            "expected": Token(id="LIMIT_1"),
            "note": "hello",
            "matter": 7,
        }
    )
    assert v.ok
    assert v.violations == ()
    assert "gl_ok" in v.recognized


def test_non_allowlisted_field_rejected() -> None:
    v = _schema().validate_fields({"matter": 1, "leaked_ssn": "x"})
    reasons = {(fv.field, fv.reason) for fv in v.violations}
    assert ("leaked_ssn", ViolationReason.NOT_ALLOWLISTED) in reasons
    assert not v.ok


def test_free_prose_on_scalar_field_rejected() -> None:
    v = _schema().validate_fields({"matter": 1, "gl_ok": "definitely not a bool"})
    assert (("gl_ok", ViolationReason.FREE_PROSE)) in {(fv.field, fv.reason) for fv in v.violations}


def test_enum_out_of_range_rejected() -> None:
    v = _schema().validate_fields({"matter": 1, "form": "CG9999"})
    assert (("form", ViolationReason.ENUM_OUT_OF_RANGE)) in {
        (fv.field, fv.reason) for fv in v.violations
    }


def test_enum_accepts_python_enum_member() -> None:
    class Form(StrEnum):
        A = "CG0001"

    v = _schema().validate_fields({"matter": 1, "form": Form.A})
    assert v.ok


def test_scalar_type_mismatch_rejected() -> None:
    # bool is NOT an int here (isinstance guard), and a float is not an int.
    v = _schema().validate_fields({"matter": True})
    assert (("matter", ViolationReason.TYPE_MISMATCH)) in {
        (fv.field, fv.reason) for fv in v.violations
    }


def test_missing_required_field_flagged() -> None:
    v = _schema().validate_fields({"gl_ok": True})  # 'matter' required, absent
    assert (("matter", ViolationReason.MISSING_REQUIRED)) in {
        (fv.field, fv.reason) for fv in v.violations
    }


def test_enum_field_must_declare_values() -> None:
    with pytest.raises(ValidationError):
        CrossingSchema(schema_id="s", fields={"e": FieldSpec(type=FieldType.ENUM)})


def test_field_max_len_bounded_by_ceiling() -> None:
    with pytest.raises(ValidationError):
        FieldSpec(type=FieldType.BOUNDED_STR, max_len=MAX_BOUNDED_STR_LEN + 1)
    with pytest.raises(ValidationError):
        FieldSpec(type=FieldType.BOUNDED_STR, max_len=0)


# --- the no-free-string envelope invariant ------------------------------- #


def test_crossing_rejects_bare_string_field_value() -> None:
    """A raw string cannot be a CrossVal — only BoundedStr/Token/EnumVal/scalars."""
    with pytest.raises(ValidationError):
        # model_validate takes Any, so the invalid raw-string value is a runtime
        # (not a static) rejection — which is exactly the guarantee under test.
        Crossing.model_validate(
            {
                "crossing_id": "c",
                "run_id": "r",
                "agent": "a",
                "schema_id": "s",
                "fields": {"leak": "raw sensitive prose"},
                "status": "verified",
            }
        )


def test_crossing_accepts_typed_crossvals() -> None:
    c = Crossing(
        crossing_id="c",
        run_id="r",
        agent="a",
        schema_id="s",
        fields={
            "flag": True,
            "n": 4,
            "x": 1.25,
            "tok": Token(id="SSN_1"),
            "code": EnumVal(member="CG0001"),
            "note": BoundedStr(text="redacted SSN_1"),
        },
        status="verified",
        tokens=["SSN_1"],
    )
    dumped = c.model_dump()
    assert dumped["fields"]["flag"] is True
    assert dumped["fields"]["tok"]["id"] == "SSN_1"


def test_bounded_str_hard_cap() -> None:
    with pytest.raises(ValidationError):
        BoundedStr(text="x" * (MAX_BOUNDED_STR_LEN + 1))


# --- EvidenceRef is a pointer, never content ----------------------------- #


def test_evidence_ref_requires_sha256_hex() -> None:
    good = "a" * 64
    ref = EvidenceRef(artifact_id="doc-1", content_hash=good)
    assert ref.content_hash == good
    with pytest.raises(ValidationError):
        EvidenceRef(artifact_id="doc-1", content_hash="the full document text here")
    with pytest.raises(ValidationError):
        EvidenceRef(artifact_id="doc-1", content_hash="a" * 63)  # wrong length
