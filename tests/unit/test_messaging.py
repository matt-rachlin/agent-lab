"""Tests for ``lab.platform.messaging`` — typed ``Message[T]`` envelope.

Phase 1 B of the 2026-06-18 agent-build plan (ADR-033). Covers:

1. Envelope construction + JSON round-trip.
2. ``new_trace_id`` shape + uniqueness.
3. ``Message.reply`` preserves ``trace_id`` and chains ``parent_id``.
4. ``persist_message`` + ``load_trace`` round-trip against a fake
   psycopg connection.
5. ``persist_message`` soft-degrades to ``False`` (no raise) when
   the connection layer reports ``OperationalError``.
6. ``wrap_stage`` adapts a STAGE_REGISTRY stage to speak envelopes.

Pure in-process; no DB, no LLM, no network.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
import pytest
from pydantic import BaseModel

from lab.platform.messaging import (
    Message,
    load_trace,
    new_trace_id,
    persist_message,
    wrap_stage,
)

# --- Payload model used across tests ------------------------------------ #


class _Demo(BaseModel):
    """Tiny demo payload — exercises model serialization."""

    text: str
    score: float


# --- Fake psycopg --------------------------------------------------------- #


class _FakeCursor:
    def __init__(self, conn: _FakeConn) -> None:
        self._conn = conn
        self._result: list[tuple[Any, ...]] = []

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...]) -> None:
        sql_norm = " ".join(sql.split())
        if sql_norm.startswith("INSERT INTO message_trace"):
            (
                trace_id,
                parent_id,
                sender,
                recipient,
                stage,
                payload,
                env_version,
                created_at,
            ) = params
            self._conn.rows.append(
                {
                    "trace_id": trace_id,
                    "parent_id": parent_id,
                    "sender": sender,
                    "recipient": recipient,
                    "stage": stage,
                    # Json wrapper exposes ``.obj`` in real psycopg; for the
                    # fake we just capture whatever the caller handed us
                    # (the wrapper or the raw object).
                    "payload": getattr(payload, "obj", payload),
                    "envelope_version": env_version,
                    "created_at": created_at,
                }
            )
            return
        if sql_norm.startswith("SELECT trace_id, parent_id, sender,"):
            (trace_id,) = params
            self._result = [
                (
                    r["trace_id"],
                    r["parent_id"],
                    r["sender"],
                    r["recipient"],
                    r["stage"],
                    r["payload"],
                    r["envelope_version"],
                    r["created_at"],
                )
                for r in self._conn.rows
                if r["trace_id"] == trace_id
            ]
            return
        raise AssertionError(f"unexpected SQL: {sql_norm}")

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._result)


class _FakeConn:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []
        self.committed = False

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self)

    def commit(self) -> None:
        self.committed = True

    def __enter__(self) -> _FakeConn:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


@pytest.fixture
def fake_conn(monkeypatch: pytest.MonkeyPatch) -> _FakeConn:
    conn = _FakeConn()

    @contextmanager
    def _connect(*_a: Any, **_kw: Any) -> Iterator[_FakeConn]:
        yield conn

    monkeypatch.setattr("lab.platform.messaging.psycopg.connect", _connect)
    return conn


# --- 1. Envelope construction + JSON round-trip ------------------------- #


def test_envelope_construction_defaults() -> None:
    msg = Message[_Demo](
        sender="alice",
        recipient="bob",
        stage="retriever",
        payload=_Demo(text="hi", score=0.5),
    )
    assert msg.sender == "alice"
    assert msg.recipient == "bob"
    assert msg.stage == "retriever"
    assert msg.payload.text == "hi"
    assert msg.envelope_version == "v1"
    # trace_id + message_id are uuid4 hex
    uuid.UUID(msg.trace_id)
    uuid.UUID(msg.message_id)
    assert msg.parent_id is None


def test_envelope_json_round_trip() -> None:
    original = Message[_Demo](
        sender="alice",
        recipient="bob",
        stage="critic",
        payload=_Demo(text="ok", score=0.9),
    )
    raw = original.model_dump_json()
    # Survives a full str -> dict -> str cycle, and the payload type
    # is preserved when we re-validate with the same generic.
    parsed = json.loads(raw)
    assert parsed["stage"] == "critic"
    assert parsed["payload"] == {"text": "ok", "score": 0.9}
    assert parsed["envelope_version"] == "v1"
    rehydrated = Message[_Demo].model_validate_json(raw)
    assert rehydrated.payload == original.payload
    assert rehydrated.trace_id == original.trace_id


# --- 2. new_trace_id ----------------------------------------------------- #


def test_new_trace_id_is_unique_uuid() -> None:
    a, b = new_trace_id(), new_trace_id()
    assert a != b
    uuid.UUID(a)
    uuid.UUID(b)


# --- 3. reply() preserves trace_id, chains parent_id -------------------- #


def test_reply_preserves_trace_id_and_swaps_endpoints() -> None:
    m1 = Message[_Demo](
        sender="alice",
        recipient="bob",
        stage="retriever",
        payload=_Demo(text="q", score=0.0),
    )
    m2 = m1.reply(_Demo(text="r", score=1.0))
    assert m2.trace_id == m1.trace_id
    assert m2.parent_id == m1.message_id
    assert m2.sender == "bob"
    assert m2.recipient == "alice"
    assert m2.stage == "retriever"
    assert m2.payload.text == "r"
    # New message id != original
    assert m2.message_id != m1.message_id


def test_reply_overrides() -> None:
    m1 = Message[_Demo](
        sender="alice",
        recipient="bob",
        stage="retriever",
        payload=_Demo(text="q", score=0.0),
    )
    m2 = m1.reply(
        _Demo(text="r", score=1.0),
        sender="carol",
        recipient="dave",
        stage="critic",
    )
    assert m2.sender == "carol"
    assert m2.recipient == "dave"
    assert m2.stage == "critic"
    assert m2.trace_id == m1.trace_id  # still preserved


def test_reply_chains_through_three_hops() -> None:
    m1 = Message[_Demo](
        sender="a",
        recipient="b",
        stage="s",
        payload=_Demo(text="1", score=0.1),
    )
    m2 = m1.reply(_Demo(text="2", score=0.2))
    m3 = m2.reply(_Demo(text="3", score=0.3))
    assert m1.trace_id == m2.trace_id == m3.trace_id
    assert m2.parent_id == m1.message_id
    assert m3.parent_id == m2.message_id


# --- 4. persist + load round-trip --------------------------------------- #


def test_persist_and_load_trace_round_trip(fake_conn: _FakeConn) -> None:
    m1 = Message[_Demo](
        sender="alice",
        recipient="bob",
        stage="retriever",
        payload=_Demo(text="one", score=0.1),
    )
    m2 = m1.reply(_Demo(text="two", score=0.2))
    assert persist_message(m1) is True
    assert persist_message(m2) is True
    assert len(fake_conn.rows) == 2

    loaded = load_trace(m1.trace_id)
    assert len(loaded) == 2
    assert loaded[0]["sender"] == "alice"
    assert loaded[0]["payload"] == {"text": "one", "score": 0.1}
    assert loaded[1]["parent_id"] == m1.message_id
    assert loaded[1]["payload"] == {"text": "two", "score": 0.2}
    assert all(r["envelope_version"] == "v1" for r in loaded)


def test_persist_non_pydantic_payload(fake_conn: _FakeConn) -> None:
    """Raw dict payloads work — bodies migrating incrementally."""
    msg = Message[dict[str, Any]](
        sender="a",
        recipient="b",
        stage="s",
        payload={"k": "v", "n": 7},
    )
    assert persist_message(msg) is True
    assert fake_conn.rows[0]["payload"] == {"k": "v", "n": 7}


# --- 5. soft-degrade on DB unreachable ---------------------------------- #


def test_persist_message_soft_degrades(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*_a: Any, **_kw: Any) -> Any:
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr("lab.platform.messaging.psycopg.connect", _boom)
    msg = Message[_Demo](
        sender="a",
        recipient="b",
        stage="s",
        payload=_Demo(text="x", score=0.0),
    )
    # Returns False, does NOT raise.
    assert persist_message(msg) is False


def test_load_trace_soft_degrades(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*_a: Any, **_kw: Any) -> Any:
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr("lab.platform.messaging.psycopg.connect", _boom)
    assert load_trace("does-not-matter") == []


# --- 6. wrap_stage composition-adapter example -------------------------- #


def test_wrap_stage_adapts_a_stage_to_envelope() -> None:
    """A STAGE_REGISTRY stage wrapped in `wrap_stage` consumes
    ``Message[T]`` and produces ``Message[U]`` with chained lineage.
    """

    # Bare stage: classic STAGE_REGISTRY shape (Callable[[Any], Any]).
    def upper_stage(payload: _Demo) -> _Demo:
        return _Demo(text=payload.text.upper(), score=payload.score)

    adapter = wrap_stage(
        upper_stage,
        sender="critic",
        recipient="planner",
        stage_name="critic",
    )

    msg_in = Message[_Demo](
        sender="planner",
        recipient="critic",
        stage="critic",
        payload=_Demo(text="hello", score=0.5),
    )
    msg_out = adapter(msg_in)

    assert msg_out.payload.text == "HELLO"
    assert msg_out.trace_id == msg_in.trace_id
    assert msg_out.parent_id == msg_in.message_id
    assert msg_out.sender == "critic"
    assert msg_out.recipient == "planner"
    assert msg_out.stage == "critic"
