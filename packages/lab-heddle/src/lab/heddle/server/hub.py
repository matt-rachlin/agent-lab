"""The hub: adapters emit → topic fanout → per-client coalesced queues.

Backpressure discipline (spec §4.4, ported from the substrate TUIs): events
batch per topic and flush at ≤~30 fps per client; a slow client's queue is
bounded and drops OLDEST-first for ephemera-heavy topics (``fleet``/``infra``)
while per-run topics block the producer side never — the durable store is
always there for backfill, so a dropped live frame is recoverable by design.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Protocol

from lab.heddle.server.envelope import FreshnessReport, HeddleEvent, topics_for

log = logging.getLogger("lab.heddle.server")

#: Max buffered events per (client, topic) between flushes.
QUEUE_CAP = 2000
#: Per-client flush interval — one frame per topic per tick at most.
FLUSH_INTERVAL_S = 0.033
#: Status (freshness) frame cadence.
STATUS_INTERVAL_S = 5.0


class Adapter(Protocol):
    """The contract every source adapter implements (design §4.2)."""

    name: str

    async def start(self, emit: Callable[[HeddleEvent], None]) -> None:
        """Begin producing events; return once background tasks are launched."""
        ...

    async def stop(self) -> None: ...

    def freshness(self) -> FreshnessReport: ...


class _Client:
    """One WebSocket subscriber: its topics + pending event batches."""

    def __init__(self, client_id: str) -> None:
        self.client_id = client_id
        self.topics: set[str] = set()
        self.pending: dict[str, list[HeddleEvent]] = defaultdict(list)
        self.dropped: int = 0
        self.wake = asyncio.Event()

    def enqueue(self, topic: str, event: HeddleEvent) -> None:
        buf = self.pending[topic]
        if len(buf) >= QUEUE_CAP:
            del buf[0]
            self.dropped += 1
        buf.append(event)
        self.wake.set()

    def drain(self) -> dict[str, list[HeddleEvent]]:
        # Only hand back topics the client is still subscribed to — events queued
        # before an unsubscribe must not leak out after it. All pending is still
        # cleared (the unsubscribed topic's events are simply dropped).
        out = {t: evs for t, evs in self.pending.items() if evs and t in self.topics}
        self.pending = defaultdict(list)
        self.wake.clear()
        return out


class Hub:
    """Adapter registry + topic fanout + freshness aggregation."""

    def __init__(self) -> None:
        self._adapters: list[Adapter] = []
        self._clients: dict[str, _Client] = {}
        self._lock = asyncio.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._started = False
        self._last_emit: dict[str, float] = {}
        self._taps: list[Callable[[HeddleEvent], None]] = []
        #: Optional snapshot providers keyed by topic prefix (indexer plugs in).
        self.snapshot_providers: dict[str, Callable[[str], Awaitable[object]]] = {}

    # -- adapter side -------------------------------------------------------
    def add_adapter(self, adapter: Adapter) -> None:
        self._adapters.append(adapter)

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        for a in self._adapters:
            try:
                await a.start(self.emit)
            except Exception:  # one broken adapter never blocks the rest
                log.exception("adapter %s failed to start", a.name)
        self._started = True

    async def stop(self) -> None:
        for a in self._adapters:
            with contextlib.suppress(Exception):
                await a.stop()
        self._started = False

    def emit(self, event: HeddleEvent) -> None:
        """Thread-safe ingest: adapters may call from worker threads."""
        loop = self._loop
        if loop is None:
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            self._route(event)
        else:
            loop.call_soon_threadsafe(self._route, event)

    def _route(self, event: HeddleEvent) -> None:
        self._last_emit[event.source.value] = time.monotonic()
        for tap in self._taps:
            try:
                tap(event)
            except Exception:
                log.exception("hub tap failed")
        for topic in topics_for(event):
            for client in self._clients.values():
                if topic in client.topics:
                    client.enqueue(topic, event)

    def add_tap(self, tap: Callable[[HeddleEvent], None]) -> None:
        """Register an in-process consumer of EVERY event (the indexer's feed)."""
        self._taps.append(tap)

    # -- client side --------------------------------------------------------
    def register_client(self, client_id: str) -> _Client:
        c = _Client(client_id)
        self._clients[client_id] = c
        return c

    def unregister_client(self, client_id: str) -> None:
        self._clients.pop(client_id, None)

    # -- status -------------------------------------------------------------
    def freshness(self) -> list[FreshnessReport]:
        return [a.freshness() for a in self._adapters]

    @property
    def started(self) -> bool:
        return self._started
