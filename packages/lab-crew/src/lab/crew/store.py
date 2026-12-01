"""Postgres source-of-truth for crew (db ``lab``).

All coordination *state* lives here so it survives a Valkey outage and an
offline target session — the SPOF that killed nexus. Every write also best-effort
publishes a live event via ``lab.crew.bus``, but the Postgres write is what makes
it durable; the bus is optional. Raw psycopg3 via the shared ``lab.core.pg_pool``
(no ORM), literal SQL, dataclass rows.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import psycopg
from lab.crew import protocol as P
from lab.crew.identity import SelfIdentity
from psycopg.types.json import Json

from lab.core.pg_pool import pg_connection


# ── row types ────────────────────────────────────────────────────────────────
@dataclass(slots=True)
class Session:
    session_id: str
    name: str
    role: str | None
    host: str
    cwd: str | None
    worktree: str | None
    branch: str | None
    pid: int | None
    tmux_session: str | None
    transcript_path: str | None
    status: str
    activity: str | None
    gpu_holder: bool
    started_at: datetime
    last_seen: datetime
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class Claim:
    id: int
    session_id: str
    resource: str
    kind: str
    mode: str
    note: str | None
    active: bool
    created_at: datetime
    released_at: datetime | None
    owner_name: str | None = None


@dataclass(slots=True)
class Message:
    id: int
    from_session: str | None
    from_name: str | None
    to_name: str | None
    to_role: str | None
    broadcast: bool
    body: str
    created_at: datetime
    read_at: datetime | None
    delivered: bool


@dataclass(slots=True)
class Event:
    id: int
    ts: datetime
    session_id: str | None
    kind: str
    payload: dict[str, Any]


_SESSION_COLS = (
    "session_id, name, role, host, cwd, worktree, branch, pid, tmux_session, "
    "transcript_path, status, activity, gpu_holder, started_at, last_seen, meta"
)


def _dsn() -> str:
    try:
        from lab.core.settings import get_settings

        return get_settings().pg_dsn
    except Exception:
        return P.pg_dsn()


# ── schema provisioning ──────────────────────────────────────────────────────
def ensure_schema() -> None:
    """Apply the crew DDL idempotently (self-provision without ``just db-migrate``).

    Execs the same ``020_crew_coordination.sql`` migration file in autocommit so
    its embedded ``BEGIN/COMMIT`` behaves as under psql. All statements are
    ``IF NOT EXISTS`` so this is safe to call repeatedly and concurrently.
    """
    import lab.core

    migration = (
        Path(lab.core.__file__).resolve().parent.parent / "migrations" / P.MIGRATION_FILENAME
    )
    sql_text = migration.read_text()
    with psycopg.connect(_dsn(), autocommit=True) as conn:
        conn.execute(sql_text)  # pyright: ignore[reportArgumentType, reportCallIssue]


# ── roster ───────────────────────────────────────────────────────────────────
def upsert_session(
    ident: SelfIdentity, *, status: str = P.STATUS_IDLE, activity: str | None = None
) -> None:
    """Register or refresh a session row (keyed on session_id)."""
    with pg_connection() as conn:
        conn.execute(
            """
            INSERT INTO crew_session (
                session_id, name, role, host, cwd, worktree, branch, pid,
                tmux_session, transcript_path, status, activity, last_seen, meta
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s, now(), %s)
            ON CONFLICT (session_id) DO UPDATE SET
                name = EXCLUDED.name,
                role = EXCLUDED.role,
                host = EXCLUDED.host,
                cwd = EXCLUDED.cwd,
                worktree = EXCLUDED.worktree,
                branch = EXCLUDED.branch,
                -- COALESCE, never a bare overwrite: a caller that failed to
                -- resolve an anchor (detached child, odd process tree) passes
                -- pid=NULL, and blanking a good anchor silently drops the row
                -- back to 30-minute transcript-TTL liveness. A real re-exec
                -- (compaction) resolves a NEW pid, which is non-NULL and wins.
                pid = COALESCE(EXCLUDED.pid, crew_session.pid),
                tmux_session = EXCLUDED.tmux_session,
                transcript_path = EXCLUDED.transcript_path,
                status = EXCLUDED.status,
                activity = COALESCE(EXCLUDED.activity, crew_session.activity),
                last_seen = now(),
                -- meta MUST refresh with pid: the liveness guards live here
                -- (pane_pid_starttime, boot_id, anchor_kind) and must describe
                -- the CURRENT process. Claude re-execs on context compaction, so
                -- a row that kept a stale start-time guard beside a fresh pid
                -- would fail the reuse check and false-reap a live session.
                -- Merge (not replace) so unrelated keys survive; EXCLUDED wins.
                meta = crew_session.meta || EXCLUDED.meta
            """,
            (
                ident.session_id,
                ident.name,
                ident.role,
                ident.host,
                ident.cwd,
                ident.worktree,
                ident.branch,
                ident.pid,
                ident.tmux_session,
                ident.transcript_path,
                status,
                activity,
                Json(ident.meta),
            ),
        )
        conn.commit()


def set_status(session_id: str, status: str, activity: str | None = None) -> None:
    with pg_connection() as conn:
        conn.execute(
            "UPDATE crew_session SET status=%s, last_seen=now(), "
            "activity=COALESCE(%s, activity) WHERE session_id=%s",
            (status, activity, session_id),
        )
        conn.commit()


def touch(session_id: str) -> None:
    with pg_connection() as conn:
        conn.execute("UPDATE crew_session SET last_seen=now() WHERE session_id=%s", (session_id,))
        conn.commit()


class NameTaken(RuntimeError):
    """Another live session already holds that crew name."""


def rename(session_id: str, new_name: str) -> None:
    """Rename a session. Raises :class:`NameTaken` if the name is in use.

    ``crew_session.name`` is UNIQUE, so a collision used to surface as a raw
    psycopg UniqueViolation traceback dumped at the operator — off-pattern for a
    module whose contract is fail-soft, and it reads like crew broke when in fact
    the constraint did its job.
    """
    try:
        with pg_connection() as conn:
            conn.execute(
                "UPDATE crew_session SET name=%s WHERE session_id=%s", (new_name, session_id)
            )
            conn.commit()
    except psycopg.errors.UniqueViolation as exc:
        raise NameTaken(new_name) from exc


def set_gpu_holder(session_id: str, holder: bool) -> None:
    with pg_connection() as conn:
        conn.execute(
            "UPDATE crew_session SET gpu_holder=%s WHERE session_id=%s", (holder, session_id)
        )
        conn.commit()


def mark_gone(session_id: str) -> None:
    """Mark a session gone and release its active claims."""
    with pg_connection() as conn:
        conn.execute(
            "UPDATE crew_session SET status=%s, last_seen=now() WHERE session_id=%s",
            (P.STATUS_GONE, session_id),
        )
        conn.execute(
            "UPDATE crew_claim SET active=false, released_at=now() WHERE session_id=%s AND active",
            (session_id,),
        )
        conn.commit()


def get_session(name_or_id: str) -> Session | None:
    with pg_connection() as conn:
        row = conn.execute(
            f"SELECT {_SESSION_COLS} FROM crew_session WHERE session_id=%s OR name=%s "
            "ORDER BY last_seen DESC LIMIT 1",
            (name_or_id, name_or_id),
        ).fetchone()
    return _to_session(row) if row else None


def list_sessions(include_gone: bool = False) -> list[Session]:
    where = "" if include_gone else "WHERE status <> 'gone'"
    with pg_connection() as conn:
        rows = conn.execute(
            f"SELECT {_SESSION_COLS} FROM crew_session {where} ORDER BY last_seen DESC"
        ).fetchall()
    return [_to_session(r) for r in rows]


# ── claims ───────────────────────────────────────────────────────────────────
def add_claim(
    session_id: str,
    resource: str,
    *,
    kind: str = "path",
    mode: str = "write",
    note: str | None = None,
    expires_at: datetime | None = None,
) -> int:
    with pg_connection() as conn:
        row = conn.execute(
            "INSERT INTO crew_claim (session_id, resource, kind, mode, note, expires_at) "
            "VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
            (session_id, resource, kind, mode, note, expires_at),
        ).fetchone()
        conn.commit()
    assert row is not None
    return int(row[0])


#: Shown in `crew claims --auto`; makes it obvious a row was not typed by a human.
_AUTO_NOTE = "auto: recorded on write"


def upsert_auto_claim(session_id: str, resource: str, *, ttl_seconds: int) -> int:
    """Record or refresh this session's auto-claim on ``resource``.

    Upsert, not insert: the hook re-claims a path it is actively editing to push
    the expiry out, and a row per edit would turn the claim board into an edit
    log. Scoped to ``kind='auto'`` by the partial unique index (migration 026),
    so a manual claim on the same path is untouched and still wins on display.
    """
    with pg_connection() as conn:
        row = conn.execute(
            "INSERT INTO crew_claim (session_id, resource, kind, mode, note, expires_at) "
            "VALUES (%s,%s,'auto','write',%s, now() + make_interval(secs => %s)) "
            "ON CONFLICT (session_id, resource) WHERE active AND kind = 'auto' "
            "DO UPDATE SET expires_at = now() + make_interval(secs => %s) "
            "RETURNING id",
            (session_id, resource, _AUTO_NOTE, ttl_seconds, ttl_seconds),
        ).fetchone()
        conn.commit()
    assert row is not None
    return int(row[0])


def active_claims(include_auto: bool = True) -> list[Claim]:
    """Claims that are active and unexpired.

    An expired auto-claim is filtered here rather than swept by the reaper, so
    the gate can never consult a stale reservation even if no sweep has run.
    """
    kind_filter = "" if include_auto else "AND c.kind <> 'auto'"
    with pg_connection() as conn:
        rows = conn.execute(
            "SELECT c.id, c.session_id, c.resource, c.kind, c.mode, c.note, c.active, "
            "c.created_at, c.released_at, s.name "
            "FROM crew_claim c LEFT JOIN crew_session s ON s.session_id = c.session_id "
            f"WHERE c.active AND (c.expires_at IS NULL OR c.expires_at > now()) {kind_filter} "
            "ORDER BY c.created_at"
        ).fetchall()
    return [_to_claim(r) for r in rows]


def claims_for(session_id: str) -> list[Claim]:
    """This session's active, unexpired claims.

    The expiry filter must match ``active_claims``: the auto-claim path uses this
    to ask "am I already covered here?", and an expired row answering yes would
    suppress the renewal of the very claim that just lapsed.
    """
    with pg_connection() as conn:
        rows = conn.execute(
            "SELECT c.id, c.session_id, c.resource, c.kind, c.mode, c.note, c.active, "
            "c.created_at, c.released_at, s.name "
            "FROM crew_claim c LEFT JOIN crew_session s ON s.session_id = c.session_id "
            "WHERE c.active AND (c.expires_at IS NULL OR c.expires_at > now()) "
            "AND c.session_id=%s ORDER BY c.created_at",
            (session_id,),
        ).fetchall()
    return [_to_claim(r) for r in rows]


def release_claims(session_id: str, resource: str | None = None) -> int:
    with pg_connection() as conn:
        if resource is None:
            cur = conn.execute(
                "UPDATE crew_claim SET active=false, released_at=now() "
                "WHERE session_id=%s AND active",
                (session_id,),
            )
        else:
            cur = conn.execute(
                "UPDATE crew_claim SET active=false, released_at=now() "
                "WHERE session_id=%s AND resource=%s AND active",
                (session_id, resource),
            )
        conn.commit()
        return cur.rowcount


def release_claim_by_id(claim_id: int) -> None:
    with pg_connection() as conn:
        conn.execute(
            "UPDATE crew_claim SET active=false, released_at=now() WHERE id=%s", (claim_id,)
        )
        conn.commit()


# ── inbox ────────────────────────────────────────────────────────────────────
def send_message(
    *,
    from_session: str | None,
    from_name: str | None,
    to_name: str | None,
    to_role: str | None,
    broadcast: bool,
    body: str,
) -> int:
    with pg_connection() as conn:
        row = conn.execute(
            "INSERT INTO crew_message (from_session, from_name, to_name, to_role, "
            "broadcast, body) VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
            (from_session, from_name, to_name, to_role, broadcast, body),
        ).fetchone()
        conn.commit()
    assert row is not None
    return int(row[0])


_MSG_COLS = (
    "id, from_session, from_name, to_name, to_role, broadcast, body, created_at, read_at, delivered"
)


#: Unread test for a *fan-out* message (broadcast / role): this session has no
#: receipt, and the message post-dates the session. Without the time bound, a
#: freshly-registered session would be handed every broadcast in history.
_UNREAD_FANOUT = (
    "NOT EXISTS (SELECT 1 FROM crew_message_read r "
    "            WHERE r.message_id = m.id AND r.session_id = %(sid)s) "
    "AND m.created_at >= COALESCE("
    "    (SELECT started_at FROM crew_session WHERE session_id = %(sid)s),"
    "    '-infinity'::timestamptz)"
)


def inbox_for(
    name: str, role: str | None, *, session_id: str | None = None, unread_only: bool = True
) -> list[Message]:
    """Messages addressed to this name, its role, or broadcast.

    ``session_id`` makes the read state per-recipient. A name-addressed message
    has exactly one recipient, so the global ``read_at`` is still its authority;
    a broadcast/role message fans out, so "have I seen this" is answered by a
    row in ``crew_message_read`` instead (ADR-069 amendment). Passing no
    ``session_id`` keeps the legacy global-``read_at`` behavior, which is what
    read-only surfaces like the TUI want.
    """
    cols = _MSG_COLS.replace("id,", "m.id,", 1)
    params: dict[str, object] = {"name": name, "role": role, "sid": session_id}
    addressed = (
        "(m.to_name=%(name)s OR (m.to_role IS NOT NULL AND m.to_role=%(role)s) OR m.broadcast)"
    )

    if not unread_only:
        unread = ""
    elif session_id is None:
        unread = "AND m.read_at IS NULL"
    else:
        unread = (
            "AND (CASE WHEN m.broadcast OR m.to_role IS NOT NULL "
            f"          THEN {_UNREAD_FANOUT} "
            "           ELSE m.read_at IS NULL END)"
        )

    with pg_connection() as conn:
        rows = conn.execute(
            f"SELECT {cols} FROM crew_message m WHERE {addressed} {unread} ORDER BY m.created_at",
            params,
        ).fetchall()
    return [_to_message(r) for r in rows]


def mark_read(ids: list[int], *, session_id: str | None = None) -> None:
    """Mark messages read.

    Always stamps ``read_at`` (first-read, for display + name-addressed
    authority). When ``session_id`` is given, also records a per-session receipt
    so a fan-out message is retired for *this* reader only — the first reader
    used to retire it for everyone.
    """
    if not ids:
        return
    with pg_connection() as conn:
        conn.execute(
            "UPDATE crew_message SET read_at=now() WHERE id = ANY(%s) AND read_at IS NULL",
            (ids,),
        )
        if session_id is not None:
            conn.execute(
                "INSERT INTO crew_message_read (message_id, session_id) "
                "SELECT unnest(%s::bigint[]), %s ON CONFLICT DO NOTHING",
                (ids, session_id),
            )
        conn.commit()


def recent_messages(limit: int = 50) -> list[Message]:
    with pg_connection() as conn:
        rows = conn.execute(
            f"SELECT {_MSG_COLS} FROM crew_message ORDER BY created_at DESC LIMIT %s",
            (limit,),
        ).fetchall()
    return [_to_message(r) for r in rows]


# ── events ───────────────────────────────────────────────────────────────────
def log_event(session_id: str | None, kind: str, payload: dict[str, Any] | None = None) -> None:
    with pg_connection() as conn:
        conn.execute(
            "INSERT INTO crew_event (session_id, kind, payload) VALUES (%s,%s,%s)",
            (session_id, kind, Json(payload or {})),
        )
        conn.commit()


def recent_events(limit: int = 100) -> list[Event]:
    with pg_connection() as conn:
        rows = conn.execute(
            "SELECT id, ts, session_id, kind, payload FROM crew_event ORDER BY ts DESC LIMIT %s",
            (limit,),
        ).fetchall()
    return [Event(id=r[0], ts=r[1], session_id=r[2], kind=r[3], payload=r[4] or {}) for r in rows]


# ── row adapters ─────────────────────────────────────────────────────────────
def _to_session(r: tuple[Any, ...]) -> Session:
    return Session(
        session_id=r[0],
        name=r[1],
        role=r[2],
        host=r[3],
        cwd=r[4],
        worktree=r[5],
        branch=r[6],
        pid=r[7],
        tmux_session=r[8],
        transcript_path=r[9],
        status=r[10],
        activity=r[11],
        gpu_holder=r[12],
        started_at=r[13],
        last_seen=r[14],
        meta=r[15] or {},
    )


def _to_claim(r: tuple[Any, ...]) -> Claim:
    return Claim(
        id=r[0],
        session_id=r[1],
        resource=r[2],
        kind=r[3],
        mode=r[4],
        note=r[5],
        active=r[6],
        created_at=r[7],
        released_at=r[8],
        owner_name=r[9],
    )


def _to_message(r: tuple[Any, ...]) -> Message:
    return Message(
        id=r[0],
        from_session=r[1],
        from_name=r[2],
        to_name=r[3],
        to_role=r[4],
        broadcast=r[5],
        body=r[6],
        created_at=r[7],
        read_at=r[8],
        delivered=r[9],
    )
