"""Numbered plain-SQL migration runner (`council db migrate`, R24).

Applies ``migrations/NNNN_*.sql`` in order, idempotently, tracking applied
files in ``<schema>.schema_migrations`` (design §5). No ORM (C2). Each
migration file is applied in a single transaction; re-running is a no-op.

Test hook: ``schema`` defaults to ``council`` but can be overridden so the
suite exercises the real migrate logic against a throwaway schema
(``council_test_<rand>``). The DDL file itself is authored with the literal
``council`` schema (design §5); when a different schema is requested the
runner rewrites the schema token (whole-word only, so index names that
merely start with ``council`` are left intact).
"""

from __future__ import annotations

import re
from pathlib import Path

from psycopg import sql
from psycopg_pool import ConnectionPool

from lab.council.ledger.pool import SCHEMA, get_pool

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
_MIGRATION_RE = re.compile(r"^(\d+)_.*\.sql$")


def _migration_files() -> list[tuple[int, Path]]:
    out: list[tuple[int, Path]] = []
    for p in sorted(MIGRATIONS_DIR.glob("*.sql")):
        m = _MIGRATION_RE.match(p.name)
        if m:
            out.append((int(m.group(1)), p))
    out.sort(key=lambda t: t[0])
    return out


def _rewrite_schema(sql_text: str, schema: str) -> str:
    """Retarget the SQL at ``schema`` (whole-word ``council`` only)."""
    if schema == SCHEMA:
        return sql_text
    return re.sub(rf"\b{SCHEMA}\b", schema, sql_text)


def _ensure_tracking(pool: ConnectionPool, schema: str) -> None:
    ident = sql.Identifier(schema)
    with pool.connection() as conn:
        conn.execute(sql.SQL("create schema if not exists {}").format(ident))
        conn.execute(
            sql.SQL(
                "create table if not exists {}.schema_migrations ("
                "  version int primary key,"
                "  filename text not null,"
                "  applied_at timestamptz not null default now()"
                ")"
            ).format(ident)
        )
        conn.commit()


def _applied_versions(pool: ConnectionPool, schema: str) -> set[int]:
    query = sql.SQL("select version from {}.schema_migrations").format(sql.Identifier(schema))
    with pool.connection() as conn:
        rows = conn.execute(query).fetchall()
    return {int(r[0]) for r in rows}


def migrate(
    *,
    schema: str = SCHEMA,
    dsn_override: str | None = None,
    pool: ConnectionPool | None = None,
) -> list[int]:
    """Apply all pending migrations. Returns the versions newly applied.

    Idempotent: already-applied versions are skipped (R26).
    """
    pool = pool or get_pool(dsn_override)
    _ensure_tracking(pool, schema)
    done = _applied_versions(pool, schema)
    newly: list[int] = []
    for version, path in _migration_files():
        if version in done:
            continue
        sql_text = _rewrite_schema(path.read_text(), schema)
        insert = sql.SQL(
            "insert into {}.schema_migrations (version, filename) "
            "values (%s, %s) on conflict (version) do nothing"
        ).format(sql.Identifier(schema))
        with pool.connection() as conn:
            # Trusted, version-controlled migration file executed as-is (multi
            # statement); not a LiteralString, hence the narrow pyright waiver.
            conn.execute(sql_text)  # pyright: ignore[reportCallIssue, reportArgumentType]
            conn.execute(insert, (version, path.name))
            conn.commit()
        newly.append(version)
    return newly
