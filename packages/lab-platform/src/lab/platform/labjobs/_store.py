"""Postgres source-of-truth for labjobs v2 (db ``lab``).

All job *identity and lifecycle state* lives here so a job survives a Valkey
outage, a client crash, and a box reboot — the SPOF that made labjobs v1 a
display rather than a registry. Every lifecycle write also best-effort mirrors a
live event onto ``labjobs:events`` via ``_live``, but the Postgres write is what
makes it durable; the bus is optional. Raw psycopg3 via the shared
``lab.core.pg_pool`` (no ORM), literal SQL, dataclass rows — the crew ``_store``
pattern.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Json

from lab.core.pg_pool import pg_connection
from lab.platform.labjobs import _protocol as P


# ── row types ────────────────────────────────────────────────────────────────
@dataclass(slots=True)
class LabJob:
    job_id: str
    kind: str
    title: str
    description: str | None
    issuer: str | None
    issuer_session: str | None
    host: str
    pid: int | None
    status: str
    links: dict[str, Any]
    resources: dict[str, Any]
    progress: dict[str, Any]
    est_seconds: int | None
    callback: Any | None
    callback_delivered_at: datetime | None
    error: str | None
    degraded: bool
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    last_hb: datetime | None
    cleared_at: datetime | None
    cleared_by: str | None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class LabJobEvent:
    id: int
    ts: datetime
    job_id: str
    type: str
    payload: dict[str, Any]


_JOB_COLS = (
    "job_id, kind, title, description, issuer, issuer_session, host, pid, status, "
    "links, resources, progress, est_seconds, callback, callback_delivered_at, error, "
    "degraded, created_at, started_at, finished_at, last_hb, cleared_at, cleared_by, meta"
)


def _dsn() -> str:
    try:
        from lab.core.settings import get_settings

        return get_settings().pg_dsn
    except Exception:
        return P.pg_dsn()


# ── schema provisioning ──────────────────────────────────────────────────────
def ensure_schema() -> None:
    """Apply the labjobs DDL idempotently (self-provision without ``just db-migrate``).

    Execs ``024_labjobs_durable.sql`` in autocommit so its embedded ``BEGIN/COMMIT``
    behaves as under psql. Every statement is ``IF NOT EXISTS`` so this is safe to
    call repeatedly and concurrently.
    """
    import lab.core

    migration = (
        Path(lab.core.__file__).resolve().parent.parent / "migrations" / P.MIGRATION_FILENAME
    )
    sql_text = migration.read_text()
    with psycopg.connect(_dsn(), autocommit=True) as conn:
        conn.execute(sql_text)  # pyright: ignore[reportArgumentType, reportCallIssue]


# ── registration ─────────────────────────────────────────────────────────────
def submit_job(
    *,
    job_id: str,
    title: str,
    kind: str = "adhoc",
    description: str | None = None,
    issuer: str | None = None,
    issuer_session: str | None = None,
    host: str = "",
    pid: int | None = None,
    status: str = P.STATUS_QUEUED,
    links: dict[str, Any] | None = None,
    resources: dict[str, Any] | None = None,
    est_seconds: int | None = None,
    callback: Any | None = None,
    degraded: bool = False,
    meta: dict[str, Any] | None = None,
) -> None:
    """Insert (or no-op if the id already exists) a job row.

    ``ON CONFLICT DO NOTHING`` makes re-registration and adopt-then-submit races
    idempotent. Timestamps ``started_at`` are set here only for statuses that are
    already executing (``running``/``starting``); ``queued`` jobs get it on their
    first transition.
    """
    started = status in (P.STATUS_RUNNING, P.STATUS_STARTING, P.STATUS_PAUSED)
    with pg_connection() as conn:
        conn.execute(
            """
            INSERT INTO labjob (
                job_id, kind, title, description, issuer, issuer_session, host, pid,
                status, links, resources, est_seconds, callback, degraded, meta, started_at
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                      CASE WHEN %s THEN now() ELSE NULL END)
            ON CONFLICT (job_id) DO NOTHING
            """,
            (
                job_id,
                kind,
                title[:80],
                description,
                issuer,
                issuer_session,
                host,
                pid,
                status,
                Json(links or {}),
                Json(resources or {}),
                est_seconds,
                Json(callback) if callback is not None else None,
                degraded,
                Json(meta or {}),
                started,
            ),
        )
        conn.commit()


def adopt_info(job_id: str) -> LabJob | None:
    """Fetch an existing job for adoption (alias of :func:`get_job`)."""
    return get_job(job_id)


# ── lifecycle ────────────────────────────────────────────────────────────────
def set_status(
    job_id: str,
    status: str,
    *,
    error: str | None = None,
    mark_started: bool = False,
    mark_finished: bool = False,
) -> None:
    """Set a job's status (plain setter — caller validates legality + logs event).

    ``mark_started`` stamps ``started_at`` if still null; ``mark_finished`` stamps
    ``finished_at``. Terminal statuses always stamp ``finished_at``.
    """
    finish = mark_finished or status in P.TERMINAL_STATUSES
    with pg_connection() as conn:
        conn.execute(
            """
            UPDATE labjob SET
                status = %s,
                error = COALESCE(%s, error),
                started_at = CASE WHEN %s AND started_at IS NULL THEN now() ELSE started_at END,
                finished_at = CASE WHEN %s THEN now() ELSE finished_at END
            WHERE job_id = %s
            """,
            (status, error, mark_started, finish, job_id),
        )
        conn.commit()


def set_progress(job_id: str, progress: dict[str, Any]) -> None:
    with pg_connection() as conn:
        conn.execute("UPDATE labjob SET progress = %s WHERE job_id = %s", (Json(progress), job_id))
        conn.commit()


def set_links(job_id: str, links: dict[str, Any]) -> None:
    """Shallow-merge ``links`` into the existing jsonb (last-writer-wins per key)."""
    with pg_connection() as conn:
        conn.execute(
            "UPDATE labjob SET links = links || %s::jsonb WHERE job_id = %s", (Json(links), job_id)
        )
        conn.commit()


def set_resources(job_id: str, resources: dict[str, Any]) -> None:
    with pg_connection() as conn:
        conn.execute(
            "UPDATE labjob SET resources = resources || %s::jsonb WHERE job_id = %s",
            (Json(resources), job_id),
        )
        conn.commit()


def set_meta(job_id: str, meta: dict[str, Any]) -> None:
    with pg_connection() as conn:
        conn.execute(
            "UPDATE labjob SET meta = meta || %s::jsonb WHERE job_id = %s", (Json(meta), job_id)
        )
        conn.commit()


def heartbeat(job_id: str) -> None:
    with pg_connection() as conn:
        conn.execute("UPDATE labjob SET last_hb = now() WHERE job_id = %s", (job_id,))
        conn.commit()


# ── reads ────────────────────────────────────────────────────────────────────
def get_job(job_id: str) -> LabJob | None:
    with pg_connection() as conn:
        row = conn.execute(
            f"SELECT {_JOB_COLS} FROM labjob WHERE job_id = %s", (job_id,)
        ).fetchone()
    return _to_job(row) if row else None


def list_jobs(
    *, cleared: bool = False, kind: str | None = None, limit: int | None = None
) -> list[LabJob]:
    """List jobs, uncleared by default. ``cleared=True`` returns only cleared rows.

    The two are different surfaces and sort differently on purpose. Uncleared is
    the **board** — live work plus failures awaiting reconciliation — so it reads
    oldest-first, in the order the queue will run it. Cleared is the **archive**,
    which is a log, so it reads newest-first like one.

    Services are excluded from the board unless asked for by ``kind``. A service
    never finishes, so it can never clear itself off — left in, it would be a
    permanent resident of a surface whose whole point is "these things want
    attention". Naming the kind explicitly still returns them.
    """
    where = ["cleared_at IS NOT NULL"] if cleared else ["cleared_at IS NULL"]
    params: list[Any] = []
    if kind is not None:
        where.append("kind = %s")
        params.append(kind)
    elif not cleared:
        where.append("kind <> %s")
        params.append(P.KIND_SERVICE)
    clause = " AND ".join(where)
    order = "DESC" if cleared else "ASC"
    sql = f"SELECT {_JOB_COLS} FROM labjob WHERE {clause} ORDER BY created_at {order}"
    if limit is not None:
        sql += " LIMIT %s"
        params.append(limit)
    with pg_connection() as conn:
        # SQL is composed only from module-literal column/clause fragments (no
        # user input) — pyright loses the LiteralString taint through ``.join`` /
        # ``+=``; mypy accepts ``str`` here, so suppress on the pyright channel.
        rows = conn.execute(sql, tuple(params)).fetchall()  # pyright: ignore[reportArgumentType]
    return [_to_job(r) for r in rows]


def running_jobs() -> list[LabJob]:
    """Non-terminal, uncleared jobs (for the daemon's pueue/reaper joins)."""
    with pg_connection() as conn:
        rows = conn.execute(
            f"SELECT {_JOB_COLS} FROM labjob "
            "WHERE cleared_at IS NULL AND status NOT IN ('done','failed','terminated') "
            "ORDER BY created_at"
        ).fetchall()
    return [_to_job(r) for r in rows]


# ── clearing / retention ─────────────────────────────────────────────────────
def clear_job(job_id: str, by: str) -> bool:
    """Mark a job cleared (leaves the board, stays queryable). Idempotent."""
    with pg_connection() as conn:
        cur = conn.execute(
            "UPDATE labjob SET cleared_at = now(), cleared_by = %s "
            "WHERE job_id = %s AND cleared_at IS NULL",
            (by, job_id),
        )
        conn.commit()
        return cur.rowcount > 0


def clear_done(*, older_than_seconds: int | None, by: str, kind: str | None = None) -> int:
    """Safety valve: clear terminal jobs (optionally only ones older than N sec).

    Unscoped, this sweeps **every** uncleared terminal job on the board — which
    is what makes it a safety valve, and also what makes it dangerous. It cleared
    409 real jobs (30 of them unreconciled failures) when the test suite called
    it against the live ``lab`` database on 2026-07-15. ``kind`` narrows the
    blast radius: callers that only mean "clear my sweeps" say so, and the tests
    can exercise the sweep against rows they own instead of the whole board.
    """
    params: list[Any] = [by]
    age = ""
    if older_than_seconds is not None:
        age = "AND finished_at < now() - (%s || ' seconds')::interval"
        params.append(str(older_than_seconds))
    if kind is not None:
        age += " AND kind = %s"
        params.append(kind)
    with pg_connection() as conn:
        cur = conn.execute(
            "UPDATE labjob SET cleared_at = now(), cleared_by = %s "
            "WHERE cleared_at IS NULL AND status IN ('done','failed','terminated') "
            f"{age}",
            tuple(params),
        )
        conn.commit()
        return cur.rowcount


def purge_cleared(*, days: int = P.RETENTION_DAYS) -> int:
    """Delete cleared rows older than ``days`` (events cascade)."""
    with pg_connection() as conn:
        cur = conn.execute(
            "DELETE FROM labjob WHERE cleared_at IS NOT NULL "
            "AND cleared_at < now() - (%s || ' days')::interval",
            (str(days),),
        )
        conn.commit()
        return cur.rowcount


# ── events ───────────────────────────────────────────────────────────────────
def append_event(job_id: str, type_: str, payload: dict[str, Any] | None = None) -> None:
    with pg_connection() as conn:
        conn.execute(
            "INSERT INTO labjob_event (job_id, type, payload) VALUES (%s,%s,%s)",
            (job_id, type_, Json(payload or {})),
        )
        conn.commit()


def events_since(after_id: int = 0, *, limit: int = 200) -> list[LabJobEvent]:
    with pg_connection() as conn:
        rows = conn.execute(
            "SELECT id, ts, job_id, type, payload FROM labjob_event "
            "WHERE id > %s ORDER BY id LIMIT %s",
            (after_id, limit),
        ).fetchall()
    return [LabJobEvent(id=r[0], ts=r[1], job_id=r[2], type=r[3], payload=r[4] or {}) for r in rows]


def events_for(job_id: str, *, limit: int = 200) -> list[LabJobEvent]:
    with pg_connection() as conn:
        rows = conn.execute(
            "SELECT id, ts, job_id, type, payload FROM labjob_event "
            "WHERE job_id = %s ORDER BY ts DESC LIMIT %s",
            (job_id, limit),
        ).fetchall()
    return [LabJobEvent(id=r[0], ts=r[1], job_id=r[2], type=r[3], payload=r[4] or {}) for r in rows]


# ── callback + reaper support (daemon) ───────────────────────────────────────
def undelivered_terminal() -> list[LabJob]:
    """Terminal jobs whose callback is pending delivery (once-only guard)."""
    with pg_connection() as conn:
        rows = conn.execute(
            f"SELECT {_JOB_COLS} FROM labjob "
            "WHERE status IN ('done','failed','terminated') "
            "AND callback IS NOT NULL AND callback_delivered_at IS NULL"
        ).fetchall()
    return [_to_job(r) for r in rows]


def mark_callback_delivered(job_id: str) -> None:
    with pg_connection() as conn:
        conn.execute("UPDATE labjob SET callback_delivered_at = now() WHERE job_id = %s", (job_id,))
        conn.commit()


#: Prefix for the ``cleared_by`` of a job that cleared itself once finished.
#: Recorded as ``auto:<status>`` (``auto:done`` / ``auto:failed`` /
#: ``auto:terminated``) so the audit distinguishes a self-clear from a human's
#: `labjobs clear`, and says which kind of ending it was.
CLEARED_BY_AUTO_PREFIX = "auto:"
#: Retained: rows cleared before failures also auto-cleared carry this marker.
CLEARED_BY_AUTO = "auto:succeeded"


def autoclear_finished() -> int:
    """Clear every job that has finished, however it ended. Returns the count.

    The board is live work (ADR-077 amendment c): a finished job — done, failed,
    or killed — is no longer work, so it clears itself and drops off. Failures
    are not lost, they move: the TUI's job-log pane reads finished jobs straight
    out of Postgres, and `labjobs list --cleared` is the archive. Clearing has
    never meant deleting.

    Gated on callback delivery. Clearing is what makes a row eligible for
    ``purge_cleared``, so clearing before the callback fired would put the row on
    a path to deletion with its notification still owed — and the callback query
    (``undelivered_terminal``) would have nothing to find. A job with no callback
    owes nothing and clears immediately. This gate matters *more* for failures
    than it ever did for successes: a failure's callback is the one someone is
    actually waiting on.
    """
    with pg_connection() as conn:
        cur = conn.execute(
            "UPDATE labjob SET cleared_at = now(), cleared_by = %s || status "
            "WHERE cleared_at IS NULL AND status = ANY(%s) "
            "AND (callback IS NULL OR callback_delivered_at IS NOT NULL)",
            (CLEARED_BY_AUTO_PREFIX, list(P.TERMINAL_STATUSES)),
        )
        conn.commit()
        return cur.rowcount


def stale_candidates(*, threshold_seconds: int = P.STALE_AFTER_SECONDS) -> list[LabJob]:
    """Running/starting/paused jobs whose heartbeat is older than the threshold.

    A NULL ``last_hb`` falls back to ``started_at``/``created_at`` age — a
    just-started job that hasn't heartbeaten yet is NOT stale (2026-07-15
    verifier Finding D: the old ``last_hb IS NULL`` clause flagged every fresh
    job within seconds of the daemon tick).
    """
    with pg_connection() as conn:
        rows = conn.execute(
            f"SELECT {_JOB_COLS} FROM labjob "
            "WHERE cleared_at IS NULL AND status IN ('running','starting','paused') "
            "AND COALESCE(last_hb, started_at, created_at)"
            "    < now() - (%s || ' seconds')::interval "
            "ORDER BY last_hb NULLS FIRST",
            (str(threshold_seconds),),
        ).fetchall()
    return [_to_job(r) for r in rows]


# ── row adapter ──────────────────────────────────────────────────────────────
def _to_job(r: tuple[Any, ...]) -> LabJob:
    return LabJob(
        job_id=r[0],
        kind=r[1],
        title=r[2],
        description=r[3],
        issuer=r[4],
        issuer_session=r[5],
        host=r[6],
        pid=r[7],
        status=r[8],
        links=r[9] or {},
        resources=r[10] or {},
        progress=r[11] or {},
        est_seconds=r[12],
        callback=r[13],
        callback_delivered_at=r[14],
        error=r[15],
        degraded=r[16],
        created_at=r[17],
        started_at=r[18],
        finished_at=r[19],
        last_hb=r[20],
        cleared_at=r[21],
        cleared_by=r[22],
        meta=r[23] or {},
    )
