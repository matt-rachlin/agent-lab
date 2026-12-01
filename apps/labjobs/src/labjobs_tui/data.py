"""Data layer for the labjobs v2 TUI: Postgres reads/writes + Valkey live layer.

The TUI runs in its own venv (it cannot import ``lab.platform.labjobs``), so it
talks to the ``labjob`` / ``labjob_event`` tables in db ``lab`` directly with
short-lived ``psycopg.connect(dsn(), connect_timeout=3)`` calls — the sibling
crew/council TUI pattern. Postgres is the source of truth for job identity and
lifecycle; Valkey holds the hot live layer (bar counters, box logs, the
``labjobs:events`` firehose). Every call is fail-soft: a down/absent Postgres
yields empty results, and a down Valkey degrades bars/logs to the PG
``progress`` snapshot silently.

The Valkey key/channel names duplicated here are the ONE sanctioned copy of the
v1 wire protocol (ADR-077 §Wire protocol): they are frozen and Heddle-compatible.
"""

from __future__ import annotations

import contextlib
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

import psycopg

DEFAULT_DSN = "postgresql://m@/lab"

# --- Valkey wire protocol (frozen; mirrors lab.platform.labjobs._protocol) ---
CHANNEL_EVENTS = "labjobs:events"
KEY_JOB_HASH = "labjobs:job:{job_id}"
KEY_BARS_SET = "labjobs:job:{job_id}:bars"
KEY_BAR_HASH = "labjobs:bar:{job_id}:{bar_id}"
KEY_BOXES_SET = "labjobs:job:{job_id}:boxes"
KEY_BOX_LOG = "labjobs:box:{job_id}:{box_id}:log"
CHANNEL_CONTROL = "labjobs:control:{job_id}"

_GPU_LEASE_KEY = "lab:gpu:lease"
_RECONNECT_BACKOFF_MAX_S = 30.0
_CONNECT_TIMEOUT = 3
_LOG_TAIL = 60

# Terminal statuses (derived-stale is a badge, never stored).
TERMINAL = ("done", "failed", "terminated")

#: Mirrors ``lab.platform.labjobs._protocol.KIND_SERVICE`` (this venv cannot
#: import lab.platform). A long-lived process, not a unit of work — kept off the
#: board because it never finishes and so could never clear itself off.
KIND_SERVICE = "service"


def dsn() -> str:
    return os.environ.get("LABJOBS_PG_DSN") or os.environ.get("LAB_PG_DSN") or DEFAULT_DSN


