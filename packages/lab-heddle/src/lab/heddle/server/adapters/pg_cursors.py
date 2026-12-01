"""pg-cursors adapter — append-only lab tables as incremental event feeds.

Bigserial cursor polling (the state-stores report's recipe): `agent_action_log`
(the ADR-013 audit chokepoint — the behavioral ground truth), `experiment_runs`
(one row per sweep cell), `trust_transitions` (the ADR-008 ladder). Rows are
shipped as ``row_to_json`` payloads so schema drift never breaks the adapter.
"""

from __future__ import annotations

import os
from typing import Any

import psycopg
from lab.heddle.server.adapters.base import PollingAdapter
from lab.heddle.server.envelope import Fidelity, HeddleEvent, Source

# experiment_runs keys on run_id (text, no bigserial) — sweep-cell liveness comes
# from the labjobs/files adapters instead; only true append-only bigserial tables here.
_TABLES: dict[str, str] = {
    "agent_action_log": "id",
    "trust_transitions": "id",
}


class PgCursorsAdapter(PollingAdapter):
    name = "pg"
    interval_s = 3.0

    def __init__(self, dsn: str | None = None) -> None:
        super().__init__()
        self._dsn = dsn or os.environ.get("LAB_PG_DSN", "postgresql:///lab")
        self._cursors: dict[str, int] = {}

    def poll(self) -> list[HeddleEvent]:
        out: list[HeddleEvent] = []
        # Advance cursors on a LOCAL copy and commit only after the whole poll
        # succeeds. Otherwise a later table raising would leave an earlier
        # table's cursor already advanced past rows we never returned — silent
        # event loss. Per-table isolation keeps one bad table from affecting
        # the others; on an uncaught error we keep the old cursors and re-emit
        # next tick (at-least-once beats loss).
        new_cursors = dict(self._cursors)
        with psycopg.connect(self._dsn, connect_timeout=3) as conn, conn.cursor() as cur:
            for table, id_col in _TABLES.items():
                try:
                    if table not in new_cursors:
                        cur.execute(f"SELECT COALESCE(MAX({id_col}), 0) FROM {table}")  # pyright: ignore[reportCallIssue,reportArgumentType] — fixed identifiers
                        row = cur.fetchone()
                        new_cursors[table] = int(row[0]) if row else 0
                        continue
                    sql = (
                        f"SELECT {id_col}, row_to_json(t) FROM {table} t "
                        f"WHERE {id_col} > %s ORDER BY {id_col} LIMIT 200"
                    )
                    cur.execute(sql, (new_cursors[table],))  # pyright: ignore[reportArgumentType] — fixed identifiers
                    rows = cur.fetchall()
                except Exception:
                    # One table failing must not advance or drop another's cursor.
                    conn.rollback()
                    continue
                for row_id, payload in rows:
                    new_cursors[table] = int(row_id)
                    pl: dict[str, Any] = dict(payload) if isinstance(payload, dict) else {}
                    exp = pl.get("experiment_slug") or pl.get("exp_slug")
                    entity = f"{table}:{row_id}"
                    if table == "experiment_runs" and exp:
                        entity = f"exp:{exp}"
                    out.append(
                        HeddleEvent(
                            source=Source.PG,
                            entity=entity,
                            type=f"pg.{table}.insert",
                            fidelity=Fidelity.LIVE_EXACT,
                            payload=pl,
                        )
                    )
        self._cursors = new_cursors
        return out
