"""Data layer for the crew TUI: Postgres reads/writes + Valkey subscribe.

The TUI runs in its own venv (it cannot import ``lab.crew``), so it talks to the
same ``crew_*`` tables in db ``lab`` directly with short-lived ``psycopg.connect``
calls — the sibling council TUI pattern. Postgres is the source of truth; the
Valkey ``crew:events`` firehose (via :func:`subscribe`) is an optional live layer
that reconnects with backoff and degrades silently when Valkey is down.
"""

from __future__ import annotations

import contextlib
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

import psycopg

DEFAULT_DSN = "postgresql://m@/lab"
CHANNEL_EVENTS = "crew:events"
_GPU_LEASE_KEY = "lab:gpu:lease"
_RECONNECT_BACKOFF_MAX_S = 30.0
_CONNECT_TIMEOUT = 3


def dsn() -> str:
    return os.environ.get("CREW_PG_DSN") or os.environ.get("LAB_PG_DSN") or DEFAULT_DSN


def redis_url() -> str:
    """Same chain + password-splice as ``lab.crew.protocol.redis_url`` (the TUI
    venv can't import lab.crew): CREW_ → LAB_ → LABJOBS_ → default, then splice
    ``LAB_VALKEY_PASSWORD`` when the URL has no credentials — the box :6379 is
    the authed lab-valkey container."""
    from urllib.parse import quote, urlsplit, urlunsplit

    url = (
        os.environ.get("CREW_REDIS_URL")
        or os.environ.get("LAB_REDIS_URL")
        or os.environ.get("LABJOBS_REDIS_URL")
        or "redis://127.0.0.1:6379/0"
    )
    pw = os.environ.get("LAB_VALKEY_PASSWORD", "").strip()
    parts = urlsplit(url)
    if not pw or parts.password:
        return url
    userinfo = f"{parts.username or ''}:{quote(pw, safe='')}"
    hostport = parts.hostname or ""
    if parts.port:
        hostport += f":{parts.port}"
    return urlunsplit(
        (parts.scheme, f"{userinfo}@{hostport}", parts.path, parts.query, parts.fragment)
    )


@dataclass
class SessionRow:
    session_id: str
    name: str
    role: str | None
    status: str
    branch: str | None
    worktree: str | None
    cwd: str | None
    gpu_holder: bool
    activity: str | None
    last_seen: datetime


@dataclass
class ClaimRow:
    id: int
    resource: str
    owner: str
    mode: str
    kind: str
    created_at: datetime
    session_id: str


@dataclass
class MsgRow:
    from_name: str | None
    to_name: str | None
    to_role: str | None
    broadcast: bool
    body: str
    created_at: datetime
    read_at: datetime | None


