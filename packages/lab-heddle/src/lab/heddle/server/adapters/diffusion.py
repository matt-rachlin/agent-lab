"""diffusion adapter — live deltas over ``gen_jobs`` (§5 optional live events).

Polls the diffusion domain's job table and emits an event when a job first
appears or changes status (queued → running → succeeded/failed). Events land on
the ``gallery`` topic (via the ``Source.DIFFUSION`` branch in ``topics_for``) so a
Gallery / GenQueue view can cheaply re-fetch REST detail on a nudge. Defensive:
a missing table or down PG yields no events, never raises — the hub's freshness
bookkeeping records the source as degraded.
"""

from __future__ import annotations

import os

import psycopg
from lab.heddle.server.adapters.base import PollingAdapter
from lab.heddle.server.envelope import Fidelity, HeddleEvent, Source


def _lab_dsn() -> str:
    return os.environ.get("LAB_PG_DSN", "postgresql:///lab")


class DiffusionAdapter(PollingAdapter):
    name = "diffusion"
    interval_s = 3.0

    def __init__(self) -> None:
        super().__init__()
        #: job id → last-seen status, so we only emit on new job / status change.
        self._seen: dict[int, str] = {}

    def poll(self) -> list[HeddleEvent]:
        rows = self._recent_jobs()
        out: list[HeddleEvent] = []
        for job_id, status, backend, model_id in rows:
            prev = self._seen.get(job_id)
            if prev == status:
                continue
            self._seen[job_id] = status
            out.append(
                HeddleEvent(
                    source=Source.DIFFUSION,
                    entity=f"gen-job:{job_id}",
                    type=f"diffusion.job.{status}",
                    fidelity=Fidelity.LIVE_EXACT,
                    payload={
                        "job_id": job_id,
                        "status": status,
                        "backend": backend,
                        "model_id": model_id,
                    },
                )
            )
        return out

    def _recent_jobs(self) -> list[tuple[int, str, str, str | None]]:
        try:
            with psycopg.connect(_lab_dsn(), connect_timeout=5) as conn, conn.cursor() as cur:
                cur.execute(
                    "SELECT id, status, backend, model_id FROM gen_jobs ORDER BY id DESC LIMIT 200"
                )
                return [(int(r[0]), r[1], r[2], r[3]) for r in cur.fetchall()]
        except Exception:
            return []
