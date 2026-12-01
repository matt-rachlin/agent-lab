"""labjobs v2 live layer — best-effort Valkey pub/sub + hot-path writes.

Postgres is the durable source of truth (``_store``); this layer is a live-view
accelerator only: high-frequency bar/box writes, heartbeats, the ``labjobs:*``
hashes Heddle's ``LabjobsAdapter`` reads, and the ``labjobs:events`` firehose.
It replicates crew's ``_Redis`` silent-no-op discipline — pings Valkey once, then
either publishes best-effort or degrades to a cheap no-op for its whole lifetime.
**It never raises to the caller**: a down Valkey degrades to PG-poll-only,
visibly (``labjobs doctor``), never fatally.

The wire keys, channel, and event types are byte-compatible with labjobs v1 so
Heddle keeps working through the migration; v2 additions (``job.update``,
``pause``/``resume`` control) are additive.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Concatenate, Protocol

from lab.platform.labjobs import _protocol as P

if TYPE_CHECKING:
    from redis import Redis
    from redis.client import PubSub


class _CanBeDisabled(Protocol):
    _enabled: bool


def _safe[SelfT: _CanBeDisabled, **ParamsT, RetT](
    fn: Callable[Concatenate[SelfT, ParamsT], RetT],
    /,
) -> Callable[Concatenate[SelfT, ParamsT], RetT | None]:
    """Disable the wrapper on first failure; every later call no-ops (returns None)."""

    def wrapper(self: SelfT, /, *a: ParamsT.args, **kw: ParamsT.kwargs) -> RetT | None:
        if not self._enabled:
            return None
        try:
            return fn(self, *a, **kw)
        except Exception:
            self._enabled = False
            return None

    return wrapper


class Live:
    """Fail-soft Valkey client for the labjobs hot path.

    Cheap to construct; pings Valkey once and then writes best-effort or degrades
    to a no-op for its lifetime. Never raises.
    """

    def __init__(self) -> None:
        self._enabled = True
        self._r: Redis[str] | None = None
        try:
            import redis

            self._r = redis.Redis.from_url(P.redis_url(), decode_responses=True)
            self._r.ping()
        except Exception:
            self._enabled = False
            self._r = None

    @property
    def enabled(self) -> bool:
        return self._enabled and self._r is not None

    # ── writes ────────────────────────────────────────────────────────────────
    @_safe
    def publish(self, channel: str, payload: dict[str, Any]) -> None:
        assert self._r is not None
        self._r.publish(channel, json.dumps(payload, default=str))

    @_safe
    def hset(self, key: str, mapping: dict[str, Any], ttl: int | None = None) -> None:
        assert self._r is not None
        clean: dict[str | bytes, bytes | float | int | str] = {
            k: ("" if v is None else str(v)) for k, v in mapping.items()
        }
        self._r.hset(key, mapping=clean)
        if ttl is not None:
            self._r.expire(key, ttl)

    @_safe
    def sadd(self, key: str, member: str) -> None:
        assert self._r is not None
        self._r.sadd(key, member)

    @_safe
    def srem(self, key: str, member: str) -> None:
        assert self._r is not None
        self._r.srem(key, member)

    @_safe
    def rpush_capped(self, key: str, value: str, cap: int, ttl: int | None = None) -> None:
        assert self._r is not None
        pipe = self._r.pipeline()
        pipe.rpush(key, value)
        pipe.ltrim(key, -cap, -1)
        if ttl is not None:
            pipe.expire(key, ttl)
        pipe.execute()

    @_safe
    def expire(self, key: str, ttl: int) -> None:
        assert self._r is not None
        self._r.expire(key, ttl)

    @_safe
    def setex(self, key: str, ttl: int, value: str) -> None:
        assert self._r is not None
        self._r.setex(key, ttl, value)

    @_safe
    def delete(self, key: str) -> None:
        assert self._r is not None
        self._r.delete(key)

    # ── reads (return a default on failure/degrade, never raise) ──────────────
    def exists(self, key: str) -> bool:
        if not self.enabled or self._r is None:
            return False
        try:
            return bool(self._r.exists(key))
        except Exception:
            self._enabled = False
            return False

    def tui_alive(self) -> bool:
        return self.exists(P.KEY_TUI_ALIVE)

    def hgetall(self, key: str) -> dict[str, str]:
        if not self.enabled or self._r is None:
            return {}
        try:
            return dict(self._r.hgetall(key))
        except Exception:
            self._enabled = False
            return {}

    def smembers(self, key: str) -> set[str]:
        if not self.enabled or self._r is None:
            return set()
        try:
            return set(self._r.smembers(key))
        except Exception:
            self._enabled = False
            return set()

    def lrange(self, key: str, start: int, end: int) -> list[str]:
        if not self.enabled or self._r is None:
            return []
        try:
            return list(self._r.lrange(key, start, end))
        except Exception:
            self._enabled = False
            return []

    def pubsub(self) -> PubSub | None:
        if not self.enabled or self._r is None:
            return None
        try:
            return self._r.pubsub()
        except Exception:
            self._enabled = False
            return None
