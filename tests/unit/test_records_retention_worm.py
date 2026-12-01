"""G-C2 recordkeeping — WORM tamper-evidence + Part 11 audit trail."""

from __future__ import annotations

from datetime import UTC, datetime

from lab.platform.records_retention import (
    RecordClass,
    WormProvenanceSink,
)
from lab.platform.result_boundary.provenance import ProvenanceLog, ProvenanceRecord


def _rec(crossing_id: str, ts: str, *, agent: str = "checker") -> ProvenanceRecord:
    return ProvenanceRecord(
        crossing_id=crossing_id,
        run_id="r1",
        ts=ts,
        agent=agent,
        schema_id="s1",
        field_names=["a", "b"],
        token_ids=["SSN_1"],
        content_hash="0" * 64,
        redaction_summary={"SSN": 1},
        decision="crossed",
        reason="",
    )


def _t(year: int) -> str:
    return datetime(year, 1, 1, tzinfo=UTC).isoformat()


def test_append_chains_and_verifies_intact() -> None:
    sink = WormProvenanceSink()
    sink.append(_rec("c1", _t(2020)))
    sink.append(_rec("c2", _t(2021)))
    sink.append(_rec("c3", _t(2022)))

    v = sink.verify_chain()
    assert v.intact is True
    assert v.first_break_index is None
    assert v.n_records == 3
    assert v.tip_hash is not None
    # each entry links to the prior's hash; first has no predecessor
    entries = sink.entries()
    assert entries[0].prev_hash is None
    assert entries[1].prev_hash == entries[0].entry_hash
    assert entries[2].prev_hash == entries[1].entry_hash


def test_usable_as_provenance_sink_via_log() -> None:
    """Drops into ProvenanceLog like the in-memory/JSONL sinks (Protocol conformance)."""
    sink = WormProvenanceSink()
    log = ProvenanceLog(sink)
    log.record(_rec("c1", _t(2020)))
    log.record(_rec("c2", _t(2021)))
    assert [r.crossing_id for r in log.records()] == ["c1", "c2"]


def test_no_update_or_delete_api_exposed() -> None:
    """WORM: the sink offers no public mutation of stored records beyond purge."""
    sink = WormProvenanceSink()
    for name in ("update", "delete", "remove", "edit", "set_record", "pop"):
        assert not hasattr(sink, name)


def test_tampered_record_breaks_chain_at_index() -> None:
    sink = WormProvenanceSink()
    sink.append(_rec("c1", _t(2020)))
    sink.append(_rec("c2", _t(2021)))
    sink.append(_rec("c3", _t(2022)))
    assert sink.verify_chain().intact is True

    # Post-hoc edit index 1's payload while keeping the stored entry_hash: the
    # recomputed content hash no longer matches ⇒ tamper detected at index 1.
    tampered = _rec("c2-EDITED", _t(2021))
    sink._entries[1] = sink._entries[1].model_copy(update={"record": tampered})

    v = sink.verify_chain()
    assert v.intact is False
    assert v.first_break_index == 1
    assert "tamper" in v.reason.lower()


def test_append_place_hold_release_purge_are_audit_trailed() -> None:
    sink = WormProvenanceSink()
    sink.append(_rec("c1", _t(2020)))
    from lab.platform.records_retention import LegalHold

    hold = LegalHold("MATTER-1", lambda r: r.crossing_id == "c1")
    now = datetime(2030, 1, 1, tzinfo=UTC)
    sink.place_hold(hold, actor="counsel", now=now)
    sink.release_hold("MATTER-1", actor="counsel", now=now)
    sink.purge_expired(now, actor="records-officer")

    actions = [(e.action, e.actor) for e in sink.audit_trail()]
    assert ("append", "checker") in actions
    assert ("place_hold", "counsel") in actions
    assert ("release_hold", "counsel") in actions
    assert ("purge", "records-officer") in actions


def test_default_record_class_used_on_bare_append() -> None:
    sink = WormProvenanceSink(default_record_class=RecordClass.SAR)
    sink.append(_rec("c1", _t(2020)))
    assert sink.entries()[0].record_class is RecordClass.SAR
