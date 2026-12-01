"""Shared, settings-driven psycopg connection pool.

Every control/trust/spend tool call used to open its own TCP connection to
Postgres (``psycopg.connect(dsn)``), pay a full handshake, run one statement,
and tear the socket down. Under a sweep that fires thousands of ledger
read/writes the handshake tax dominates. This module hands out connections
from a single process-wide :class:`psycopg_pool.ConnectionPool` instead.

Design constraints:

- **Lazy.** The pool is created on first use and opens with ``min_size=0`` so
  a process that never touches Postgres (most unit tests) creates zero
  connections and needs no reachable DB.
- **Optional.** If ``psycopg_pool`` is somehow unavailable, or opening the
  pool fails, :func:`pg_connection` transparently falls back to a direct
  ``psycopg.connect`` so callers keep working.
- **Drop-in.** ``with pg_connection() as conn, conn.cursor() as cur:`` mirrors
  the old ``with psycopg.connect(dsn) as conn, ...`` shape. Callers still
  ``conn.commit()`` on write paths; the pool rolls back anything left open
  when the connection returns.

Usage::

    from lab.core.pg_pool import pg_connection

    with pg_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT 1")
        conn.commit()
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING

import psycopg

from lab.core.settings import get_settings

if TYPE_CHECKING:
    from psycopg.rows import TupleRow
    from psycopg_pool import ConnectionPool

logger = logging.getLogger(__name__)

_pool: ConnectionPool | None = None
_pool_lock = threading.Lock()
_pool_disabled = False

#: libpq connection keywords applied to every pooled connection so a
#: half-dead TCP flow errors out within a bounded time instead of blocking a
#: pool slot forever. The lab reaches Postgres over a pasta-NAT'd tailnet flow
#: (100.64.0.10:5432); that NAT silently drops idle flows, and psycopg has
#: NO socket read-timeout — so without keepalives a ``commit`` / reconnect on a
#: torn-down flow blocks indefinitely, the pool's grow latch never clears, and
#: every subsequent checkout PoolTimeouts (the EXP-053f record-sweep cliff:
#: cells 0-151 healthy, 152-399 all instant PoolTimeout). Keepalives make the
#: kernel probe the peer and surface a dead flow as an OperationalError the
#: pool can recover from; ``connect_timeout`` bounds the (re)connect itself.
_KEEPALIVE_KWARGS: dict[str, int] = {
    "connect_timeout": 10,
    "keepalives": 1,
    "keepalives_idle": 30,
    "keepalives_interval": 10,
    "keepalives_count": 3,
}


def get_pool() -> ConnectionPool | None:
    """Return the shared connection pool, creating it lazily.

    Returns ``None`` (and disables further attempts) if the pool can't be
    constructed — callers fall back to a direct connect. The pool opens with
    ``min_size=0`` so no socket is created until the first checkout.
    """
    global _pool, _pool_disabled  # noqa: PLW0603  # reason: module-level singleton
    if _pool_disabled:
        return None
    if _pool is not None:
        return _pool
    with _pool_lock:
        if _pool is not None:
            return _pool
        if _pool_disabled:
            return None
        try:
            from psycopg_pool import ConnectionPool

            settings = get_settings()
            pool: ConnectionPool[psycopg.Connection[TupleRow]] = ConnectionPool(
                conninfo=settings.pg_dsn,
                # Keepalives + connect_timeout so a half-dead NAT'd flow errors
                # out (recoverable) instead of blocking a slot forever.
                kwargs=dict(_KEEPALIVE_KWARGS),
                min_size=0,
                max_size=settings.pg_pool_max_size,
                timeout=settings.pg_pool_timeout_sec,
                # Validate a connection at checkout: a stale/dead pooled conn is
                # discarded + replaced BEFORE it reaches a caller, instead of
                # the caller hanging on the first query over the dead socket.
                check=ConnectionPool.check_connection,
                open=False,
                name="lab-shared",
            )
            pool.open()
            _pool = pool
            return _pool
        except Exception as exc:  # pragma: no cover - defensive fallback
            logger.warning("psycopg pool unavailable (%s); falling back to direct connect", exc)
            _pool_disabled = True
            return None


@contextmanager
def pg_connection() -> Iterator[psycopg.Connection]:
    """Yield a Postgres connection from the shared pool (or a direct connect).

    On exit the connection is returned to the pool (any open transaction is
    rolled back by the pool's reset). Write paths must ``conn.commit()``
    explicitly, exactly as with a plain ``psycopg.connect``.
    """
    pool = get_pool()
    if pool is None:
        with psycopg.connect(get_settings().pg_dsn) as conn:
            yield conn
        return
    with pool.connection() as conn:
        yield conn


def close_pool() -> None:
    """Close the shared pool (test teardown / graceful shutdown)."""
    global _pool  # noqa: PLW0603  # reason: module-level singleton
    with _pool_lock:
        if _pool is not None:
            _pool.close()
            _pool = None


__all__ = ["close_pool", "get_pool", "pg_connection"]