class Ledger:
    """Short-lived-connection reads/writes against the crew schema.

    Every query is wrapped so a down/absent Postgres yields empty results (or a
    False ``available``) instead of crashing the TUI.
    """

    def _connect(self) -> psycopg.Connection:
        return psycopg.connect(dsn(), connect_timeout=_CONNECT_TIMEOUT)

    def available(self) -> bool:
        try:
            with self._connect() as conn:
                conn.execute("SELECT 1")
            return True
        except Exception:
            return False

    def sessions(self, include_gone: bool = False) -> list[SessionRow]:
        where = "" if include_gone else "WHERE status <> 'gone'"
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    f"SELECT session_id, name, role, status, branch, worktree, cwd, "
                    f"gpu_holder, activity, last_seen FROM crew_session {where} "
                    "ORDER BY last_seen DESC"
                ).fetchall()
        except Exception:
            return []
        return [
            SessionRow(
                session_id=r[0],
                name=r[1],
                role=r[2],
                status=r[3],
                branch=r[4],
                worktree=r[5],
                cwd=r[6],
                gpu_holder=r[7],
                activity=r[8],
                last_seen=r[9],
            )
            for r in rows
        ]

    def claims(self) -> list[ClaimRow]:
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT c.id, c.resource, COALESCE(s.name, c.session_id), c.mode, c.kind, "
                    "c.created_at, c.session_id FROM crew_claim c "
                    "LEFT JOIN crew_session s ON s.session_id = c.session_id "
                    "WHERE c.active ORDER BY c.created_at"
                ).fetchall()
        except Exception:
            return []
        return [
            ClaimRow(
                id=r[0],
                resource=r[1],
                owner=r[2],
                mode=r[3],
                kind=r[4],
                created_at=r[5],
                session_id=r[6],
            )
            for r in rows
        ]

    def messages(self, limit: int = 40) -> list[MsgRow]:
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT from_name, to_name, to_role, broadcast, body, created_at, read_at "
                    "FROM crew_message ORDER BY created_at DESC LIMIT %s",
                    (limit,),
                ).fetchall()
        except Exception:
            return []
        return [
            MsgRow(
                from_name=r[0],
                to_name=r[1],
                to_role=r[2],
                broadcast=r[3],
                body=r[4],
                created_at=r[5],
                read_at=r[6],
            )
            for r in rows
        ]

    def collision_resources(self) -> set[str]:
        """Resources with >1 active write-claim (exact-match collisions, for the
        TUI highlight; the CLI does full glob/prefix overlap)."""
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT resource FROM crew_claim WHERE active AND mode='write' "
                    "GROUP BY resource HAVING count(DISTINCT session_id) > 1"
                ).fetchall()
        except Exception:
            return set()
        return {r[0] for r in rows}

    # -- management writes --------------------------------------------------
    def evict(self, session_id: str) -> None:
        with contextlib.suppress(Exception), self._connect() as conn:
            conn.execute(
                "UPDATE crew_session SET status='gone', last_seen=now() WHERE session_id=%s",
                (session_id,),
            )
            conn.execute(
                "UPDATE crew_claim SET active=false, released_at=now() "
                "WHERE session_id=%s AND active",
                (session_id,),
            )
            conn.commit()

    def release_claim(self, claim_id: int) -> None:
        with contextlib.suppress(Exception), self._connect() as conn:
            conn.execute(
                "UPDATE crew_claim SET active=false, released_at=now() WHERE id=%s", (claim_id,)
            )
            conn.commit()

    def send_broadcast(self, body: str) -> None:
        with contextlib.suppress(Exception), self._connect() as conn:
            conn.execute(
                "INSERT INTO crew_message (from_name, broadcast, body) VALUES ('crew-tui', true, %s)",
                (body,),
            )
            conn.commit()


# -- Valkey status probes -----------------------------------------------------
def valkey_up() -> bool:
    try:
        import redis

        redis.Redis.from_url(redis_url(), decode_responses=True, socket_timeout=1).ping()
        return True
    except Exception:
        return False


def gpu_lease_holder() -> str | None:
    try:
        import redis

        client = redis.Redis.from_url(redis_url(), decode_responses=True, socket_timeout=1)
        return client.get(_GPU_LEASE_KEY)
    except Exception:
        return None


def fmt_age(ts: datetime) -> str:
    from datetime import UTC
    from datetime import datetime as _dt

    secs = (_dt.now(UTC) - ts).total_seconds()
    if secs < 60:
        return f"{int(secs)}s"
    if secs < 3600:
        return f"{int(secs // 60)}m"
    if secs < 86400:
        return f"{int(secs // 3600)}h"
    return f"{int(secs // 86400)}d"


def subscribe(
    on_event: Callable[[dict], None],
    stop: threading.Event,
    on_status: Callable[[str], None] | None = None,
) -> None:
    """Blocking subscribe loop to ``crew:events`` (run in a thread).

    Reconnects with capped backoff; exits when ``stop`` is set. Each decoded
    event dict is handed to ``on_event`` (the app marshals onto the UI thread).
    """
    import json

    import redis

    def _log(msg: str) -> None:
        if on_status is not None:
            on_status(msg)

    backoff = 1.0
    while not stop.is_set():
        try:
            client = redis.Redis.from_url(redis_url(), decode_responses=True)
            ps = client.pubsub(ignore_subscribe_messages=True)
            ps.subscribe(CHANNEL_EVENTS)
            backoff = 1.0
            _log("live")
            while not stop.is_set():
                msg = ps.get_message(timeout=1.0)
                if msg is None or msg.get("type") != "message":
                    continue
                raw = msg.get("data", "")
                if isinstance(raw, bytes):
                    raw = raw.decode("utf-8", "replace")
                with contextlib.suppress(Exception):
                    on_event(json.loads(raw))
        except Exception:
            _log("reconnecting")
            time.sleep(backoff)
            backoff = min(backoff * 2, _RECONNECT_BACKOFF_MAX_S)
