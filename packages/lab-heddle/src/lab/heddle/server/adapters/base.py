"""Adapter base: a cancellable poll loop with typed freshness tracking.

Most lab sources are sync clients (psycopg, redis-py, subprocess); ``poll()``
runs in a worker thread via ``asyncio.to_thread`` so one slow source never
stalls the hub. Push-shaped sources (pub/sub, streams) override ``start`` and
run their own listener threads, reusing the freshness bookkeeping.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable

from lab.heddle.server.envelope import Freshness, FreshnessReport, HeddleEvent

log = logging.getLogger("lab.heddle.server")

#: A source with no successful contact for this long reports STALE.
STALE_AFTER_S = 30.0


class PollingAdapter:
    """Poll a sync source every ``interval_s``; emit deltas as events."""

    name = "base"
    interval_s = 5.0

    def __init__(self) -> None:
        self._emit: Callable[[HeddleEvent], None] | None = None
        self._task: asyncio.Task[None] | None = None
        self._last_ok: float | None = None
        self._last_error: str = ""
        self._live = False

    # -- Adapter contract ----------------------------------------------------
    async def start(self, emit: Callable[[HeddleEvent], None]) -> None:
        self._emit = emit
        self._task = asyncio.create_task(self._loop(), name=f"heddle-adapter-{self.name}")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    def freshness(self) -> FreshnessReport:
        if self._last_ok is None:
            state = Freshness.UNREACHABLE if self._last_error else Freshness.UNKNOWN
            return FreshnessReport(source=self.name, state=state, detail=self._last_error)
        age = time.monotonic() - self._last_ok
        if age > STALE_AFTER_S + self.interval_s:
            state = Freshness.STALE
        elif self._live:
            state = Freshness.LIVE
        else:
            state = Freshness.DURABLE_ONLY
        return FreshnessReport(source=self.name, state=state, detail=self._last_error, age_s=age)

    # -- subclass surface ------------------------------------------------------
    def poll(self) -> list[HeddleEvent]:
        """Read the source (sync, worker thread); return NEW events since last poll."""
        raise NotImplementedError

    # -- internals -------------------------------------------------------------
    def mark_ok(self, *, live: bool = True) -> None:
        self._last_ok = time.monotonic()
        self._live = live
        self._last_error = ""

    def mark_error(self, err: Exception | str) -> None:
        self._last_error = str(err)[:200]

    def emit(self, event: HeddleEvent) -> None:
        if self._emit is not None:
            self._emit(event)

    async def _loop(self) -> None:
        while True:
            try:
                events = await asyncio.to_thread(self.poll)
                self.mark_ok(live=True)
                for ev in events:
                    self.emit(ev)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.mark_error(exc)
                log.debug("adapter %s poll error: %s", self.name, exc)
            await asyncio.sleep(self.interval_s)
