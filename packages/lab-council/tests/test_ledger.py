"""Ledger insert / outcome / hit-rate against real local Postgres (R24-R26).

Uses a throwaway schema (``council_test_<rand>``) so the real
``council db migrate`` logic is exercised end-to-end, then dropped in
teardown. Marked ``integration`` (needs db ``m``) per repo convention.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from psycopg import sql
from psycopg_pool import ConnectionPool

from lab.council.ledger import migrate, queries
from lab.council.schema import Event

pytestmark = pytest.mark.integration


def test_migrate_is_idempotent(pg_schema: tuple[str, ConnectionPool[Any]]) -> None:
    schema, pool = pg_schema
    applied = migrate(schema=schema, pool=pool)
    assert 1 in applied
    # second run applies nothing
    again = migrate(schema=schema, pool=pool)
    assert again == []
    # tables exist
    with pool.connection() as conn:
        rows = conn.execute(
            "select table_name from information_schema.tables where table_schema = %s",
            (schema,),
        ).fetchall()
    names = {r[0] for r in rows}
    assert {"consultations", "events", "outcomes", "schema_migrations"} <= names


def test_insert_consultation_and_outcome(pg_schema: tuple[str, ConnectionPool[Any]]) -> None:
    schema, pool = pg_schema
    migrate(schema=schema, pool=pool)
    cid = uuid.uuid4()
    queries.insert_consultation(
        consultation_id=cid,
        session_id="cc-1",
        parent_id=None,
        mode="advise",
        tag="general",
        model_ids=["kimi-k2.6"],
        tokens_in=10,
        tokens_out=20,
        cost_usd=0.01,
        latency_ms=1234,
        ok=True,
        schema=schema,
        pool=pool,
    )
    # idempotent on id
    queries.insert_consultation(
        consultation_id=cid,
        session_id="cc-1",
        parent_id=None,
        mode="advise",
        tag="general",
        model_ids=["kimi-k2.6"],
        tokens_in=10,
        tokens_out=20,
        cost_usd=0.01,
        latency_ms=1234,
        ok=True,
        schema=schema,
        pool=pool,
    )
    row = queries.get_consultation(cid, schema=schema, pool=pool)
    assert row is not None
    assert row.mode == "advise"
    assert row.model_ids == ["kimi-k2.6"]
    assert row.cost_usd == pytest.approx(0.01)

    queries.mark_outcome(
        consultation_id=cid, changed=True, note="switched approach", schema=schema, pool=pool
    )
    # update path
    queries.mark_outcome(consultation_id=cid, changed=False, schema=schema, pool=pool)

    logs = queries.recent_consultations(schema=schema, pool=pool)
    assert len(logs) == 1
    assert logs[0].outcome_marked is True
    assert logs[0].changed is False


def test_unmarked_filter(pg_schema: tuple[str, ConnectionPool[Any]]) -> None:
    schema, pool = pg_schema
    migrate(schema=schema, pool=pool)
    marked = uuid.uuid4()
    unmarked = uuid.uuid4()
    for cid in (marked, unmarked):
        queries.insert_consultation(
            consultation_id=cid,
            session_id="s",
            parent_id=None,
            mode="advise",
            tag="general",
            model_ids=["glm-5.2"],
            tokens_in=None,
            tokens_out=None,
            cost_usd=None,
            latency_ms=None,
            ok=True,
            schema=schema,
            pool=pool,
        )
    queries.mark_outcome(consultation_id=marked, changed=True, schema=schema, pool=pool)
    rows = queries.recent_consultations(unmarked_only=True, schema=schema, pool=pool)
    assert [r.id for r in rows] == [unmarked]


def test_hit_rate_query(pg_schema: tuple[str, ConnectionPool[Any]]) -> None:
    schema, pool = pg_schema
    migrate(schema=schema, pool=pool)
    # 3 consults for kimi-k2.6 on tag general: 2 changed, 1 unchanged -> 0.666
    ids = [uuid.uuid4() for _ in range(3)]
    for cid in ids:
        queries.insert_consultation(
            consultation_id=cid,
            session_id="s",
            parent_id=None,
            mode="advise",
            tag="general",
            model_ids=["kimi-k2.6"],
            tokens_in=1,
            tokens_out=1,
            cost_usd=0.0,
            latency_ms=1,
            ok=True,
            schema=schema,
            pool=pool,
        )
    queries.mark_outcome(consultation_id=ids[0], changed=True, schema=schema, pool=pool)
    queries.mark_outcome(consultation_id=ids[1], changed=True, schema=schema, pool=pool)
    queries.mark_outcome(consultation_id=ids[2], changed=False, schema=schema, pool=pool)

    rates = queries.hit_rates(schema=schema, pool=pool)
    row = next(r for r in rates if r.model_id == "kimi-k2.6" and r.tag == "general")
    assert row.n_marked == 3
    assert row.hit_rate == pytest.approx(2 / 3)


def test_insert_event_idempotent(pg_schema: tuple[str, ConnectionPool[Any]]) -> None:
    schema, pool = pg_schema
    migrate(schema=schema, pool=pool)
    ev = Event(type="consult.start", session_id="s", payload={"mode": "advise"})
    queries.insert_event(ev, schema=schema, pool=pool)
    queries.insert_event(ev, schema=schema, pool=pool)  # idempotent on event_id
    with pool.connection() as conn:
        count = conn.execute(
            sql.SQL("select count(*) from {}.events").format(sql.Identifier(schema))
        ).fetchone()
    assert count is not None
    assert count[0] == 1
