"""Event schema round-trip + versioning (R21-R23)."""

from __future__ import annotations

from lab.council.schema import (
    SCHEMA_VERSION,
    ConsultEndPayload,
    ConsultStartPayload,
    Event,
)


def test_event_round_trip() -> None:
    ev = Event(
        type="consult.end",
        session_id="cc-123",
        parent_id="agent-9",
        payload={"model_ids": ["kimi-k2.6"], "ok": True, "cost_usd": 0.01},
    )
    raw = ev.to_json()
    back = Event.from_json(raw)
    assert back.type == "consult.end"
    assert back.session_id == "cc-123"
    assert back.parent_id == "agent-9"
    assert back.payload["model_ids"] == ["kimi-k2.6"]
    assert back.schema_version == SCHEMA_VERSION
    assert back.event_id == ev.event_id
    assert back.ts == ev.ts


def test_unknown_fields_ignored() -> None:
    # forward-compat: subscribers ignore unknown top-level fields (R23)
    raw = (
        '{"schema_version": 1, "event_id": "3f7d2c1e-0000-4000-8000-000000000000",'
        ' "ts": 1.0, "type": "consult.start", "session_id": "s",'
        ' "future_field": "whatever", "payload": {"mode": "advise"}}'
    )
    ev = Event.from_json(raw)
    assert ev.type == "consult.start"
    assert not hasattr(ev, "future_field")


def test_consult_payload_models() -> None:
    start = ConsultStartPayload(mode="panel", tag="general", model_ids=["a", "b"])
    assert start.model_dump()["model_ids"] == ["a", "b"]
    end = ConsultEndPayload(model_ids=["a"], cost_usd=0.02, failed_members=["b"])
    assert end.ok is True
    assert end.failed_members == ["b"]


def test_default_event_type_validated() -> None:
    ev = Event(type="agent.spawn", payload={})
    assert ev.type == "agent.spawn"
