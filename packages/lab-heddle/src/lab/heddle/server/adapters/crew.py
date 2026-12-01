"""crew adapter — Claude-session roster + write-claims from PG db ``lab`` (ADR-069)."""

from __future__ import annotations

import os
from typing import Any

import psycopg
from lab.heddle.server.adapters.base import PollingAdapter
from lab.heddle.server.envelope import Fidelity, HeddleEvent, Source

_ROSTER_SQL = """
    SELECT session_id, name, role, status, branch, activity,
           EXTRACT(EPOCH FROM (now() - last_seen)) AS age_s
    FROM crew_session ORDER BY name
"""
_CLAIMS_SQL = "SELECT session_id, resource FROM crew_claim WHERE active ORDER BY resource"


def _lab_dsn() -> str:
    return os.environ.get("LAB_PG_DSN", "postgresql:///lab")


class CrewAdapter(PollingAdapter):
    name = "crew"
    interval_s = 5.0

    def __init__(self, dsn: str | None = None) -> None:
        super().__init__()
        self._dsn = dsn or _lab_dsn()
        self._seen: dict[str, dict[str, Any]] = {}

    def poll(self) -> list[HeddleEvent]:
        with psycopg.connect(self._dsn, connect_timeout=3) as conn, conn.cursor() as cur:
            cur.execute(_ROSTER_SQL)
            sessions = cur.fetchall()
            cur.execute(_CLAIMS_SQL)
            claims = cur.fetchall()
        by_session: dict[str, list[str]] = {}
        for sid, path in claims:
            by_session.setdefault(str(sid), []).append(str(path))
        current: dict[str, dict[str, Any]] = {}
        for sid, name, role, status, branch, activity, age_s in sessions:
            current[str(sid)] = {
                "name": name,
                "role": role,
                "status": status,
                "branch": branch,
                "activity": activity,
                "age_s": float(age_s) if age_s is not None else None,
                "claims": by_session.get(str(sid), []),
            }
        out: list[HeddleEvent] = []
        for sid, state in current.items():
            if self._seen.get(sid) != state:
                out.append(
                    HeddleEvent(
                        source=Source.CREW,
                        entity=f"session:crew:{state['name']}",
                        type="crew.session.update" if sid in self._seen else "crew.session.join",
                        fidelity=Fidelity.LIVE_EXACT,
                        payload=state,
                    )
                )
        for sid, prev in self._seen.items():
            if sid not in current:
                out.append(
                    HeddleEvent(
                        source=Source.CREW,
                        entity=f"session:crew:{prev['name']}",
                        type="crew.session.gone",
                        fidelity=Fidelity.LIVE_EXACT,
                        payload={},
                    )
                )
        self._seen = current
        return out
