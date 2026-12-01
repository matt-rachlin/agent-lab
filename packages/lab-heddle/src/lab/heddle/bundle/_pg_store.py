"""Postgres source-of-truth for the Bundle lifecycle registry (db ``lab``).

Mirrors the labjobs ``_store`` pattern: raw psycopg3 via the shared
``lab.core.pg_pool`` (no ORM), literal SQL. The manifest is stored by-alias so
``AgentSystemBundle.model_validate`` accepts it on the way back out; lifecycle
state and per-digest transition history live in ``bundle_records`` /
``bundle_transitions`` (migration ``030_bundle_registry.sql``).

DB is ``lab`` (the box default), **never** the ``heddle`` EventStore database —
this is the ASB registry, a sibling of crew/labjobs, not run evidence.

``ensure_schema`` uses a DIRECT autocommit connect (the migration owns its own
``BEGIN/COMMIT``); the data path uses the pooled ``pg_connection``.
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

import psycopg
from lab.heddle.bundle.manifest import AgentSystemBundle
from lab.heddle.bundle.registry import (
    BundleRecord,
    BundleState,
    RegistryError,
    Transition,
)
from psycopg.types.json import Json

from lab.core.pg_pool import pg_connection

#: The migration file that owns the ASB registry schema; ``ensure_schema`` execs it.
MIGRATION_FILENAME = "030_bundle_registry.sql"


def _dsn() -> str:
    """Resolve the Postgres DSN, matching the labjobs fallback ladder.

    ``lab.core.settings`` when importable (the same DSN the shared pool uses), then
    the box default db ``lab`` (``postgresql:///lab``), then the explicit
    ``host=127.0.0.1 dbname=lab user=m`` form.
    """
    with contextlib.suppress(Exception):
        from lab.core.settings import get_settings

        dsn = get_settings().pg_dsn
        if dsn:
            return dsn
    return "postgresql:///lab"


def ensure_schema() -> None:
    """Apply the ASB registry DDL idempotently (self-provision without ``just db-migrate``).

    Execs ``030_bundle_registry.sql`` in autocommit so its embedded ``BEGIN/COMMIT``
    behaves as under psql. Every statement is ``IF NOT EXISTS`` so this is safe to
    call repeatedly and concurrently.
    """
    import lab.core

    migration = Path(lab.core.__file__).resolve().parent.parent / "migrations" / MIGRATION_FILENAME
    sql_text = migration.read_text()
    with psycopg.connect(_dsn(), autocommit=True) as conn:
        conn.execute(sql_text)  # pyright: ignore[reportArgumentType, reportCallIssue]


class PgBundleStore:
    """Postgres-backed :class:`~lab.heddle.bundle._store.BundleStore`."""

    def get(self, digest: str) -> BundleRecord | None:
        with pg_connection() as conn:
            row = conn.execute(
                "SELECT digest, state, manifest FROM bundle_records WHERE digest = %s",
                (digest,),
            ).fetchone()
            if row is None:
                return None
            trows = conn.execute(
                "SELECT to_state, at, note, evidence FROM bundle_transitions "
                "WHERE digest = %s ORDER BY seq",
                (digest,),
            ).fetchall()
        return _to_record(row, trows)

    def list(self) -> list[BundleRecord]:
        with pg_connection() as conn:
            rows = conn.execute(
                "SELECT digest, state, manifest FROM bundle_records ORDER BY created_at"
            ).fetchall()
            records: list[BundleRecord] = []
            for row in rows:
                trows = conn.execute(
                    "SELECT to_state, at, note, evidence FROM bundle_transitions "
                    "WHERE digest = %s ORDER BY seq",
                    (row[0],),
                ).fetchall()
                records.append(_to_record(row, trows))
        return records

    def insert_declared(self, record: BundleRecord) -> BundleRecord:
        manifest = record.manifest
        declared = record.history[0]
        with pg_connection() as conn:
            cur = conn.execute(
                "INSERT INTO bundle_records (digest, name, version, state, manifest) "
                "VALUES (%s, %s, %s, 'declared', %s) "
                "ON CONFLICT (digest) DO NOTHING",
                (
                    record.digest,
                    manifest.name,
                    manifest.version,
                    Json(manifest.model_dump(mode="json", by_alias=True)),
                ),
            )
            if cur.rowcount == 1:
                conn.execute(
                    "INSERT INTO bundle_transitions (digest, to_state, at, note, evidence, seq) "
                    "VALUES (%s, %s, %s, %s, %s, 0)",
                    (
                        record.digest,
                        declared.to_state,
                        declared.at,
                        declared.note,
                        declared.evidence,
                    ),
                )
                conn.commit()
                return record
            conn.commit()
        existing = self.get(record.digest)
        if existing is None:  # pragma: no cover - ON CONFLICT means the row exists
            raise RegistryError(
                f"insert_declared: digest {record.digest!r} vanished after conflict"
            )
        return existing

    def advance(
        self,
        digest: str,
        *,
        from_state: BundleState,
        to_state: BundleState,
        transition: Transition,
    ) -> BundleRecord:
        with pg_connection() as conn:
            cur = conn.execute(
                "UPDATE bundle_records SET state = %s, updated_at = now() "
                "WHERE digest = %s AND state = %s RETURNING digest",
                (to_state, digest, from_state),
            )
            if cur.rowcount == 0:
                conn.rollback()
                raise RegistryError(
                    f"cannot advance {digest!r}: expected state {from_state!r} "
                    "(unknown digest or concurrent modification)"
                )
            conn.execute(
                "INSERT INTO bundle_transitions (digest, to_state, at, note, evidence, seq) "
                "VALUES (%s, %s, %s, %s, %s, "
                "(SELECT COALESCE(MAX(seq) + 1, 0) FROM bundle_transitions WHERE digest = %s))",
                (
                    digest,
                    transition.to_state,
                    transition.at,
                    transition.note,
                    transition.evidence,
                    digest,
                ),
            )
            conn.commit()
        record = self.get(digest)
        if record is None:  # pragma: no cover - just updated it
            raise RegistryError(f"advance: digest {digest!r} vanished after update")
        return record


def _to_record(row: tuple[Any, ...], trows: list[tuple[Any, ...]]) -> BundleRecord:
    """Rebuild a :class:`BundleRecord` from a ``bundle_records`` row + its transitions."""
    digest, state, manifest_json = row[0], row[1], row[2]
    manifest = AgentSystemBundle.model_validate(manifest_json)
    history = tuple(Transition(to_state=t[0], at=t[1], note=t[2], evidence=t[3]) for t in trows)
    return BundleRecord(digest=digest, manifest=manifest, state=state, history=history)
