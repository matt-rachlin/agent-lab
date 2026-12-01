"""Bus → Postgres collector for ``agent.*`` (and any) council events.

The Claude-Code hook (``lab.council.hook``) writes the **bus only** (R29);
the durable ``council.events`` history for the TUI's orchestration tree is
filled asynchronously from the bus by this collector. It runs either as a
standalone sidecar (``council collector``) or embedded in the TUI process
(Part C). Persistence is idempotent on ``event_id`` (R26), so a TUI-embedded
collector and a standalone one may both run without double-counting.

``persist_event`` is the single well-formed-envelope → row routine (reused
by the TUI). ``run_collector`` is the foreground subscribe loop with a
reconnect/backoff and clean SIGINT/SIGTERM shutdown.
"""

from __future__ import annotations

import contextlib
import json
import signal
import threading
import time
from types import FrameType
from typing import Any

from psycopg_pool import ConnectionPool

from lab.council.bus import CHANNEL_EVENTS, redis_url
from lab.council.ledger import queries
from lab.council.ledger.pool import SCHEMA
from lab.council.schema import Event

_RECONNECT_BACKOFF_MAX_S = 30.0


def persist_event(
    payload: dict[str, Any],
    *,
    schema: str = SCHEMA,
    pool: ConnectionPool | None = None,
    dsn_override: str | None = None,
) -> bool:
    """Persist one bus envelope into ``council.events`` idempotently.

    ``payload`` is the decoded ``council:events`` JSON (the full §4 envelope,
    not the inner ``payload`` field). Returns ``True`` if the envelope was
    well-formed and the insert ran (a duplicate ``event_id`` is a harmless
    no-op via ``on conflict do nothing``), ``False`` if the envelope could
    not be parsed into an :class:`Event`.
    """
    try:
        event = Event.model_validate(payload)
    except Exception:
        return False
    queries.insert_event(event, schema=schema, pool=pool, dsn_override=dsn_override)
    return True


class _Stopper:
    """Threading.Event-backed stop flag with SIGINT/SIGTERM installation."""

    def __init__(self) -> None:
        self.event = threading.Event()

    def install_signal_handlers(self) -> None:
        def _handler(_signum: int, _frame: FrameType | None) -> None:
            self.event.set()

        signal.signal(signal.SIGINT, _handler)
        signal.signal(signal.SIGTERM, _handler)

    @property
    def stopped(self) -> bool:
        return self.event.is_set()


def run_collector(
    *,
    schema: str = SCHEMA,
    dsn_override: str | None = None,
    stop: threading.Event | None = None,
    install_signals: bool = True,
    on_status: Any = None,
) -> None:
    """Foreground subscribe loop: ``council:events`` → ``council.events``.

    Reconnects with capped exponential backoff when Valkey drops, and exits
    cleanly on SIGINT/SIGTERM (or when the supplied ``stop`` event is set).
    ``on_status`` — if given — is called with short human strings for logging.
    """
    import redis

    stopper = _Stopper()
    if stop is not None:
        # Bridge an externally-owned stop event into our flag.
        stopper.event = stop
    if install_signals:
        stopper.install_signal_handlers()

    def _log(msg: str) -> None:
        if on_status is not None:
            on_status(msg)

    backoff = 1.0
    while not stopper.stopped:
        try:
            client = redis.Redis.from_url(redis_url(), decode_responses=True)
            ps = client.pubsub(ignore_subscribe_messages=True)
            ps.subscribe(CHANNEL_EVENTS)
            backoff = 1.0
            _log("collector: subscribed to council:events")
            # Poll with a 1s timeout (not the blocking ``listen()``) so a
            # SIGINT/SIGTERM setting ``stopper`` interrupts within ~1s rather
            # than hanging on a blocked socket read.
            while not stopper.stopped:
                msg = ps.get_message(timeout=1.0)
                if msg is None:
                    continue
                if msg.get("type") != "message":
                    continue
                raw = msg.get("data", "")
                if isinstance(raw, bytes):
                    raw = raw.decode("utf-8", "replace")
                try:
                    payload = json.loads(raw)
                except (ValueError, TypeError):
                    continue
                if isinstance(payload, dict):
                    # Never let one bad row kill the subscribe loop.
                    with contextlib.suppress(Exception):
                        persist_event(payload, schema=schema, dsn_override=dsn_override)
            with contextlib.suppress(Exception):
                ps.close()
                client.close()
        except Exception as exc:  # transient Valkey outage → reconnect
            if stopper.stopped:
                break
            _log(f"collector: reconnect in {backoff:.0f}s ({exc})")
            _sleep_interruptible(stopper.event, min(backoff, _RECONNECT_BACKOFF_MAX_S))
            backoff = min(backoff * 2.0, _RECONNECT_BACKOFF_MAX_S)
    _log("collector: stopped")


def _sleep_interruptible(event: threading.Event, seconds: float) -> None:
    """Sleep up to ``seconds``, waking early if ``event`` is set."""
    event.wait(timeout=seconds)


def main() -> int:
    """Standalone entry (``python -m lab.council.collector``).

    The ``council collector`` CLI verb calls :func:`run_collector` directly;
    this mirror keeps the module runnable on its own.
    """
    start = time.time()
    run_collector(on_status=lambda m: print(m, flush=True))
    print(f"collector ran for {time.time() - start:.0f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
