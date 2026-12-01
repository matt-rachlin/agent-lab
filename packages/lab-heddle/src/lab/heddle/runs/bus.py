"""Valkey/Redis fan-out for the live event stream (context-package §3, §6).

The bus is for *now*: it fans committed events out to subscribers over a Valkey
Stream (``heddle:events:<run_id>``) via ``XADD`` / ``XREAD BLOCK``. It is **never
authoritative** — a dropped bus message must never lose an event, so the store
publishes here only *after* the Postgres commit (:mod:`lab.heddle.runs.store`).

Mirrors the lab labjobs ``_Redis`` contract: every operation silently no-ops
when Valkey is down or misconfigured, so a bus outage degrades to
Postgres-only truth rather than crashing the runtime. The host valkey on :6379
now enforces ``requirepass``, so ``LAB_VALKEY_PASSWORD`` is spliced into any URL
that lacks its own credentials — local and remote alike.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import quote, urlsplit, urlunsplit

from lab.heddle.runs.events import Event

if TYPE_CHECKING:
    from redis import Redis

#: Approximate cap on retained stream entries — live-view only (ADR-057).
STREAM_MAXLEN = 10_000


def stream_key(run_id: str) -> str:
    """Valkey Stream key for a run's live event fan-out."""
    return f"heddle:events:{run_id}"


def command_stream_key(run_id: str) -> str:
    """Valkey Stream key for a run's inbound command channel (ADR-064).

    A single-consumer stream — the worker is the sole reader, which gives the
    total ordering the CQRS control plane requires. Any controller (the TUI, the
    CLI, a Slice-3 external client) may publish; only the worker drains.
    """
    return f"heddle:commands:{run_id}"


def valkey_password() -> str | None:
    """Password for the local/lab valkey, or ``None`` when unset.

    Sourced from ``LAB_VALKEY_PASSWORD`` (value) or ``LAB_VALKEY_PASSWORD_FILE``
    (path to a secret file). ``None`` leaves connections password-less.
    """
    pw = os.environ.get("LAB_VALKEY_PASSWORD")
    if pw:
        return pw.strip() or None
    path = os.environ.get("LAB_VALKEY_PASSWORD_FILE")
    if path:
        try:
            return Path(path).read_text().strip() or None
        except OSError:
            return None
    return None


#: Loopback hosts an attacker cannot reach over the network — a command stream
#: bound to one of these is safe even without AUTH (mirrors ``rest._LOOPBACK_HOSTS``
#: and the ADR-064 §6 F1 deployment note: loopback-only OR AUTH-protected).
_LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "::1", "localhost", ""})


def bus_is_secure(url: str) -> bool:
    """Whether a bus ``url`` satisfies the ADR-064 F1 command-channel posture.

    Secure iff the host is loopback OR the URL carries a password (AUTH). A
    non-loopback, password-less URL is the exact misconfiguration the audit
    flagged — anyone who can reach the port can ``XADD`` steering commands — and
    is refused by :func:`~lab.heddle.runs.policy.assert_secure_command_bus`.
    Unix-socket URLs (``unix://``) are treated as loopback (local-only).
    """
    parts = urlsplit(url)
    if parts.scheme in ("unix", "redis+unix"):
        return True
    host = (parts.hostname or "").lower()
    if host in _LOOPBACK_HOSTS:
        return True
    return bool(parts.password)


def redis_url() -> str:
    """Resolve the bus URL from ``HEDDLE_REDIS_URL``, splicing in any password.

    A configured ``LAB_VALKEY_PASSWORD`` is spliced into any URL that does not
    already carry credentials — the host valkey on :6379 now requires AUTH.
    """
    url = os.environ.get("HEDDLE_REDIS_URL", "redis://127.0.0.1:6379/0")
    pw = valkey_password()
    if not pw:
        return url
    parts = urlsplit(url)
    if parts.password:
        return url
    userinfo = f"{parts.username or ''}:{quote(pw, safe='')}"
    hostport = parts.hostname or ""
    if parts.port:
        hostport += f":{parts.port}"
    return urlunsplit(
        (parts.scheme, f"{userinfo}@{hostport}", parts.path, parts.query, parts.fragment)
    )


