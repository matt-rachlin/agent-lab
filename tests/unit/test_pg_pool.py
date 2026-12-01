"""Unit tests for `lab.core.pg_pool` — the shared psycopg pool.

The EXP-053f record-sweep cliff (cells 0-151 healthy, 152-399 all instant
``PoolTimeout``) traced to a pool whose connections had no keepalives / no
``connect_timeout`` and no checkout health-check: a half-dead pasta-NAT'd flow
to Postgres blocked a slot forever, the pool's grow latch never cleared, and
every later checkout timed out. These tests pin the self-healing posture
(keepalives + connect_timeout + ``check``) and the module's lazy / optional /
drop-in contract, WITHOUT touching a real database (the real ``ConnectionPool``
is stubbed to capture its constructor kwargs).
"""

from __future__ import annotations

import sys
import types
from typing import Any, ClassVar

import pytest

import lab.core.pg_pool as pg_pool


@pytest.fixture(autouse=True)
def _reset_pool_singleton() -> Any:
    """Each test starts from a clean module singleton."""
    pg_pool._pool = None
    pg_pool._pool_disabled = False
    yield
    pg_pool._pool = None
    pg_pool._pool_disabled = False


class _FakePool:
    """Records the kwargs the pool would be built with; opens without a DB."""

    last_kwargs: ClassVar[dict[str, Any]] = {}

    # Present so `check=ConnectionPool.check_connection` resolves.
    @staticmethod
    def check_connection(conn: Any) -> None:  # pragma: no cover - reference only
        return None

    def __init__(self, **kwargs: Any) -> None:
        type(self).last_kwargs = kwargs
        self.opened = False

    def open(self) -> None:
        self.opened = True

    def close(self) -> None:  # pragma: no cover - teardown convenience
        self.opened = False


def _install_fake_pool(monkeypatch: pytest.MonkeyPatch) -> type[_FakePool]:
    """Make ``from psycopg_pool import ConnectionPool`` yield ``_FakePool``."""
    fake_mod = types.ModuleType("psycopg_pool")
    fake_mod.ConnectionPool = _FakePool  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "psycopg_pool", fake_mod)
    return _FakePool


def test_pool_built_with_keepalive_kwargs(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _install_fake_pool(monkeypatch)
    pool = pg_pool.get_pool()
    assert isinstance(pool, fake)
    kwargs = fake.last_kwargs["kwargs"]
    # The exact keepalive posture the fix mandates.
    assert kwargs["connect_timeout"] == 10
    assert kwargs["keepalives"] == 1
    assert kwargs["keepalives_idle"] == 30
    assert kwargs["keepalives_interval"] == 10
    assert kwargs["keepalives_count"] == 3


def test_pool_built_with_checkout_health_check(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _install_fake_pool(monkeypatch)
    pg_pool.get_pool()
    # A checkout-time validator so a dead pooled conn is replaced, not handed out.
    assert fake.last_kwargs["check"] is fake.check_connection


def test_pool_lazy_min_size_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _install_fake_pool(monkeypatch)
    pg_pool.get_pool()
    # Drop-in/lazy contract preserved: no socket until first checkout.
    assert fake.last_kwargs["min_size"] == 0
    assert fake.last_kwargs["open"] is False


def test_keepalive_kwargs_copied_not_shared(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _install_fake_pool(monkeypatch)
    pg_pool.get_pool()
    passed = fake.last_kwargs["kwargs"]
    # The pool must not receive the module-level dict by reference (a pool that
    # mutates its kwargs would corrupt the shared template).
    assert passed is not pg_pool._KEEPALIVE_KWARGS
    assert passed == pg_pool._KEEPALIVE_KWARGS


def test_get_pool_caches_singleton(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_pool(monkeypatch)
    first = pg_pool.get_pool()
    second = pg_pool.get_pool()
    assert first is second


def test_pool_construction_failure_disables_and_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Optional contract: if the pool can't be built, disable + fall back."""

    class _Boom:
        @staticmethod
        def check_connection(conn: Any) -> None:  # pragma: no cover
            return None

        def __init__(self, **kwargs: Any) -> None:
            raise RuntimeError("no db")

    fake_mod = types.ModuleType("psycopg_pool")
    fake_mod.ConnectionPool = _Boom  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "psycopg_pool", fake_mod)

    assert pg_pool.get_pool() is None
    assert pg_pool._pool_disabled is True
    # Subsequent calls stay disabled (no repeated construction attempts).
    assert pg_pool.get_pool() is None


def test_pg_connection_uses_direct_connect_when_pool_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fallback path: pg_connection() yields a plain psycopg.connect conn."""
    pg_pool._pool_disabled = True

    class _Conn:
        def __enter__(self) -> _Conn:
            return self

        def __exit__(self, *a: Any) -> None:
            return None

    captured: dict[str, Any] = {}

    def _fake_connect(dsn: str) -> _Conn:
        captured["dsn"] = dsn
        return _Conn()

    monkeypatch.setattr(pg_pool.psycopg, "connect", _fake_connect)
    with pg_pool.pg_connection() as conn:
        assert isinstance(conn, _Conn)
    assert "dsn" in captured
