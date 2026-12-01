"""G-C2 recordkeeping — retention schedule, legal hold, purge, e-discovery export."""

from __future__ import annotations

from datetime import UTC, datetime

from lab.platform.records_retention import (
    ExportQuery,
    LegalHold,
    RecordClass,
    RetentionPolicy,
    RetentionRule,
    WormProvenanceSink,
    verify_export_signature,
)
from lab.platform.result_boundary.provenance import ProvenanceRecord
from lab.platform.signing import generate_keypair


def _rec(crossing_id: str, ts: str, *, agent: str = "checker") -> ProvenanceRecord:
    return ProvenanceRecord(
        crossing_id=crossing_id,
        run_id="r1",
        ts=ts,
        agent=agent,
        schema_id="s1",
        field_names=["a"],
        token_ids=[],
        content_hash="0" * 64,
        redaction_summary={},
        decision="crossed",
        reason="",
    )


def _t(year: int) -> str:
    return datetime(year, 1, 1, tzinfo=UTC).isoformat()


def _now(year: int) -> datetime:
    return datetime(year, 6, 1, tzinfo=UTC)


# ---------------------------------------------------------------- retention


def test_retention_policy_retain_until_from_creation() -> None:
    policy = RetentionPolicy(
        [RetentionRule(record_class=RecordClass.SAR, retention_years=5.0, legal_basis="BSA")]
    )
    rec = _rec("c1", _t(2020))
    expiry = policy.retain_until(rec, RecordClass.SAR)
    # created 2020-01-01 + ~5y ⇒ ~2025-01
    assert expiry.year == 2024 or expiry.year == 2025
    assert expiry > datetime(2024, 12, 1, tzinfo=UTC)


def test_retention_default_rule_and_missing_raises() -> None:
    policy = RetentionPolicy([], default_rule=None)
    try:
        policy.rule_for(RecordClass.SAR)
    except KeyError:
        pass
    else:
        raise AssertionError("expected KeyError for unscheduled class with no default")


def test_purge_removes_past_retention_keeps_within() -> None:
    policy = RetentionPolicy(
        [RetentionRule(record_class=RecordClass.SAR, retention_years=5.0, legal_basis="BSA")]
    )
    sink = WormProvenanceSink(policy, default_record_class=RecordClass.SAR)
    sink.append(_rec("old", _t(2010)))  # expires ~2015 — past
    sink.append(_rec("fresh", _t(2024)))  # expires ~2029 — within

    report = sink.purge_expired(_now(2026), actor="officer")
    purged_ids = {o.crossing_id for o in report.purged}
    retained_ids = {o.crossing_id for o in report.retained}
    assert purged_ids == {"old"}
    assert retained_ids == {"fresh"}
    # WORM disposal tombstones the slot but the surviving chain still verifies
    assert [r.crossing_id for r in sink.records()] == ["fresh"]
    v = sink.verify_chain()
    assert v.intact is True
    assert v.n_purged == 1


def test_legal_hold_freezes_past_retention_record_release_reenables() -> None:
    policy = RetentionPolicy(
        [RetentionRule(record_class=RecordClass.SAR, retention_years=5.0, legal_basis="BSA")]
    )
    sink = WormProvenanceSink(policy, default_record_class=RecordClass.SAR)
    sink.append(_rec("old", _t(2010)))  # long past retention by 2026

    hold = LegalHold("MATTER-42", lambda r: r.crossing_id == "old")
    sink.place_hold(hold, actor="counsel", now=_now(2026))

    # Held ⇒ purge must skip it even though it is past retention.
    report = sink.purge_expired(_now(2026), actor="officer")
    assert report.purged == []
    held = [o for o in report.retained if o.action == "retained_legal_hold"]
    assert len(held) == 1
    assert held[0].held_by == "MATTER-42"
    assert [r.crossing_id for r in sink.records()] == ["old"]

    # Release ⇒ now purgeable again.
    sink.release_hold("MATTER-42", actor="counsel", now=_now(2026))
    report2 = sink.purge_expired(_now(2026), actor="officer")
    assert {o.crossing_id for o in report2.purged} == {"old"}
    assert sink.records() == ()


# ------------------------------------------------------------------- export


def test_export_by_matter_returns_matching_with_intact_attestation() -> None:
    sink = WormProvenanceSink()
    sink.append(_rec("a", _t(2020)))
    sink.append(_rec("b", _t(2021)))
    sink.append(_rec("c", _t(2022)))

    hold = LegalHold("M-7", lambda r: r.crossing_id in {"a", "c"})
    sink.place_hold(hold, actor="counsel", now=_now(2026))

    bundle = sink.export(ExportQuery(matter_id="M-7"), now=_now(2026))
    assert {r.crossing_id for r in bundle.records} == {"a", "c"}
    assert bundle.verification.intact is True
    assert bundle.verification.first_break_index is None


def test_export_by_time_range_and_class() -> None:
    sink = WormProvenanceSink()
    sink.append_classified(_rec("sar1", _t(2020)), RecordClass.SAR)
    sink.append_classified(_rec("cross1", _t(2021)), RecordClass.PROVENANCE_CROSSING)
    sink.append_classified(_rec("sar2", _t(2023)), RecordClass.SAR)

    # class filter
    by_class = sink.export(ExportQuery(record_class=RecordClass.SAR), now=_now(2026))
    assert {r.crossing_id for r in by_class.records} == {"sar1", "sar2"}

    # time-range filter (inclusive of 2021-01-01 .. 2023-06-01)
    by_range = sink.export(
        ExportQuery(start_ts=_t(2021), end_ts=_now(2023).isoformat()), now=_now(2026)
    )
    assert {r.crossing_id for r in by_range.records} == {"cross1", "sar2"}


def test_export_attestation_can_be_signed_and_verified() -> None:
    priv_pem, pub_pem = generate_keypair()
    sink = WormProvenanceSink()
    sink.append(_rec("a", _t(2020)))
    sink.append(_rec("b", _t(2021)))

    bundle = sink.export(ExportQuery(), now=_now(2026), signing_key=priv_pem)
    assert bundle.signature is not None
    assert verify_export_signature(pub_pem, bundle) is True

    # A different keypair must not verify.
    _, other_pub = generate_keypair()
    assert verify_export_signature(other_pub, bundle) is False


def test_export_tampered_store_surfaces_break_in_attestation() -> None:
    sink = WormProvenanceSink()
    sink.append(_rec("a", _t(2020)))
    sink.append(_rec("b", _t(2021)))
    # tamper index 0
    sink._entries[0] = sink._entries[0].model_copy(update={"record": _rec("a-EDIT", _t(2020))})

    bundle = sink.export(ExportQuery(), now=_now(2026))
    assert bundle.verification.intact is False
    assert bundle.verification.first_break_index == 0
