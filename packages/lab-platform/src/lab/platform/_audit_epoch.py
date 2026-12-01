"""Serialization epoch for the tamper-evidence audit chains.

Commit ``9f3ae90`` (2026-07-10T10:05:30-04:00) put a ``pg_advisory_xact_lock``
around the SELECT-tip / INSERT read-modify-write in
:func:`lab.platform.control.record_action` and
:func:`lab.platform.trust.record_transition`. Before that lock, two concurrent
writers could read the same chain tip and fork it (both new rows sharing one
``prev_hash``). Live verification found 66 fork groups in ``agent_action_log``
and 218 in ``trust_transitions`` — all of them predating the lock.

The decision (see the commit) was to **annotate, not rewrite**: rewriting the
chains would itself destroy the tamper-evidence property. So any break or fork
whose row was written *before* this epoch is expected historical damage, while a
break or fork at or after the epoch means the serialization lock failed and is a
genuine integrity violation.

Both chain modules import :data:`AUDIT_SERIALIZATION_EPOCH` from here so the
cutoff has a single canonical definition.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

from psycopg import sql

if TYPE_CHECKING:
    import psycopg

#: The moment the audit-chain writes became advisory-lock serialized (commit
#: 9f3ae90). Rows with ``created_at`` before this are pre-serialization and any
#: break/fork among them is known-historical; rows at or after it that still
#: break/fork indicate a genuine integrity failure.
AUDIT_SERIALIZATION_EPOCH = datetime(2026, 7, 10, 10, 5, 30, tzinfo=timezone(timedelta(hours=-4)))

#: Chain tables this module is allowed to classify forks for. Guards the table
#: name interpolated into :func:`classify_fork_groups` (it can't be a bound
#: parameter) against anything but these two trusted literals.
_CHAIN_TABLES = frozenset({"agent_action_log", "trust_transitions"})


def classify_fork_groups(cur: psycopg.Cursor, table: str) -> tuple[int, int]:
    """Split fork groups in ``table`` into (historical, post_epoch) counts.

    A *fork group* is a ``prev_hash`` shared by more than one row. Within a
    group the earliest row (``min(id)``) is the legitimate continuation of the
    chain; every later row is a fork created at its own ``created_at``. A group
    is classified **post-epoch** if any of those later rows was written at or
    after :data:`AUDIT_SERIALIZATION_EPOCH` — the serialization lock should have
    made that impossible, so it is a genuine integrity failure. Otherwise the
    group is **historical** (pre-serialization, known damage).

    Returns ``(historical_fork_count, post_epoch_fork_count)``. Read-only.
    """
    if table not in _CHAIN_TABLES:
        raise ValueError(f"refusing to classify forks for unknown table {table!r}")
    # `table` is allowlisted above and interpolated as a quoted Identifier (it
    # can't be a bound parameter in Postgres); the epoch is a bound parameter.
    query = sql.SQL(
        "SELECT COUNT(*) AS total, "
        "COUNT(*) FILTER (WHERE post_epoch) AS post_epoch FROM ("
        "  SELECT prev_hash, "
        "    bool_or(created_at >= %s AND id <> first_id) AS post_epoch "
        "  FROM ("
        "    SELECT prev_hash, id, created_at, "
        "      MIN(id) OVER (PARTITION BY prev_hash) AS first_id "
        "    FROM {table} WHERE prev_hash IS NOT NULL"
        "  ) w GROUP BY prev_hash HAVING COUNT(*) > 1"
        ") g"
    ).format(table=sql.Identifier(table))
    cur.execute(query, (AUDIT_SERIALIZATION_EPOCH,))
    row = cur.fetchone()
    if row is None:
        return (0, 0)
    total = int(row[0])
    post = int(row[1])
    return (total - post, post)


__all__ = ["AUDIT_SERIALIZATION_EPOCH", "classify_fork_groups"]
