"""Runs adapter — the substrate event log (PG db ``heddle``) as envelope events.

Postgres is the truth (ADR-062); a ULID cursor over ``events.id`` gives an
incremental, gap-free-enough feed at ~1.5 s latency without touching the
per-run Valkey streams (which remain the low-latency path for Phase 1's
per-run cockpit). Startup adds an idempotent index on ``events(id)`` — ULIDs
are lexicographically time-ordered, so ``id > cursor`` is the global order.
"""

from __future__ import annotations

import json
from typing import Any

import psycopg
from lab.heddle.runs.store import default_dsn
from lab.heddle.server.adapters.base import PollingAdapter
from lab.heddle.server.envelope import Fidelity, HeddleEvent, Source, run_entity

_INDEX_SQL = "CREATE INDEX IF NOT EXISTS events_id_idx ON events (id)"
_POLL_SQL = """
    SELECT id, run_id, seq, type, source, caused_by, ts, payload
    FROM events WHERE id > %s ORDER BY id LIMIT 500
"""
_SEED_SQL = "SELECT COALESCE(MAX(id), '') FROM events"


class RunsAdapter(PollingAdapter):
    name = "runs"
    interval_s = 1.5

    def __init__(self, dsn: str | None = None) -> None:
        super().__init__()
        self._dsn = dsn or default_dsn()
        self._cursor: str | None = None

    def poll(self) -> list[HeddleEvent]:
        with psycopg.connect(self._dsn, connect_timeout=3) as conn, conn.cursor() as cur:
            if self._cursor is None:
                cur.execute(_INDEX_SQL)
                conn.commit()
                cur.execute(_SEED_SQL)
                row = cur.fetchone()
                self._cursor = str(row[0]) if row else ""
                return []
            cur.execute(_POLL_SQL, (self._cursor,))
            rows = cur.fetchall()
        out: list[HeddleEvent] = []
        for ev_id, run_id, seq, ev_type, ev_source, caused_by, ts, payload in rows:
            self._cursor = str(ev_id)
            pl: dict[str, Any] = payload if isinstance(payload, dict) else json.loads(payload)
            out.append(
                HeddleEvent(
                    id=str(ev_id),
                    source=Source.RUNS,
                    entity=run_entity(str(run_id)),
                    seq=int(seq),
                    type=f"runs.{ev_type}",
                    ts=ts,
                    caused_by=str(caused_by) if caused_by else None,
                    fidelity=Fidelity.LIVE_EXACT,
                    payload={"event_source": ev_source, **pl},
                )
            )
        return out