def redis_url() -> str:
    """Same chain + password-splice as ``lab.platform.labjobs._protocol.redis_url``
    (the TUI venv can't import lab.platform): LABJOBS_ → LAB_ → default, then
    splice ``LAB_VALKEY_PASSWORD`` when the URL carries no credentials — the box
    :6379 is the authed lab-valkey container."""
    from urllib.parse import quote, urlsplit, urlunsplit

    url = (
        os.environ.get("LABJOBS_REDIS_URL")
        or os.environ.get("LAB_REDIS_URL")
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
class JobRow:
    job_id: str
    kind: str
    title: str
    description: str | None
    issuer: str | None
    status: str
    links: dict
    resources: dict
    progress: dict
    est_seconds: int | None
    error: str | None
    host: str
    pid: int | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    last_hb: datetime | None
    cleared_at: datetime | None
    meta: dict

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL

    @property
    def is_unregistered(self) -> bool:
        return self.kind == "unregistered"


@dataclass
class BarState:
    bar_id: str
    label: str
    current: int
    total: int
    failed: int = 0
    message: str = ""
    status: str = "running"

    @property
    def pct(self) -> float:
        return min(1.0, self.current / max(1, self.total))


@dataclass
class EventRow:
    ts: datetime
    job_id: str
    type: str
    payload: dict = field(default_factory=dict)


_SELECT_COLS = (
    "job_id, kind, title, description, issuer, status, links, resources, "
    "progress, est_seconds, error, host, pid, created_at, started_at, "
    "finished_at, last_hb, cleared_at, meta"
)


def _row_to_job(r: tuple) -> JobRow:
    return JobRow(
        job_id=r[0],
        kind=r[1],
        title=r[2],
        description=r[3],
        issuer=r[4],
        status=r[5],
        links=r[6] or {},
        resources=r[7] or {},
        progress=r[8] or {},
        est_seconds=r[9],
        error=r[10],
        host=r[11] or "",
        pid=r[12],
        created_at=r[13],
        started_at=r[14],
        finished_at=r[15],
        last_hb=r[16],
        cleared_at=r[17],
        meta=r[18] or {},
    )


class Ledger:
    """Short-lived-connection reads/writes against the labjobs v2 schema.

    Every query is wrapped so a down/absent Postgres (or a not-yet-migrated DB
    missing the ``labjob`` table) yields empty results / a False ``available``
    instead of crashing the TUI.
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

    def table_present(self) -> bool:
        try:
            with self._connect() as conn:
                got = conn.execute("SELECT to_regclass('public.labjob')").fetchone()
            return bool(got and got[0])
        except Exception:
            return False

    def jobs(self, include_cleared: bool = False) -> list[JobRow]:
        """The board: queued + running work, plus failures awaiting reconciliation.

        Ordered by queue position — oldest first — so the list reads in the order
        the work will actually run, rather than newest-first like a log. The board
        is a work surface, not history: succeeded jobs clear themselves and drop
        off (ADR-077 amendment), which is why no status filter is needed here —
        ``cleared_at IS NULL`` already means "still wants something from someone".
        """
        where = "" if include_cleared else "WHERE cleared_at IS NULL"
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    f"SELECT {_SELECT_COLS} FROM labjob {where} ORDER BY created_at ASC"
                ).fetchall()
        except Exception:
            return []
        return [_row_to_job(r) for r in rows]

    def history(self, limit: int = 200) -> list[JobRow]:
        """Jobs that have finished, newest first — the job-log feed.

        Reads by ``finished_at``, independent of ``cleared_at``: a finished job
        clears itself off the board within a tick or two, and this is where it
        goes. Clearing was never deleting, so the row is still right here — that
        distinction is the whole reason the board can be ruthless about staying
        live work only.
        """
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    f"SELECT {_SELECT_COLS} FROM labjob WHERE finished_at IS NOT NULL "
                    "ORDER BY finished_at DESC LIMIT %s",
                    (limit,),
                ).fetchall()
        except Exception:
            return []
        return [_row_to_job(r) for r in rows]

    def recent_events(self, limit: int = 200) -> list[EventRow]:
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT ts, job_id, type, payload FROM labjob_event ORDER BY ts DESC LIMIT %s",
                    (limit,),
                ).fetchall()
        except Exception:
            return []
        # Return chronological (oldest first) for stream replay.
        return [
            EventRow(ts=r[0], job_id=r[1], type=r[2], payload=r[3] or {}) for r in reversed(rows)
        ]

    # -- management writes --------------------------------------------------
    def clear_job(self, job_id: str) -> None:
        with contextlib.suppress(Exception), self._connect() as conn:
            conn.execute(
                "UPDATE labjob SET cleared_at=now(), cleared_by='user:tui' "
                "WHERE job_id=%s AND cleared_at IS NULL",
                (job_id,),
            )
            conn.commit()

    def clear_all_done(self) -> int:
        """Clear every uncleared terminal job (done/failed/terminated).

        The keybinding is labelled "clear all done"; clearing the whole terminal
        set is the board-hygiene action a user wants there (failed jobs already
        carry their error tail in the detail card). Returns rows affected.
        """
        try:
            with self._connect() as conn:
                cur = conn.execute(
                    "UPDATE labjob SET cleared_at=now(), cleared_by='user:tui' "
                    "WHERE status = ANY(%s) AND cleared_at IS NULL",
                    (list(TERMINAL),),
                )
                conn.commit()
                return cur.rowcount
        except Exception:
            return 0

    # -- Valkey live layer --------------------------------------------------
    def _redis(self):  # type: ignore[no-untyped-def]
        import redis

        return redis.Redis.from_url(redis_url(), decode_responses=True, socket_timeout=1)

    def live_bars(self, job_id: str) -> list[BarState] | None:
        """Bars from the Valkey hot layer, or ``None`` when Valkey is
        unreachable (caller falls back to the PG ``progress`` snapshot)."""
        try:
            client = self._redis()
            bar_ids = client.smembers(KEY_BARS_SET.format(job_id=job_id))
            out: list[BarState] = []
            for bid in sorted(bar_ids):
                h = client.hgetall(KEY_BAR_HASH.format(job_id=job_id, bar_id=bid))
                if not h:
                    continue
                out.append(
                    BarState(
                        bar_id=bid,
                        label=h.get("label", bid),
                        current=int(h.get("current", 0) or 0),
                        total=int(h.get("total", 1) or 1),
                        failed=int(h.get("failed", 0) or 0),
                        message=h.get("message", ""),
                        status=h.get("status", "running"),
                    )
                )
            return out
        except Exception:
            return None

    def live_box_lines(self, job_id: str) -> list[str] | None:
        try:
            client = self._redis()
            box_ids = client.smembers(KEY_BOXES_SET.format(job_id=job_id))
            lines: list[str] = []
            for bx in sorted(box_ids):
                got = client.lrange(KEY_BOX_LOG.format(job_id=job_id, box_id=bx), -_LOG_TAIL, -1)
                lines.extend(got)
            return lines
        except Exception:
            return None

    def send_control(self, job_id: str, action: str) -> bool:
        """Publish a control action (terminate/pause/resume) on the job's
        control channel. Returns True on a successful publish."""
        import json

        try:
            client = self._redis()
            client.publish(CHANNEL_CONTROL.format(job_id=job_id), json.dumps({"action": action}))
            return True
        except Exception:
            return False


def bars_from_progress(progress: dict) -> list[BarState]:
    """Reconstruct bars from the daemon-written PG ``progress`` snapshot
    (``{"bars": {name: {current,total,failed,message,status}}}``)."""
    out: list[BarState] = []
    bars = progress.get("bars") or {}
    if isinstance(bars, dict):
        for name, b in bars.items():
            if not isinstance(b, dict):
                continue
            out.append(
                BarState(
                    bar_id=str(name),
                    label=str(b.get("label", name)),
                    current=int(b.get("current", 0) or 0),
                    total=int(b.get("total", 1) or 1),
                    failed=int(b.get("failed", 0) or 0),
                    message=str(b.get("message", "")),
                    status=str(b.get("status", "running")),
                )
            )
    return out


def log_tail_from_progress(progress: dict) -> list[str]:
    tail = progress.get("log_tail") or []
    if isinstance(tail, list):
        return [str(x) for x in tail]
    return []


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


def fmt_age(ts: datetime | None) -> str:
    if ts is None:
        return "-"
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


def fmt_dur(secs: float) -> str:
    secs = max(0, int(secs))
    if secs < 60:
        return f"{secs}s"
    if secs < 3600:
        return f"{secs // 60}m{secs % 60:02d}s"
    if secs < 86400:
        return f"{secs // 3600}h{(secs % 3600) // 60:02d}m"
    return f"{secs // 86400}d{(secs % 86400) // 3600:02d}h"


def subscribe(
    on_event: Callable[[dict], None],
    stop: threading.Event,
    on_status: Callable[[str], None] | None = None,
) -> None:
    """Blocking subscribe loop to ``labjobs:events`` (run in a thread).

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
