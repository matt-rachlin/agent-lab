"""psycopg3 connection pool to db ``m`` (design §5, R24).

Raw psycopg3 + ``psycopg_pool`` — no ORM (C2). The DSN defaults to the
local peer-auth socket for db ``m``; override with ``COUNCIL_PG_DSN``.
The pool is a process-wide singleton, opened lazily so importing the
package never touches Postgres.
"""

from __future__ import annotations

import os
import threading

from psycopg_pool import ConnectionPool

DEFAULT_DSN = "postgresql://m@/m"
SCHEMA = "council"


class _PoolHolder:
    """Process-wide singleton pool holder (avoids module ``global``)."""

    def __init__(self) -> None:
        self.pool: ConnectionPool | None = None
        self.dsn: str | None = None
        self.lock = threading.Lock()


_holder = _PoolHolder()


def dsn() -> str:
    """Resolve the Postgres DSN (``COUNCIL_PG_DSN`` env override)."""
    return os.environ.get("COUNCIL_PG_DSN", DEFAULT_DSN)


def get_pool(dsn_override: str | None = None) -> ConnectionPool:
    """Return the process-wide pool, opening it on first use.

    If ``dsn_override`` differs from the current pool's DSN the pool is
    rebuilt (used by tests pointing at a throwaway schema/DSN).
    """
    target = dsn_override or dsn()
    with _holder.lock:
        if _holder.pool is None or _holder.dsn != target:
            if _holder.pool is not None:
                _holder.pool.close()
            _holder.pool = ConnectionPool(conninfo=target, min_size=1, max_size=4, open=True)
            _holder.dsn = target
        return _holder.pool


def close_pool() -> None:
    """Close and drop the process-wide pool (test teardown)."""
    with _holder.lock:
        if _holder.pool is not None:
            _holder.pool.close()
        _holder.pool = None
        _holder.dsn = None
