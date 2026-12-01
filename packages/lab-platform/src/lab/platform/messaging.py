"""Typed message-bus primitives — Phase 1 B of the 2026-06-18 agent-build plan.

Lands the Pydantic `Message[T]` envelope per ADR-033. Bodies under
``packages/lab-bodies`` currently pass ad-hoc ``dict`` payloads between
composition stages; ADR-033 wants typed envelopes so the attribution
labeler and any future replay-debug tooling can recover provenance
(which body emitted which payload, which stage produced it, what the
parent message was in the trace).

This module is **scaffolding for opt-in adoption**, not a forced
migration of the 38 existing bodies. The follow-up dispatch will
migrate stage-by-stage per the ADR-033 staged plan (envelope feature-
flag, then one stage at a time).

ADR-033 names the module ``lab.core.messages`` in its sketch; we land
it at ``lab.platform.messaging`` instead, where the composition layer
that will consume it already lives (composition.py is in lab-platform,
and lab-bodies depends on lab-platform). The envelope itself is
layer-agnostic — moving it down to lab-core later is a rename, not a
redesign.

Contract:

* :class:`Message` — generic ``Message[T]`` envelope (Pydantic).
* :func:`new_trace_id` — uuid4 string; envelope ``trace_id`` factory.
* :meth:`Message.reply` — preserves ``trace_id``, sets ``parent_id``
  to ``self``'s id, swaps sender/recipient.
* :func:`persist_message` — opt-in Postgres writer for the
  ``message_trace`` table (migration 013). Soft-degrades to a no-op
  on connection failure — replay-debug is opt-in.
* :func:`load_trace` — read all envelopes for a ``trace_id`` back,
  ordered by ``created_at``. Returns raw dicts (callers re-hydrate
  into their own payload models).

The module is import-side-effect free — no DB connection happens at
import time.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Generic, Literal, TypeVar, cast

import psycopg
from psycopg.types.json import Json
from pydantic import BaseModel, ConfigDict, Field

from lab.core.settings import get_settings

logger = logging.getLogger(__name__)


T = TypeVar("T")
U = TypeVar("U")


def new_trace_id() -> str:
    """Return a fresh uuid4 hex id for a composition trace."""
    return str(uuid.uuid4())


def _now() -> datetime:
    """UTC now — split out so tests can monkeypatch."""
    return datetime.now(tz=UTC)


class Message(BaseModel, Generic[T]):  # noqa: UP046  # pydantic+PEP-695 generic ergonomics
    """Typed envelope for a composition payload (ADR-033).

    Fields:

    * ``sender`` — body or stage name that emitted the envelope.
    * ``recipient`` — body or stage name expected to receive it.
    * ``stage`` — composition stage id (e.g. ``"retriever"``,
      ``"verifier_stage"``, ``"critic"``, ``"planner"``).
    * ``payload`` — the typed payload (Pydantic model or any
      JSON-serializable value).
    * ``message_id`` — uuid4, unique per envelope. Distinct from
      ``trace_id`` so ``reply`` can chain ``parent_id`` correctly.
    * ``trace_id`` — uuid shared across all envelopes in one
      composition run. Stable under :meth:`reply`.
    * ``parent_id`` — ``message_id`` of the envelope this one is a
      reply to. ``None`` for the head of the trace.
    * ``created_at`` — UTC timestamp.
    * ``envelope_version`` — ``"v1"`` literal; bump on
      backwards-incompatible envelope changes.

    The class is generic over ``T``. Bodies declare their own payload
    types (``Message[RetrievedChunk]``, ``Message[Verdict]``, …) so the
    typechecker can verify stage I/O contracts.
    """

    model_config = ConfigDict(frozen=False, arbitrary_types_allowed=True)

    sender: str
    recipient: str
    stage: str
    payload: T
    message_id: str = Field(default_factory=new_trace_id)
    trace_id: str = Field(default_factory=new_trace_id)
    parent_id: str | None = None
    created_at: datetime = Field(default_factory=_now)
    envelope_version: Literal["v1"] = "v1"

    def reply(
        self,
        payload: U,
        *,
        sender: str | None = None,
        recipient: str | None = None,
        stage: str | None = None,
    ) -> Message[U]:
        """Build a reply envelope that preserves the trace lineage.

        Default behavior swaps ``sender`` and ``recipient`` (the
        envelope flows back the other direction) and keeps the same
        ``stage``. Both can be overridden — composition stages
        frequently advance the stage label even on a reply.

        ``trace_id`` is preserved; ``parent_id`` is set to ``self``'s
        ``message_id``; ``created_at`` is fresh; ``message_id`` is a
        new uuid4.
        """
        return Message[U](
            sender=sender if sender is not None else self.recipient,
            recipient=recipient if recipient is not None else self.sender,
            stage=stage if stage is not None else self.stage,
            payload=payload,
            trace_id=self.trace_id,
            parent_id=self.message_id,
        )


# --- Postgres persistence (opt-in, soft-degrades) ----------------------- #


def _serialize_payload(payload: Any) -> Any:
    """Return a JSON-ready representation of an arbitrary payload.

    Pydantic models are dumped via ``model_dump(mode="json")``;
    everything else is returned as-is (psycopg's ``Json`` wrapper
    handles dicts / lists / scalars).
    """
    if isinstance(payload, BaseModel):
        return payload.model_dump(mode="json")
    return payload


def persist_message(msg: Message[Any], *, conn: psycopg.Connection[Any] | None = None) -> bool:
    """Write an envelope to ``message_trace``. Opt-in, soft-degrades.

    Returns ``True`` on success, ``False`` if the DB was unreachable
    (logged at warning). Never raises on connection errors — replay
    debug is opt-in and must not break composition runs.

    Pass ``conn=`` to reuse an existing connection (test fixtures).
    """
    payload_json = _serialize_payload(msg.payload)
    sql = (
        "INSERT INTO message_trace "
        "(trace_id, parent_id, sender, recipient, stage, payload, "
        " envelope_version, created_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
    )
    params = (
        msg.trace_id,
        msg.parent_id,
        msg.sender,
        msg.recipient,
        msg.stage,
        Json(payload_json),
        msg.envelope_version,
        msg.created_at,
    )
    try:
        if conn is not None:
            with conn.cursor() as cur:
                cur.execute(sql, params)
            return True
        with psycopg.connect(get_settings().pg_dsn) as owned, owned.cursor() as cur:
            cur.execute(sql, params)
            owned.commit()
        return True
    except psycopg.OperationalError as exc:
        logger.warning("persist_message: DB unreachable, skipping (%s)", exc)
        return False


def load_trace(
    trace_id: str,
    *,
    conn: psycopg.Connection[Any] | None = None,
) -> list[dict[str, Any]]:
    """Read all envelopes for ``trace_id`` ordered by ``created_at``.

    Returns raw row dicts — callers re-hydrate payloads into their
    own Pydantic models. Soft-degrades to ``[]`` on connection error.
    """
    sql = (
        "SELECT trace_id, parent_id, sender, recipient, stage, payload, "
        "       envelope_version, created_at "
        "FROM message_trace WHERE trace_id = %s "
        "ORDER BY created_at ASC, message_id ASC"
    )
    cols = (
        "trace_id",
        "parent_id",
        "sender",
        "recipient",
        "stage",
        "payload",
        "envelope_version",
        "created_at",
    )

    def _rows(cur: psycopg.Cursor[Any]) -> list[dict[str, Any]]:
        cur.execute(sql, (trace_id,))
        return [dict(zip(cols, row, strict=True)) for row in cur.fetchall()]

    try:
        if conn is not None:
            with conn.cursor() as cur:
                return _rows(cur)
        with psycopg.connect(get_settings().pg_dsn) as owned, owned.cursor() as cur:
            return _rows(cur)
    except psycopg.OperationalError as exc:
        logger.warning("load_trace: DB unreachable, returning [] (%s)", exc)
        return []


# --- Composition-stage adapter (example) -------------------------------- #
#
# Phase 1 F STAGE_REGISTRY stages have shape ``Callable[[Any], Out]``.
# This adapter wraps such a stage so it consumes ``Message[InputT]`` and
# emits ``Message[OutputT]`` — bodies opt in by composing through
# ``wrap_stage`` instead of calling the bare stage. The legacy
# call-site shape is preserved underneath, so this is purely additive.


def wrap_stage(
    stage_fn: Any,
    *,
    sender: str,
    recipient: str,
    stage_name: str,
) -> Any:
    """Wrap a STAGE_REGISTRY stage so it speaks ``Message[T]``.

    The returned callable accepts a ``Message[Any]`` and returns a
    ``Message[Any]`` whose payload is the stage's native output. The
    reply preserves ``trace_id`` and chains ``parent_id``.

    Bodies adopt the typed envelope by replacing::

        out = stage(inp)

    with::

        msg_out = wrap_stage(stage, sender=..., recipient=...,
                             stage_name=...)(msg_in)

    Adoption is opt-in per ADR-033's staged migration plan.
    """

    def adapter(msg_in: Message[Any]) -> Message[Any]:
        out = stage_fn(msg_in.payload)
        return msg_in.reply(
            out,
            sender=sender,
            recipient=recipient,
            stage=stage_name,
        )

    return adapter


# --- Messaging health check --------------------------------------------- #


@dataclass(frozen=True)
class MessagingHealth:
    """Result of :func:`check_messaging_health`.

    * ``ok`` — True iff the ``message_trace`` table is reachable AND
      declares every column :func:`persist_message` writes.
    * ``table_exists`` — True iff ``message_trace`` is present.
    * ``missing_columns`` — columns the writer needs that the table
      does not declare (empty when schema matches).
    * ``reason`` — short human-readable explanation; empty on success.
    """

    ok: bool
    table_exists: bool
    missing_columns: tuple[str, ...]
    reason: str


_PERSIST_COLUMNS: tuple[str, ...] = (
    "trace_id",
    "parent_id",
    "sender",
    "recipient",
    "stage",
    "payload",
    "envelope_version",
    "created_at",
)


def check_messaging_health(*, conn: psycopg.Connection[Any] | None = None) -> MessagingHealth:
    """Verify migration 013 (``message_trace``) is applied — call at startup.

    Bodies that wire ``persist=True`` on a :class:`MessageBus` silently
    emit nothing when the migration is missing because
    :func:`persist_message` soft-degrades on ``OperationalError``. This
    check fails fast: bodies / CLIs that care should call it before the
    first ``MessageBus(persist=True)``.
    """
    sql = "SELECT column_name FROM information_schema.columns WHERE table_name = 'message_trace'"

    def _columns(cur: psycopg.Cursor[Any]) -> set[str]:
        cur.execute(sql)
        return {row[0] for row in cur.fetchall()}

    try:
        if conn is not None:
            with conn.cursor() as cur:
                present = _columns(cur)
        else:
            with (
                psycopg.connect(get_settings().pg_dsn) as owned,
                owned.cursor() as cur,
            ):
                present = _columns(cur)
    except psycopg.OperationalError as exc:
        return MessagingHealth(
            ok=False,
            table_exists=False,
            missing_columns=_PERSIST_COLUMNS,
            reason=f"DB unreachable: {exc}",
        )

    if not present:
        return MessagingHealth(
            ok=False,
            table_exists=False,
            missing_columns=_PERSIST_COLUMNS,
            reason=(
                "message_trace table missing — apply migration "
                "013_message_trace.sql (lab-core/src/lab/migrations/)"
            ),
        )
    missing = tuple(c for c in _PERSIST_COLUMNS if c not in present)
    if missing:
        return MessagingHealth(
            ok=False,
            table_exists=True,
            missing_columns=missing,
            reason=(f"message_trace schema drift — missing columns: {', '.join(missing)}"),
        )
    return MessagingHealth(
        ok=True,
        table_exists=True,
        missing_columns=(),
        reason="",
    )


class MessagingHealthError(RuntimeError):
    """Raised when :class:`MessageBus` is constructed with ``persist=True``
    but the ``message_trace`` table is missing or schema-drifted.

    Carries the underlying :class:`MessagingHealth` on ``.health``.
    """

    def __init__(self, health: MessagingHealth) -> None:
        super().__init__(health.reason or "messaging health check failed")
        self.health = health


# --- MessageBus collection primitive ------------------------------------ #


class MessageBus:
    """Composition aid that aggregates a typed sequence of envelopes.

    Composition bodies (e.g. ``plan_with_memory``) emit a handful of
    :class:`Message` envelopes per run and frequently want to (a) hand
    the accumulated trace to callers as a ``Sequence[Message[Any]]``
    and (b) optionally persist each envelope as it lands. Without this
    class every body re-invents the same ``list[Message[Any]]`` + filter
    loop in tests and reads.

    Not a queue: no async, no thread safety, no delivery semantics. The
    bus is a typed bucket with a couple of convenience accessors.

    Pass ``persist=True`` to also call :func:`persist_message` on every
    ``emit``. When persist is enabled, the constructor runs
    :func:`check_messaging_health` and raises
    :class:`MessagingHealthError` if the ``message_trace`` table is
    missing — fail-fast at startup beats silent soft-degrade at trace
    time.
    """

    def __init__(self, *, persist: bool = False) -> None:
        self.persist = persist
        self._messages: list[Message[Any]] = []
        if persist:
            health = check_messaging_health()
            if not health.ok:
                raise MessagingHealthError(health)

    def emit(self, msg: Message[Any]) -> None:
        """Append ``msg`` to the trace; persist when ``persist=True``."""
        self._messages.append(msg)
        if self.persist:
            persist_message(msg)

    def trace(self) -> list[Message[Any]]:
        """Return a shallow copy of every envelope emitted so far."""
        return list(self._messages)

    def trace_for(self, trace_id: str) -> list[Message[Any]]:
        """Return only the envelopes whose ``trace_id`` matches."""
        return [m for m in self._messages if m.trace_id == trace_id]

    def __iter__(self) -> Iterator[Message[Any]]:
        """Iterate over emitted envelopes in emission order."""
        return iter(self._messages)

    def __len__(self) -> int:
        return len(self._messages)


__all__ = [
    "Message",
    "MessageBus",
    "MessagingHealth",
    "MessagingHealthError",
    "check_messaging_health",
    "load_trace",
    "new_trace_id",
    "persist_message",
    "wrap_stage",
]


# Silence unused-import warning on ``cast`` in case a future
# narrower signature wants it; keeps the public surface stable.
_ = cast
