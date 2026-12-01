"""Typed ledger accessors (R24-R26).

Raw psycopg3 with Pydantic row models — no ORM (C2). Writes are direct and
idempotent on the primary key (R26): the CLI/SDK write Postgres regardless
of whether the bus is up. All accessors take a ``schema`` so the test suite
can point them at a throwaway schema; the schema name is composed with
``psycopg.sql.Identifier`` (proper quoting, never string-interpolated into
the query text).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from psycopg import sql
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import BaseModel

from lab.council.ledger.pool import SCHEMA, get_pool
from lab.council.schema import Event


class ConsultationRow(BaseModel):
    id: uuid.UUID
    session_id: str | None
    parent_id: str | None
    mode: str
    tag: str | None
    model_ids: list[str]
    tokens_in: int | None
    tokens_out: int | None
    cost_usd: float | None
    latency_ms: int | None
    ok: bool
    created_at: datetime


class OutcomeRow(BaseModel):
    consultation_id: uuid.UUID
    changed: bool
    note: str | None
    marked_at: datetime


class HitRateRow(BaseModel):
    model_id: str
    tag: str | None
    hit_rate: float | None
    n_marked: int


class LogRow(BaseModel):
    """A `council log` line: consultation joined with outcome presence."""

    id: uuid.UUID
    created_at: datetime
    mode: str
    tag: str | None
    model_ids: list[str]
    tokens_in: int | None
    tokens_out: int | None
    cost_usd: float | None
    latency_ms: int | None
    ok: bool
    outcome_marked: bool
    changed: bool | None


class ExecutorRunRow(BaseModel):
    """One row of ``council.executor_runs`` (design §10, amendment 3)."""

    id: uuid.UUID
    adapter: str
    task: str
    workspace: str
    model_card: str
    cc_session_id: str | None
    claude_version: str | None
    status: str
    started_at: datetime
    ended_at: datetime | None
    artifacts: list[dict[str, Any]] | None
    transcript_path: str | None
    usage: dict[str, Any] | None
    reason: str | None
    hardening_level: str | None = None


def _pool(pool: ConnectionPool | None, dsn_override: str | None) -> ConnectionPool:
    return pool or get_pool(dsn_override)


def insert_consultation(
    *,
    consultation_id: uuid.UUID,
    session_id: str | None,
    parent_id: str | None,
    mode: str,
    tag: str | None,
    model_ids: list[str],
    tokens_in: int | None,
    tokens_out: int | None,
    cost_usd: float | None,
    latency_ms: int | None,
    ok: bool,
    schema: str = SCHEMA,
    pool: ConnectionPool | None = None,
    dsn_override: str | None = None,
) -> uuid.UUID:
    """Insert one consultation row, idempotent on ``id`` (R24, R26)."""
    p = _pool(pool, dsn_override)
    query = sql.SQL(
        "insert into {}.consultations "
        "(id, session_id, parent_id, mode, tag, model_ids, tokens_in, tokens_out, "
        " cost_usd, latency_ms, ok) "
        "values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
        "on conflict (id) do nothing"
    ).format(sql.Identifier(schema))
    with p.connection() as conn:
        conn.execute(
            query,
            (
                consultation_id,
                session_id,
                parent_id,
                mode,
                tag,
                model_ids,
                tokens_in,
                tokens_out,
                cost_usd,
                latency_ms,
                ok,
            ),
        )
        conn.commit()
    return consultation_id


def insert_event(
    event: Event,
    *,
    schema: str = SCHEMA,
    pool: ConnectionPool | None = None,
    dsn_override: str | None = None,
) -> None:
    """Append an event to the durable mirror, idempotent on ``event_id`` (R26)."""
    p = _pool(pool, dsn_override)
    query = sql.SQL(
        "insert into {}.events (event_id, ts, type, session_id, parent_id, payload) "
        "values (%s, to_timestamp(%s), %s, %s, %s, %s) "
        "on conflict (event_id) do nothing"
    ).format(sql.Identifier(schema))
    with p.connection() as conn:
        conn.execute(
            query,
            (
                uuid.UUID(event.event_id),
                event.ts,
                event.type,
                event.session_id,
                event.parent_id,
                Jsonb(event.payload),
            ),
        )
        conn.commit()


def mark_outcome(
    *,
    consultation_id: uuid.UUID,
    changed: bool,
    note: str | None = None,
    schema: str = SCHEMA,
    pool: ConnectionPool | None = None,
    dsn_override: str | None = None,
) -> None:
    """Record (or update) the outcome for a consultation (R13, R25)."""
    p = _pool(pool, dsn_override)
    query = sql.SQL(
        "insert into {}.outcomes (consultation_id, changed, note) "
        "values (%s, %s, %s) "
        "on conflict (consultation_id) do update set "
        "changed = excluded.changed, note = excluded.note, marked_at = now()"
    ).format(sql.Identifier(schema))
    with p.connection() as conn:
        conn.execute(query, (consultation_id, changed, note))
        conn.commit()


def get_consultation(
    consultation_id: uuid.UUID,
    *,
    schema: str = SCHEMA,
    pool: ConnectionPool | None = None,
    dsn_override: str | None = None,
) -> ConsultationRow | None:
    p = _pool(pool, dsn_override)
    query = sql.SQL(
        "select id, session_id, parent_id, mode, tag, model_ids, tokens_in, "
        "tokens_out, cost_usd, latency_ms, ok, created_at "
        "from {}.consultations where id = %s"
    ).format(sql.Identifier(schema))
    with p.connection() as conn:
        row = conn.execute(query, (consultation_id,)).fetchone()
    if row is None:
        return None
    return _consultation_from_row(row)


def _consultation_from_row(row: tuple[Any, ...]) -> ConsultationRow:
    return ConsultationRow(
        id=row[0],
        session_id=row[1],
        parent_id=row[2],
        mode=row[3],
        tag=row[4],
        model_ids=list(row[5]),
        tokens_in=row[6],
        tokens_out=row[7],
        cost_usd=float(row[8]) if row[8] is not None else None,
        latency_ms=row[9],
        ok=row[10],
        created_at=row[11],
    )


def recent_consultations(
    *,
    since: datetime | None = None,
    tag: str | None = None,
    unmarked_only: bool = False,
    limit: int = 50,
    schema: str = SCHEMA,
    pool: ConnectionPool | None = None,
    dsn_override: str | None = None,
) -> list[LogRow]:
    """Recent consultations newest-first for `council log` (R12)."""
    p = _pool(pool, dsn_override)
    conditions: list[sql.Composable] = []
    params: list[Any] = []
    if since is not None:
        conditions.append(sql.SQL("c.created_at >= %s"))
        params.append(since)
    if tag is not None:
        conditions.append(sql.SQL("c.tag = %s"))
        params.append(tag)
    if unmarked_only:
        conditions.append(sql.SQL("o.consultation_id is null"))
    where = sql.SQL(" where ") + sql.SQL(" and ").join(conditions) if conditions else sql.SQL("")
    params.append(limit)
    ident = sql.Identifier(schema)
    query = (
        sql.SQL(
            "select c.id, c.created_at, c.mode, c.tag, c.model_ids, c.tokens_in, "
            "c.tokens_out, c.cost_usd, c.latency_ms, c.ok, "
            "(o.consultation_id is not null) as marked, o.changed "
            "from {sch}.consultations c "
            "left join {sch}.outcomes o on o.consultation_id = c.id"
        ).format(sch=ident)
        + where
        + sql.SQL(" order by c.created_at desc limit %s")
    )
    with p.connection() as conn:
        rows = conn.execute(query, tuple(params)).fetchall()
    return [
        LogRow(
            id=r[0],
            created_at=r[1],
            mode=r[2],
            tag=r[3],
            model_ids=list(r[4]),
            tokens_in=r[5],
            tokens_out=r[6],
            cost_usd=float(r[7]) if r[7] is not None else None,
            latency_ms=r[8],
            ok=r[9],
            outcome_marked=r[10],
            changed=r[11],
        )
        for r in rows
    ]


# --- executor runs (design §10, amendments 2 & 3) ------------------------


def insert_executor_run(
    *,
    run_id: uuid.UUID,
    adapter: str,
    task: str,
    workspace: str,
    model_card: str,
    status: str = "pending",
    schema: str = SCHEMA,
    pool: ConnectionPool | None = None,
    dsn_override: str | None = None,
) -> uuid.UUID:
    """Write the ``pending`` executor row BEFORE spawn (amendment 3).

    Idempotent on ``id``: a retried spawn never duplicates the ledger row.
    """
    p = _pool(pool, dsn_override)
    query = sql.SQL(
        "insert into {}.executor_runs (id, adapter, task, workspace, model_card, status) "
        "values (%s,%s,%s,%s,%s,%s) on conflict (id) do nothing"
    ).format(sql.Identifier(schema))
    with p.connection() as conn:
        conn.execute(query, (run_id, adapter, task, workspace, model_card, status))
        conn.commit()
    return run_id


def update_executor_run(
    *,
    run_id: uuid.UUID,
    status: str | None = None,
    cc_session_id: str | None = None,
    claude_version: str | None = None,
    hardening_level: str | None = None,
    artifacts: list[dict[str, Any]] | None = None,
    transcript_path: str | None = None,
    usage: dict[str, Any] | None = None,
    reason: str | None = None,
    set_ended: bool = False,
    schema: str = SCHEMA,
    pool: ConnectionPool | None = None,
    dsn_override: str | None = None,
) -> None:
    """Patch an executor row (running / finalize). Only the given fields are
    written (``coalesce`` keeps unset columns). ``set_ended`` stamps
    ``ended_at = now()``. Finalizing is idempotent — re-running with the same
    terminal status is a harmless no-op update (amendment 3)."""
    p = _pool(pool, dsn_override)
    assignments: list[sql.Composable] = []
    params: list[Any] = []
    if status is not None:
        assignments.append(sql.SQL("status = %s"))
        params.append(status)
    if cc_session_id is not None:
        assignments.append(sql.SQL("cc_session_id = %s"))
        params.append(cc_session_id)
    if claude_version is not None:
        assignments.append(sql.SQL("claude_version = %s"))
        params.append(claude_version)
    if hardening_level is not None:
        assignments.append(sql.SQL("hardening_level = %s"))
        params.append(hardening_level)
    if artifacts is not None:
        assignments.append(sql.SQL("artifacts = %s"))
        params.append(Jsonb(artifacts))
    if transcript_path is not None:
        assignments.append(sql.SQL("transcript_path = %s"))
        params.append(transcript_path)
    if usage is not None:
        assignments.append(sql.SQL("usage = %s"))
        params.append(Jsonb(usage))
    if reason is not None:
        assignments.append(sql.SQL("reason = %s"))
        params.append(reason)
    if set_ended:
        assignments.append(sql.SQL("ended_at = now()"))
    if not assignments:
        return
    params.append(run_id)
    query = (
        sql.SQL("update {}.executor_runs set ").format(sql.Identifier(schema))
        + sql.SQL(", ").join(assignments)
        + sql.SQL(" where id = %s")
    )
    with p.connection() as conn:
        conn.execute(query, tuple(params))
        conn.commit()


def get_executor_run(
    run_id: uuid.UUID,
    *,
    schema: str = SCHEMA,
    pool: ConnectionPool | None = None,
    dsn_override: str | None = None,
) -> ExecutorRunRow | None:
    p = _pool(pool, dsn_override)
    query = sql.SQL(
        "select id, adapter, task, workspace, model_card, cc_session_id, claude_version, "
        "status, started_at, ended_at, artifacts, transcript_path, usage, reason, hardening_level "
        "from {}.executor_runs where id = %s"
    ).format(sql.Identifier(schema))
    with p.connection() as conn:
        row = conn.execute(query, (run_id,)).fetchone()
    if row is None:
        return None
    return ExecutorRunRow(
        id=row[0],
        adapter=row[1],
        task=row[2],
        workspace=row[3],
        model_card=row[4],
        cc_session_id=row[5],
        claude_version=row[6],
        status=row[7],
        started_at=row[8],
        ended_at=row[9],
        artifacts=list(row[10]) if row[10] is not None else None,
        transcript_path=row[11],
        usage=row[12],
        reason=row[13],
        hardening_level=row[14],
    )


def insert_dead_letter(
    *,
    dead_letter_id: uuid.UUID,
    executor_run_id: uuid.UUID | None,
    raw: str,
    reason: str,
    schema: str = SCHEMA,
    pool: ConnectionPool | None = None,
    dsn_override: str | None = None,
) -> None:
    """Persist an unparseable / unknown stream-json line (amendment 2)."""
    p = _pool(pool, dsn_override)
    query = sql.SQL(
        "insert into {}.executor_dead_letters (id, executor_run_id, raw, reason) "
        "values (%s,%s,%s,%s) on conflict (id) do nothing"
    ).format(sql.Identifier(schema))
    with p.connection() as conn:
        conn.execute(query, (dead_letter_id, executor_run_id, raw, reason))
        conn.commit()


def reap_orphan_executor_runs(
    *,
    older_than_s: int = 1800,
    schema: str = SCHEMA,
    pool: ConnectionPool | None = None,
    dsn_override: str | None = None,
) -> list[uuid.UUID]:
    """Finalize rows stuck ``pending``/``running`` past ``older_than_s`` to
    ``timeout`` (amendment 3 — ``council exec reap``). Returns the reaped ids."""
    p = _pool(pool, dsn_override)
    query = sql.SQL(
        "update {}.executor_runs set status = 'timeout', ended_at = now(), "
        "reason = coalesce(reason, 'reaped: orphaned past timeout') "
        "where status in ('pending','running') "
        "and started_at < now() - make_interval(secs => %s) "
        "returning id"
    ).format(sql.Identifier(schema))
    with p.connection() as conn:
        rows = conn.execute(query, (older_than_s,)).fetchall()
        conn.commit()
    return [r[0] for r in rows]


def hit_rates(
    *,
    schema: str = SCHEMA,
    pool: ConnectionPool | None = None,
    dsn_override: str | None = None,
) -> list[HitRateRow]:
    """Outcome hit-rate per (model_id, tag) (R25, design §5 query).

    NB: an explicit lateral join (not the comma form) so the LEFT JOIN on
    ``outcomes`` can reference ``c`` — the comma-then-left-join shape in
    design §5 binds the join to ``unnest(...)`` only and errors.
    """
    p = _pool(pool, dsn_override)
    ident = sql.Identifier(schema)
    query = sql.SQL(
        "select m as model_id, c.tag, "
        "count(*) filter (where o.changed)::float / nullif(count(o.*),0) as hit_rate, "
        "count(o.*) as n_marked "
        "from {sch}.consultations c "
        "cross join lateral unnest(c.model_ids) as m "
        "left join {sch}.outcomes o on o.consultation_id = c.id "
        "group by m, c.tag order by n_marked desc, m"
    ).format(sch=ident)
    with p.connection() as conn:
        rows = conn.execute(query).fetchall()
    return [
        HitRateRow(
            model_id=r[0],
            tag=r[1],
            hit_rate=float(r[2]) if r[2] is not None else None,
            n_marked=int(r[3]),
        )
        for r in rows
    ]
