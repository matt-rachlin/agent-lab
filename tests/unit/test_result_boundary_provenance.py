"""Provenance log: append-only, record shape (keys + token ids only, never values).

Spec: docs/plans/plan-result-minimization-boundary-2026-07-12.md §6 (F4).
"""

from __future__ import annotations

from pathlib import Path

from lab.platform.result_boundary.boundary import CrossContext, ResultBoundary
from lab.platform.result_boundary.envelope import (
    CrossingSchema,
    FieldSpec,
    FieldType,
)
from lab.platform.result_boundary.provenance import (
    InMemoryProvenanceSink,
    JsonlProvenanceSink,
    ProvenanceLog,
    ProvenanceRecord,
    utc_now_iso,
)


def _record(**over: object) -> ProvenanceRecord:
    base: dict[str, object] = {
        "crossing_id": "c1",
        "run_id": "r1",
        "ts": utc_now_iso(),
        "agent": "checker",
        "schema_id": "s1",
        "field_names": ["a", "b"],
        "token_ids": ["SSN_1"],
        "content_hash": "0" * 64,
        "redaction_summary": {"SSN": 1},
        "decision": "crossed",
        "reason": "",
    }
    base.update(over)
    return ProvenanceRecord.model_validate(base)


def test_inmemory_append_only_and_queryable() -> None:
    log = ProvenanceLog(InMemoryProvenanceSink())
    log.record(_record(crossing_id="c1"))
    log.record(_record(crossing_id="c2", decision="held"))
    recs = log.records()
    assert [r.crossing_id for r in recs] == ["c1", "c2"]
    # Append-only: no API mutates prior records; recording more only appends.
    log.record(_record(crossing_id="c3"))
    assert [r.crossing_id for r in log.records()] == ["c1", "c2", "c3"]


def test_jsonl_sink_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "prov" / "crossings.jsonl"
    log = ProvenanceLog(JsonlProvenanceSink(path))
    log.record(_record(crossing_id="c1"))
    log.record(_record(crossing_id="c2"))
    assert path.exists()
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2  # one JSON object per line, append-only
    recs = log.records()
    assert [r.crossing_id for r in recs] == ["c1", "c2"]


def test_record_carries_keys_and_token_ids_never_values() -> None:
    """The end-to-end record must contain field KEYS + token IDS, no raw values."""
    schema = CrossingSchema(
        schema_id="policy_v1",
        fields={
            "gl_ok": FieldSpec(type=FieldType.BOOL),
            "note": FieldSpec(type=FieldType.BOUNDED_STR, max_len=128),
        },
    )
    log = ProvenanceLog(InMemoryProvenanceSink())
    ctx = CrossContext.for_run(run_id="r1", agent="checker", schema=schema, provenance=log)
    secret_email = "insured-party@example.com"
    secret_ssn = "078-05-1120"
    ResultBoundary().cross(
        {"gl_ok": False, "note": f"claimant {secret_email} ssn {secret_ssn}"}, ctx
    )

    rec = log.records()[-1]
    blob = rec.model_dump_json()
    # keys present, token ids present:
    assert "gl_ok" in rec.field_names
    assert "note" in rec.field_names
    assert rec.token_ids  # tokens were referenced
    assert rec.redaction_summary.get("EMAIL") == 1
    assert rec.redaction_summary.get("SSN") == 1
    # raw values ABSENT from the entire serialized record:
    assert secret_email not in blob
    assert secret_ssn not in blob
    assert rec.decision == "crossed"


def test_log_defaults_to_inmemory_sink() -> None:
    log = ProvenanceLog()
    log.record(_record())
    assert len(log.records()) == 1
