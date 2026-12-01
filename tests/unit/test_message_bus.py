"""Tests for the :class:`MessageBus` composition primitive + the
``message_trace`` startup health check (ADR-033 follow-up).

Sibling to ``test_messaging.py``; same fake-psycopg conventions.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

import psycopg
import pytest
from pydantic import BaseModel

from lab.platform.messaging import (
    Message,
    MessageBus,
    MessagingHealth,
    MessagingHealthError,
    check_messaging_health,
)


class _Demo(BaseModel):
    text: str


# --- Fake psycopg conn for the health + persist paths ------------------- #


class _FakeCursor:
    def __init__(self, conn: _FakeConn) -> None:
        self._conn = conn
        self._result: list[tuple[Any, ...]] = []

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...] | None = None) -> None:
        sql_norm = " ".join(sql.split())
        if sql_norm.startswith("SELECT column_name FROM information_schema.columns"):
            self._result = [(c,) for c in self._conn.columns]
            return
        if sql_norm.startswith("INSERT INTO message_trace"):
            self._conn.inserted_rows.append(params)
            return
        raise AssertionError(f"unexpected SQL: {sql_norm}")

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._result)


class _FakeConn:
    def __init__(self, columns: Sequence[str]) -> None:
        self.columns = list(columns)
        self.inserted_rows: list[Any] = []

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self)

    def commit(self) -> None:
        return None

    def __enter__(self) -> _FakeConn:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


_FULL_SCHEMA = (
    "trace_id",
    "parent_id",
    "sender",
    "recipient",
    "stage",
    "payload",
    "envelope_version",
    "created_at",
)


@pytest.fixture
def healthy_db(monkeypatch: pytest.MonkeyPatch) -> _FakeConn:
    conn = _FakeConn(_FULL_SCHEMA)

    @contextmanager
    def _connect(*_a: Any, **_kw: Any) -> Iterator[_FakeConn]:
        yield conn

    monkeypatch.setattr("lab.platform.messaging.psycopg.connect", _connect)
    return conn


@pytest.fixture
def missing_table_db(monkeypatch: pytest.MonkeyPatch) -> _FakeConn:
    """information_schema returns no columns -> table absent."""
    conn = _FakeConn(())

    @contextmanager
    def _connect(*_a: Any, **_kw: Any) -> Iterator[_FakeConn]:
        yield conn

    monkeypatch.setattr("lab.platform.messaging.psycopg.connect", _connect)
    return conn


def _msg(trace_id: str, *, text: str = "x") -> Message[_Demo]:
    return Message[_Demo](
        sender="a",
        recipient="b",
        stage="s",
        payload=_Demo(text=text),
        trace_id=trace_id,
    )


# --- 1. emit + trace round-trip ----------------------------------------- #


def test_emit_and_trace_round_trip() -> None:
    bus = MessageBus()
    m1 = _msg("t1")
    m2 = _msg("t1", text="y")
    bus.emit(m1)
    bus.emit(m2)
    trace = bus.trace()
    assert trace == [m1, m2]
    # trace() returns a copy — mutation does not bleed through.
    trace.clear()
    assert len(bus.trace()) == 2


def test_len_reports_emission_count() -> None:
    bus = MessageBus()
    assert len(bus) == 0
    bus.emit(_msg("t1"))
    bus.emit(_msg("t2"))
    assert len(bus) == 2


# --- 2. trace_for filters by trace_id ----------------------------------- #


def test_trace_for_filters_by_trace_id() -> None:
    bus = MessageBus()
    a1 = _msg("trace-a", text="a1")
    b1 = _msg("trace-b", text="b1")
    a2 = _msg("trace-a", text="a2")
    bus.emit(a1)
    bus.emit(b1)
    bus.emit(a2)
    assert bus.trace_for("trace-a") == [a1, a2]
    assert bus.trace_for("trace-b") == [b1]
    assert bus.trace_for("trace-c") == []


# --- 3. iterable — bus is a drop-in Sequence[Message[Any]] ------------- #


def test_bus_is_iterable_for_sequence_consumers() -> None:
    """A function that takes ``Sequence[Message[Any]]`` can be handed
    the bus directly via ``list(bus)``.
    """
    bus = MessageBus()
    m1 = _msg("t1")
    m2 = _msg("t1", text="y")
    bus.emit(m1)
    bus.emit(m2)

    def consume(seq: Sequence[Message[Any]]) -> int:
        return sum(1 for _ in seq)

    # ``list(bus)`` exercises ``__iter__`` and produces a Sequence.
    assert consume(list(bus)) == 2
    # And the iterator can be exhausted manually.
    iterated = list(iter(bus))
    assert iterated == [m1, m2]


# --- 4. persist=True + missing table fails fast at __init__ ------------ #


def test_persist_true_missing_table_raises(missing_table_db: _FakeConn) -> None:
    with pytest.raises(MessagingHealthError) as excinfo:
        MessageBus(persist=True)
    assert "message_trace" in str(excinfo.value)
    assert excinfo.value.health.table_exists is False
    assert excinfo.value.health.missing_columns


def test_persist_true_db_unreachable_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _boom(*_a: Any, **_kw: Any) -> Any:
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr("lab.platform.messaging.psycopg.connect", _boom)
    with pytest.raises(MessagingHealthError) as excinfo:
        MessageBus(persist=True)
    assert "DB unreachable" in str(excinfo.value)


def test_persist_true_schema_drift_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Table present but missing the ``payload`` column -> fail fast."""
    drifted = ("trace_id", "sender", "recipient", "stage", "created_at")
    conn = _FakeConn(drifted)

    @contextmanager
    def _connect(*_a: Any, **_kw: Any) -> Iterator[_FakeConn]:
        yield conn

    monkeypatch.setattr("lab.platform.messaging.psycopg.connect", _connect)

    with pytest.raises(MessagingHealthError) as excinfo:
        MessageBus(persist=True)
    assert "payload" in str(excinfo.value)
    assert "payload" in excinfo.value.health.missing_columns


