"""Versioned council event schema (R21-R23).

Every emitter (CLI, SDK, hooks, executor adapters) publishes a
:class:`Event` onto the ``council:*`` Valkey bus and, for durable types,
mirrors it into ``council.events`` in Postgres. The schema is defined
once here and shared by all emitters; the TUI carries a schema-only copy
(per-app venv isolation, design §4).

Backward-compatibility (R23): ``schema_version`` gates breaking changes.
Subscribers ignore unknown fields (``model_config extra="allow"`` on the
payload side is handled by keeping payloads as free-form dicts), and a
``schema_version`` bump is required for any incompatible change.
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = 1

# The full set of event types (design §4 table). Emitters in Phase 1 only
# produce the ``consult.*`` pair; the rest are declared here so the schema
# is stable for the hook/SDK/executor phases and the TUI can switch on them.
EventType = Literal[
    "consult.start",
    "consult.end",
    "agent.spawn",
    "agent.stop",
    "lab.agent.start",
    "lab.agent.end",
    "lab.agent.consult",
    "executor.start",
    "executor.event",
    "executor.end",
    "executor.parse_failure",
]


def _new_event_id() -> str:
    return str(uuid.uuid4())


def _now() -> float:
    return time.time()


class Event(BaseModel):
    """A single council bus event with the correlation spine (R22).

    The ``payload`` is a free-form dict whose shape depends on ``type``
    (design §4). Keeping it loosely typed here is deliberate: it lets the
    schema version stay stable while payloads evolve, and lets subscribers
    ignore unknown fields (R23).
    """

    model_config = ConfigDict(extra="ignore")

    schema_version: int = SCHEMA_VERSION
    event_id: str = Field(default_factory=_new_event_id)
    ts: float = Field(default_factory=_now)
    type: EventType
    session_id: str | None = None
    parent_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)

    def to_json(self) -> str:
        """Serialize to the wire JSON published on the bus."""
        return self.model_dump_json()

    @classmethod
    def from_json(cls, raw: str) -> Event:
        """Round-trip a bus/ledger JSON payload back into an :class:`Event`."""
        return cls.model_validate_json(raw)


# --- typed payload helpers (documentation + construction convenience) ---
# These are not enforced on the Event (payload stays a dict) but give
# callers a validated way to build the two Phase-1 payloads.


class ConsultStartPayload(BaseModel):
    """Payload for ``consult.start`` (design §4)."""

    model_config = ConfigDict(extra="ignore")

    mode: str
    tag: str | None = None
    model_ids: list[str]
    est_tokens: int | None = None


class ConsultEndPayload(BaseModel):
    """Payload for ``consult.end`` (design §4)."""

    model_config = ConfigDict(extra="ignore")

    model_ids: list[str]
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost_usd: float | None = None
    cost_is_estimate: bool = False
    latency_ms: int | None = None
    ok: bool = True
    failed_members: list[str] = Field(default_factory=list)
