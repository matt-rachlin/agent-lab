"""Shared fixtures for lab-council tests."""

from __future__ import annotations

import os
import secrets
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import sql
from psycopg_pool import ConnectionPool

REPO_ROOT = Path(__file__).resolve().parents[3]
REGISTRY_PATH = REPO_ROOT / "conf" / "council" / "registry.yaml"

TEST_DSN = os.environ.get("COUNCIL_TEST_PG_DSN", "postgresql://m@/m")


@pytest.fixture
def registry_path() -> Path:
    return REGISTRY_PATH


def _postgres_available() -> bool:
    try:
        with psycopg.connect(TEST_DSN, connect_timeout=2) as conn:
            conn.execute("select 1")
        return True
    except Exception:
        return False


@pytest.fixture
def pg_schema() -> Iterator[tuple[str, ConnectionPool[Any]]]:
    """A throwaway schema + pool for ledger tests.

    Creates ``council_test_<rand>``, yields ``(schema, pool)``, drops the
    schema and closes the pool in teardown. Exercises the real
    ``council db migrate`` logic (queries.migrate rewrites the schema token).
    """
    if not _postgres_available():
        pytest.skip("local Postgres (db m) not available")
    schema = f"council_test_{secrets.token_hex(4)}"
    pool = ConnectionPool(conninfo=TEST_DSN, min_size=1, max_size=2, open=True)
    try:
        yield schema, pool
    finally:
        try:
            with pool.connection() as conn:
                conn.execute(
                    sql.SQL("drop schema if exists {} cascade").format(sql.Identifier(schema))
                )
                conn.commit()
        finally:
            pool.close()