def test_persist_true_healthy_db_succeeds_and_writes(
    healthy_db: _FakeConn,
) -> None:
    bus = MessageBus(persist=True)
    bus.emit(_msg("t1"))
    bus.emit(_msg("t1", text="y"))
    # Each emit triggers exactly one INSERT.
    assert len(healthy_db.inserted_rows) == 2


# --- 5. persist=False does NOT touch the DB ----------------------------- #


def test_persist_false_does_not_touch_db(monkeypatch: pytest.MonkeyPatch) -> None:
    """If ``persist=False``, the bus must never open a connection — not
    at __init__ (no health check) and not on emit.
    """
    calls: list[str] = []

    def _spy(*_a: Any, **_kw: Any) -> Any:
        calls.append("connect")
        raise AssertionError("psycopg.connect must not be called when persist=False")

    monkeypatch.setattr("lab.platform.messaging.psycopg.connect", _spy)

    bus = MessageBus()  # default persist=False
    bus.emit(_msg("t1"))
    bus.emit(_msg("t2"))
    assert bus.persist is False
    assert calls == []


# --- 6. check_messaging_health — direct unit coverage ------------------ #


def test_check_messaging_health_ok(healthy_db: _FakeConn) -> None:
    health = check_messaging_health()
    assert health.ok is True
    assert health.table_exists is True
    assert health.missing_columns == ()
    assert health.reason == ""


def test_check_messaging_health_table_missing(missing_table_db: _FakeConn) -> None:
    health = check_messaging_health()
    assert isinstance(health, MessagingHealth)
    assert health.ok is False
    assert health.table_exists is False
    assert "013_message_trace.sql" in health.reason


def test_check_messaging_health_accepts_explicit_conn() -> None:
    conn = _FakeConn(_FULL_SCHEMA)
    health = check_messaging_health(conn=conn)  # type: ignore[arg-type]
    assert health.ok is True
