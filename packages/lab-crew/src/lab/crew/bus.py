"""crew real-time layer — best-effort Valkey pub/sub + heartbeat.

Postgres is the durable source of truth (``lab.crew.store``); this bus is a
live-view accelerator only. It replicates labjobs'/council's ``_Redis``
silent-no-op discipline: it pings Valkey once, then either publishes best-effort
or degrades to a cheap no-op for its whole lifetime. **It never raises to the
caller** — a down Valkey must never break registration, a claim, or a message,
all of which land in Postgres regardless.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from lab.crew import protocol as P


def _safe[T](fn: Callable[..., T]) -> Callable[..., T | None]:
    """Disable the wrapper on first failure; every later call no-ops.

    Replicated from ``lab.platform.labjobs._client._safe`` (design mandates the
    same pattern rather than a shared import so crew owns its ``crew:*``
    namespace independently).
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
    """Thin redis wrapper with silent-failure semantics."""

    def __init__(self) -> None:
        self._enabled = True
        self._r: Any | None = None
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

    @_safe
    def publish(self, channel: str, payload: str) -> None:
        assert self._r is not None
        self._r.publish(channel, payload)

    @_safe
    def setex(self, key: str, ttl: int, value: str) -> None:
        assert self._r is not None
        self._r.setex(key, ttl, value)

    @_safe
    def exists(self, key: str) -> bool:
        assert self._r is not None
        return bool(self._r.exists(key))

    @_safe
    def delete(self, key: str) -> None:
        assert self._r is not None
        self._r.delete(key)

    @_safe
    def replace_set(self, key: str, members: list[str], ttl: int) -> None:
        assert self._r is not None
        pipe = self._r.pipeline()
        pipe.delete(key)
        if members:
            pipe.sadd(key, *members)
            pipe.expire(key, ttl)
        pipe.execute()

    @_safe
    def smembers(self, key: str) -> set[str]:
        assert self._r is not None
        return set(self._r.smembers(key))

    @_safe
    def sadd_with_ttl(self, key: str, member: str, ttl: int) -> None:
        assert self._r is not None
        pipe = self._r.pipeline()
        pipe.sadd(key, member)
        pipe.expire(key, ttl)
        pipe.execute()


class Bus:
    """crew event emitter — silent-no-op when Valkey is unavailable.

    Cheap to construct; pings Valkey once and then publishes best-effort or
    degrades to a no-op for its lifetime. Never raises (ADR-069 §4).
    """

    def __init__(self) -> None:
        self._r = _Redis()

    @property
    def enabled(self) -> bool:
        return self._r.enabled

    def emit(self, kind: str, *, session_id: str | None = None, **payload: Any) -> None:
        """Publish one event onto the ``crew:events`` firehose (best-effort)."""
        event = {"kind": kind, "session_id": session_id, "payload": payload}
        self._r.publish(P.CHANNEL_EVENTS, json.dumps(event, default=str))

    def heartbeat(self, session_id: str, ttl: int = P.HEARTBEAT_TTL_SECONDS) -> None:
        """Refresh the liveness key ``crew:hb:<id>`` (best-effort)."""
        self._r.setex(P.KEY_HEARTBEAT.format(session_id=session_id), ttl, "1")

    def is_alive(self, session_id: str) -> bool:
        """True if the session's heartbeat key is still present in Valkey.

        Returns ``False`` when Valkey is down — callers must treat that as
        "unknown, fall back to the transcript-mtime liveness proxy", never as a
        definitive death signal.
        """
        return bool(self._r.exists(P.KEY_HEARTBEAT.format(session_id=session_id)))

    # ── mid-session delivery (ADR-069 amendment) ────────────────────────────
    def flag_unread(self, session_id: str) -> None:
        """Tell a live session it has mail (best-effort).

        Set by the *sender*, consumed by the recipient's UserPromptSubmit hook.
        This is what turns the inbox from pull to push: without it the recipient
        would have to speculatively query Postgres every turn, which the hot
        path cannot afford.
        """
        self._r.setex(P.KEY_UNREAD.format(session_id=session_id), P.UNREAD_TTL_SECONDS, "1")

    def clear_unread(self, session_id: str) -> None:
        self._r.delete(P.KEY_UNREAD.format(session_id=session_id))

    def has_unread(self, session_id: str) -> bool:
        """Best-effort "is there mail?". False when Valkey is down (degraded)."""
        return bool(self._r.exists(P.KEY_UNREAD.format(session_id=session_id)))

    # ── claim fast-filter index ─────────────────────────────────────────────
    def set_claim_index(self, resources: list[str]) -> None:
        """Republish the active-claim resource SET (best-effort)."""
        self._r.replace_set(
            P.KEY_CLAIM_INDEX, [P.CLAIM_INDEX_SENTINEL, *resources], P.CLAIM_INDEX_TTL_SECONDS
        )

    def remember_my_claim(self, session_id: str, resource: str) -> None:
        """Note that this session already auto-claimed ``resource`` (dedup cache).

        The TTL is deliberately shorter than the claim's own expiry so sustained
        editing re-claims and pushes the expiry out; see
        ``protocol.MY_CLAIMS_TTL_SECONDS``.
        """
        self._r.sadd_with_ttl(
            P.KEY_MY_CLAIMS.format(session_id=session_id), resource, P.MY_CLAIMS_TTL_SECONDS
        )

    def claim_index(self) -> set[str] | None:
        """Active claimed resources, or ``None`` when Valkey can't answer.

        ``None`` means *unknown* — the caller must fall back to Postgres. An
        empty set means "there are genuinely no claims", which is the common
        case and the whole point of the index: the gate allows the write with no
        Postgres round trip at all.

        Redis has no empty set — a set with no members *is* a missing key — so
        "board is empty" and "index was never built" would be the same answer
        and a cold Valkey would wave every write through. The sentinel member
        makes the distinction explicit: no sentinel ⇒ no index ⇒ unknown.
        """
        if not self.enabled:
            return None
        members = self._r.smembers(P.KEY_CLAIM_INDEX)
        if not members or P.CLAIM_INDEX_SENTINEL not in members:
            return None
        return members - {P.CLAIM_INDEX_SENTINEL}
