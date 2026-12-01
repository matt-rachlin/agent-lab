"""ResultBoundary.cross: structured-return enforcement + every fail-closed row (§8).

Spec: docs/plans/plan-result-minimization-boundary-2026-07-12.md §8 + §10.
"""

from __future__ import annotations

import pytest

from lab.platform.result_boundary.boundary import (
    BoundaryLeakError,
    CrossContext,
    ResultBoundary,
    wiring_check,
)
from lab.platform.result_boundary.envelope import (
    BoundedStr,
    Crossing,
    CrossingSchema,
    EnumVal,
    EvidenceRef,
    FieldSpec,
    FieldType,
    Token,
)


def _schema(**extra: FieldSpec) -> CrossingSchema:
    fields: dict[str, FieldSpec] = {
        "gl_ok": FieldSpec(type=FieldType.BOOL),
        "form": FieldSpec(type=FieldType.ENUM, enum_values=frozenset({"CG0001", "CG0002"})),
        "note": FieldSpec(type=FieldType.BOUNDED_STR, max_len=64),
        "expected": FieldSpec(type=FieldType.TOKEN),
    }
    fields.update(extra)
    return CrossingSchema(schema_id="policy_v1", fields=fields)


def _ctx(schema: CrossingSchema | None = None) -> CrossContext:
    return CrossContext.for_run(run_id="run-1", agent="policy-checker", schema=schema or _schema())


# --- happy path: structured minimized crossing --------------------------- #


def test_verified_structured_crossing() -> None:
    ctx = _ctx()
    # pre-vault the token the TOKEN field references (the local tier owns it)
    tok = ctx.vault.store("$1,000,000", "LIMIT")
    crossing = ResultBoundary().cross(
        {"gl_ok": False, "form": "CG0001", "expected": tok, "note": "aggregate over limit"}, ctx
    )
    assert crossing.status == "verified"
    assert crossing.minimized is True
    assert crossing.fields["gl_ok"] is False
    assert isinstance(crossing.fields["form"], EnumVal)
    assert isinstance(crossing.fields["expected"], Token)
    assert isinstance(crossing.fields["note"], BoundedStr)
    assert tok.id in crossing.tokens


def test_crossing_carries_evidence_ref_pointer() -> None:
    ctx = _ctx()
    ref = EvidenceRef(artifact_id="doc-42", content_hash="a" * 64)
    crossing = ResultBoundary().cross({"gl_ok": True}, ctx, evidence=[ref])
    assert crossing.evidence == [ref]


# --- §8 failure rows (all fail-closed) ----------------------------------- #


def test_field_not_in_schema_holds() -> None:
    ctx = _ctx()
    crossing = ResultBoundary().cross({"gl_ok": True, "raw_position": 42}, ctx)
    assert crossing.status == "needs_review"
    assert "raw_position" not in crossing.fields  # the unknown field never crosses


def test_field_not_in_schema_can_drop_when_configured() -> None:
    ctx = _ctx()
    crossing = ResultBoundary(hold_on_unknown_field=False).cross({"gl_ok": True, "extra": 42}, ctx)
    assert crossing.status == "verified"
    assert "extra" not in crossing.fields


def test_free_prose_without_bounded_str_holds() -> None:
    ctx = _ctx()
    crossing = ResultBoundary().cross({"gl_ok": "the policy clearly does not apply"}, ctx)
    assert crossing.status == "needs_review"
    assert "gl_ok" not in crossing.fields  # prose rejected, routed to human


def test_enum_out_of_range_holds() -> None:
    ctx = _ctx()
    crossing = ResultBoundary().cross({"form": "CG9999"}, ctx)
    assert crossing.status == "needs_review"
    assert "form" not in crossing.fields


def test_vault_miss_on_token_errors() -> None:
    ctx = _ctx()
    crossing = ResultBoundary().cross({"expected": "LIMIT_404"}, ctx)  # never vaulted
    assert crossing.status == "error"
    assert "expected" not in crossing.fields


def test_bounded_str_too_long_after_redaction_holds() -> None:
    schema = _schema(tight=FieldSpec(type=FieldType.BOUNDED_STR, max_len=8))
    ctx = _ctx(schema)
    crossing = ResultBoundary().cross({"tight": "this is way longer than eight chars"}, ctx)
    assert crossing.status == "needs_review"
    assert "tight" not in crossing.fields


def test_empty_result_is_unavailable() -> None:
    ctx = _ctx()
    crossing = ResultBoundary().cross({}, ctx)
    assert crossing.status == "unavailable"
    assert crossing.fields == {}


def test_missing_required_field_holds() -> None:
    schema = _schema(matter=FieldSpec(type=FieldType.INT, required=True))
    ctx = _ctx(schema)
    crossing = ResultBoundary().cross({"gl_ok": True}, ctx)  # 'matter' absent
    assert crossing.status == "needs_review"


# --- the bypass / leak self-check (runtime form of the WS1-M5 lint) ------- #


def test_leak_self_check_fails_closed() -> None:
    """A vault value that would serialize into a crossing → raise, do not cross."""
    schema = _schema()
    ctx = _ctx(schema)
    # A value the pattern layer cannot detect, pre-seeded in the vault, then
    # smuggled into a BoundedStr — the tokenizer won't catch it, so the
    # fail-closed self-check must.
    ctx.vault.store("XZ9QKV", "TOK")
    with pytest.raises(BoundaryLeakError):
        ResultBoundary().cross({"note": "the passphrase is XZ9QKV"}, ctx)


def test_wiring_check_detects_a_planted_leak() -> None:
    ctx = _ctx()
    ctx.vault.store("planted-secret", "TOK")
    leaky = Crossing(
        crossing_id="c",
        run_id="run-1",
        agent="a",
        schema_id="policy_v1",
        fields={"note": BoundedStr(text="oops planted-secret leaked")},
        status="verified",
    )
    result = wiring_check(leaky, ctx.vault)
    assert not result.ok
    assert "planted-secret" in result.leaked_values


def test_wiring_check_passes_clean_crossing() -> None:
    ctx = _ctx()
    ctx.vault.store("a@b.com", "EMAIL")
    clean = Crossing(
        crossing_id="c",
        run_id="run-1",
        agent="a",
        schema_id="policy_v1",
        fields={"note": BoundedStr(text="contact EMAIL_1")},
        status="verified",
        tokens=["EMAIL_1"],
    )
    assert wiring_check(clean, ctx.vault).ok


# --- provenance is written on every crossing (crossed AND held) ----------- #


def test_held_crossing_still_logs_decision_held() -> None:
    ctx = _ctx()
    ResultBoundary().cross({"gl_ok": "prose"}, ctx)
    rec = ctx.provenance.records()[-1]
    assert rec.decision == "held"
    assert rec.reason  # non-empty explanation