class Bus:
    """Silent-failure Valkey Stream client for the live event fan-out.

    Pass an explicit client (e.g. a ``fakeredis`` instance) for tests; otherwise
    it connects using :func:`redis_url` and disables itself on any error.
    """

    def __init__(self, client: Redis[bytes] | Redis[str] | None = None) -> None:
        self._enabled = True
        self._r: Redis[bytes] | Redis[str] | None = None
        # An injected client is in-process (tests / a fakeredis) — not reachable
        # by a network attacker, so its command channel is trusted transport.
        self._injected = client is not None
        self._url: str | None = None
        if client is not None:
            self._r = client
            return
        try:
            import redis

            self._url = redis_url()
            self._r = redis.Redis.from_url(self._url, decode_responses=True)
            self._r.ping()
        except Exception:
            self._enabled = False
            self._r = None

    def is_secure_transport(self) -> bool:
        """Whether this bus's command channel meets the ADR-064 F1 posture.

        An in-process (injected-client) bus is trusted; a network bus is secure
        only when its URL is loopback or AUTH-protected (:func:`bus_is_secure`).
        """
        if self._injected:
            return True
        return self._url is not None and bus_is_secure(self._url)

    @property
    def enabled(self) -> bool:
        return self._enabled and self._r is not None

    def publish(self, event: Event) -> str | None:
        """XADD an event to its run stream. Returns the stream id, or ``None``.

        No-ops (returns ``None``) when the bus is disabled.
        """
        if not self.enabled or self._r is None:
            return None
        try:
            return cast(
                "str",
                self._r.xadd(
                    stream_key(event.run_id),
                    {"data": event.model_dump_json()},
                    maxlen=STREAM_MAXLEN,
                    approximate=True,
                ),
            )
        except Exception:
            self._enabled = False
            return None

    def publish_raw(self, key: str, data: str) -> str | None:
        """XADD a raw JSON string to ``key``. Returns the stream id, or ``None``.

        The generic primitive the command channel rides on (:mod:`lab.heddle.runs.commands`
        serializes a :class:`~heddle.commands.Command`); mirrors :meth:`publish`'s
        silent-failure contract. No-ops (returns ``None``) when the bus is down.
        """
        if not self.enabled or self._r is None:
            return None
        try:
            return cast(
                "str",
                self._r.xadd(key, {"data": data}, maxlen=STREAM_MAXLEN, approximate=True),
            )
        except Exception:
            self._enabled = False
            return None

    def read_raw_since(
        self, key: str, *, last_id: str = "0", count: int = 1000
    ) -> list[tuple[str, str]]:
        """Non-blocking read of ``(stream_id, data)`` pairs on ``key`` after ``last_id``.

        The drain half of the command channel — the worker polls this each yield
        point. Returns ``[]`` when the bus is disabled or empty.
        """
        if not self.enabled or self._r is None:
            return []
        try:
            resp = self._r.xread({key: last_id}, count=count)
        except Exception:
            self._enabled = False
            return []
        if not resp:
            return []
        out: list[tuple[str, str]] = []
        for entry_id, fields in cast("list[Any]", resp)[0][1]:
            raw = fields.get("data")
            if raw is not None:
                out.append((entry_id, raw))
        return out

    def subscribe(
        self,
        run_id: str,
        *,
        last_id: str = "$",
        block_ms: int = 5000,
        count: int = 100,
    ) -> Iterator[tuple[str, Event]]:
        """Yield ``(stream_id, Event)`` live via ``XREAD BLOCK``.

        Starts from ``last_id`` (``"$"`` = only new events, ``"0"`` = from the
        start). Blocks up to ``block_ms`` between reads and loops forever; stops
        cleanly (returns) if the bus is disabled. Meant to be run in a thread or
        driven by the caller's own loop.
        """
        if not self.enabled or self._r is None:
            return
        key = stream_key(run_id)
        cursor = last_id
        while True:
            try:
                resp = self._r.xread({key: cursor}, count=count, block=block_ms)
            except Exception:
                self._enabled = False
                return
            if not resp:
                continue
            entries = cast("list[Any]", resp)[0][1]
            for entry_id, fields in entries:
                cursor = entry_id
                raw = fields.get("data")
                if raw is None:
                    continue
                yield entry_id, Event.model_validate_json(raw)

    def read_since(
        self, run_id: str, *, last_id: str = "0", count: int = 1000
    ) -> list[tuple[str, Event]]:
        """Non-blocking backfill: all stream entries after ``last_id``."""
        if not self.enabled or self._r is None:
            return []
        try:
            resp = self._r.xread({stream_key(run_id): last_id}, count=count)
        except Exception:
            self._enabled = False
            return []
        if not resp:
            return []
        out: list[tuple[str, Event]] = []
        for entry_id, fields in cast("list[Any]", resp)[0][1]:
            raw = fields.get("data")
            if raw is not None:
                out.append((entry_id, Event.model_validate_json(raw)))
        return out
