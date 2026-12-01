"""labjobs adapter — live job cards from the Valkey state keys.

Reads the same ``labjobs:jobs`` SET + ``labjobs:job:{id}`` hashes the labjobs
TUI renders (snapshot-then-diff, the proven pattern). Under labjobs v2 (ADR-077)
pueue tasks are joined onto their registered job by ``labjobsd`` rather than
minted as separate ``pueue:<id>`` cards by the retired v1 mirror, but the wire
keys are unchanged so this adapter keeps working. Fail-soft: Valkey down =
UNREACHABLE freshness, nothing else.
"""

from __future__ import annotations

import os
from typing import Any

from lab.heddle.server.adapters.base import PollingAdapter
from lab.heddle.server.envelope import Fidelity, HeddleEvent, Source

from lab.platform.labjobs._protocol import redis_url


class LabjobsAdapter(PollingAdapter):
    name = "labjobs"
    interval_s = 2.0

    def __init__(self, url: str | None = None) -> None:
        super().__init__()
        # Prefer the authed LAB_REDIS_URL: labjobs' own redis_url() deliberately
        # skips the password splice for localhost, but the host :6379 is authed
        # since the gpuw-laptop lockdown.
        self._url = url or os.environ.get("LAB_REDIS_URL") or redis_url()
        self._seen: dict[str, dict[str, Any]] = {}

    def poll(self) -> list[HeddleEvent]:
        import redis

        r: Any = redis.Redis.from_url(self._url, decode_responses=True, socket_timeout=3)
        job_ids: set[str] = set(r.smembers("labjobs:jobs") or set())
        current: dict[str, dict[str, Any]] = {}
        for jid in job_ids:
            h = r.hgetall(f"labjobs:job:{jid}")
            if h:
                current[jid] = dict(h)
        out: list[HeddleEvent] = []
        for jid, state in current.items():
            prev = self._seen.get(jid)
            if prev == state:
                continue
            kind = "labjobs.job.start" if prev is None else "labjobs.job.update"
            out.append(
                HeddleEvent(
                    source=Source.LABJOBS,
                    entity=f"labjob:{jid}",
                    type=kind,
                    fidelity=Fidelity.LIVE_EXACT,
                    payload=state,
                )
            )
        for jid in set(self._seen) - set(current):
            out.append(
                HeddleEvent(
                    source=Source.LABJOBS,
                    entity=f"labjob:{jid}",
                    type="labjobs.job.gone",
                    fidelity=Fidelity.LIVE_EXACT,
                    payload={},
                )
            )
        self._seen = current
        return out
