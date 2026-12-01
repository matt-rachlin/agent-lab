"""Collector persistence + idempotency (R26, R29).

``persist_event`` decodes a §4 bus envelope and writes ``council.events``
idempotently on ``event_id`` — the same guarantee the hook relies on so a
TUI-embedded collector and a standalone one never double-count. Uses a
throwaway schema (``council_test_<rand>``) like the ledger integration tests.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from psycopg import sql
from psycopg_pool import ConnectionPool

from lab.council.collector import persist_event
from lab.council.ledger import migrate
from lab.council.schema import Event


def _agent_spawn_envelope(session_id: str = "cc-1") -> dict[str, Any]:
    ev = Event(
        type="agent.spawn",
        session_id=session_id,
        parent_id=None,
        payload={"agent_type": "code-reviewer", "description": "d", "tool": "Agent"},
    )
    return ev.model_dump()


def test_persist_event_rejects_malformed() -> None:
    # No DB touched — a non-envelope dict returns False before any insert.
    assert persist_event({"not": "an envelope"}) is False
    assert persist_event({"type": "not-a-real-type"}) is False


@pytest.mark.integration
def test_persist_event_idempotent(pg_schema: tuple[str, ConnectionPool[Any]]) -> None:
    schema, pool = pg_schema
    migrate(schema=schema, pool=pool)
    env = _agent_spawn_envelope()
    assert persist_event(env, schema=schema, pool=pool) is True
    # Same event_id again → harmless no-op (on conflict do nothing).
    assert persist_event(env, schema=schema, pool=pool) is True
    with pool.connection() as conn:
        count = conn.execute(
            sql.SQL("select count(*) from {}.events").format(sql.Identifier(schema))
        ).fetchone()
    assert count is not None
    assert count[0] == 1


@pytest.mark.integration
def test_persist_distinct_events(pg_schema: tuple[str, ConnectionPool[Any]]) -> None:
    schema, pool = pg_schema
    migrate(schema=schema, pool=pool)
    ids = set()
    for _ in range(3):
        env = _agent_spawn_envelope()
        ids.add(env["event_id"])
        assert persist_event(env, schema=schema, pool=pool) is True
    with pool.connection() as conn:
        rows = conn.execute(
            sql.SQL("select event_id, type, payload from {}.events").format(sql.Identifier(schema))
        ).fetchall()
    assert len(rows) == 3
    assert {str(r[0]) for r in rows} == ids
    assert all(r[1] == "agent.spawn" for r in rows)
    assert all(r[2]["agent_type"] == "code-reviewer" for r in rows)


@pytest.mark.integration
def test_persist_from_wire_json(pg_schema: tuple[str, ConnectionPool[Any]]) -> None:
    # A round-trip through the actual bus JSON (what the collector decodes).
    import json

    schema, pool = pg_schema
    migrate(schema=schema, pool=pool)
    ev = Event(type="agent.stop", session_id="cc-9", payload={"ok": True})
    wire = json.loads(ev.to_json())
    assert persist_event(wire, schema=schema, pool=pool) is True
    row = None
    with pool.connection() as conn:
        row = conn.execute(
            sql.SQL("select session_id, type from {}.events where event_id = %s").format(
                sql.Identifier(schema)
            ),
            (uuid.UUID(ev.event_id),),
        ).fetchone()
    assert row == ("cc-9", "agent.stop")
