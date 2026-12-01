"""council event bus (R20-R23).

Publishes :class:`~lab.council.schema.Event` onto Valkey/Redis ``council:*``
channels with the exact silent-no-op discipline as labjobs: if Valkey is
down or the first publish fails, the emitter disables itself and every
subsequent call is a cheap no-op. Postgres is the durable store; the bus
is live-view only (design §1 data-flow invariant, R20/R26).

This module deliberately *replicates* labjobs' ``_Redis`` wrapper pattern
(the ``_safe`` decorator + disabled-on-first-failure semantics from
``lab.platform.labjobs._client``) rather than importing it — labjobs'
channels/schema are job/bar/box-centric and council owns a dedicated
``council:*`` namespace (design §12, OPEN-7 ADR).
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from lab.council.schema import Event, EventType

if TYPE_CHECKING:
    import redis as _redis_mod  # noqa: F401  (kept for type-checking contexts)

# --- channel / key namespace (design §4) ---
CHANNEL_EVENTS = "council:events"
CHANNEL_CONSULT = "council:consult:{consult_id}"
KEY_CONSULT_HASH = "council:consult:{consult_id}"
KEY_SESSION_SET = "council:session:{session_id}"

CONSULT_HASH_TTL_SECONDS = 60
SESSION_SET_TTL_SECONDS = 300


def redis_url() -> str:
    """Resolve the Valkey/Redis URL.

    Mirrors labjobs' ``_protocol.redis_url()`` resolution — council honors
    its own ``COUNCIL_REDIS_URL`` first, then falls back to the shared
    ``LABJOBS_REDIS_URL``, then the box default.
    """
    return (
        os.environ.get("COUNCIL_REDIS_URL")
        or os.environ.get("LABJOBS_REDIS_URL")
        or "redis://127.0.0.1:6379/0"
    )


def _safe[T](fn: Callable[..., T]) -> Callable[..., T | None]:
    """Disable the wrapper on first failure; every later call no-ops.

    Replicated from ``lab.platform.labjobs._client._safe``.
    """

    def wrapper(self: _Redis, *a: Any, **kw: Any) -> T | None:
        if not self._enabled:
            return None
        try:
            return fn(self, *a, **kw)
        except Exception:
            self._enabled = False
            return None

    return wrapper


class _Redis:
    """Thin wrapper around redis.Redis with silent-failure semantics.

    Replicated from ``lab.platform.labjobs._client._Redis`` (design §4
    mandates the same pattern, not a shared import).
    """

    def __init__(self) -> None:
        self._enabled = True
        # Annotated loosely: redis-py's own py.typed hints (standalone venv)
        # take no type args, while types-redis stubs (root venv) are generic.
        self._r: Any | None = None
        try:
            import redis

            self._r = redis.Redis.from_url(redis_url(), decode_responses=True)
            self._r.ping()
        except Exception:
            self._enabled = False
            self._r = None

    @property
    def enabled(self) -> bool:
        return self._enabled and self._r is not None

    @_safe
    def publish(self, channel: str, payload: str) -> None:
        assert self._r is not None
        self._r.publish(channel, payload)

    @_safe
    def hset(self, key: str, mapping: dict[str, Any], ttl: int | None = None) -> None:
        assert self._r is not None
        clean: dict[str | bytes, str] = {
            k: ("" if v is None else str(v)) for k, v in mapping.items()
        }
        self._r.hset(key, mapping=clean)
        if ttl is not None:
            self._r.expire(key, ttl)

    @_safe
    def sadd(self, key: str, member: str, ttl: int | None = None) -> None:
        assert self._r is not None
        self._r.sadd(key, member)
        if ttl is not None:
            self._r.expire(key, ttl)


class Bus:
    """council event emitter — silent-no-op when Valkey is unavailable.

    A single :class:`Bus` is cheap to construct; it pings Valkey once and
    then either publishes best-effort or degrades to a no-op for its whole
    lifetime. Never raises to the caller (R20).
    """

    def __init__(self) -> None:
        self._r = _Redis()

    @property
    def enabled(self) -> bool:
        return self._r.enabled

    def emit(self, event: Event) -> None:
        """Publish ``event`` to the firehose (and per-consult channel when
        the payload carries a ``consultation_id``). Best-effort (R20)."""
        raw = event.to_json()
        self._r.publish(CHANNEL_EVENTS, raw)
        consult_id = event.payload.get("consultation_id")
        if consult_id:
            self._r.publish(CHANNEL_CONSULT.format(consult_id=consult_id), raw)
        if event.session_id:
            self._r.sadd(
                KEY_SESSION_SET.format(session_id=event.session_id),
                event.event_id,
                ttl=SESSION_SET_TTL_SECONDS,
            )

    def set_consult_state(self, consult_id: str, state: dict[str, Any]) -> None:
        """Write the live per-consult hash (TTL 60s, live-view only)."""
        self._r.hset(
            KEY_CONSULT_HASH.format(consult_id=consult_id),
            state,
            ttl=CONSULT_HASH_TTL_SECONDS,
        )


def emit_event(
    type_: EventType,
    *,
    session_id: str | None = None,
    parent_id: str | None = None,
    payload: dict[str, Any] | None = None,
    bus: Bus | None = None,
) -> Event:
    """Construct and best-effort emit an :class:`Event`. Returns the event
    (so callers can persist it durably regardless of bus availability)."""
    event = Event(
        type=type_,
        session_id=session_id,
        parent_id=parent_id,
        payload=payload or {},
    )
    (bus or Bus()).emit(event)
    return event


def _reserialize(raw: str) -> str:
    """Round-trip check helper used by tests: parse then re-dump."""
    return json.dumps(json.loads(raw), sort_keys=True)
