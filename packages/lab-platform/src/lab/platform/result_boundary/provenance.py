"""The provenance log — "exactly what left" (spec §6).

Every ``cross()`` appends one :class:`ProvenanceRecord` to an append-only log.
The record is the auditable claim stronger than "the cloud saw nothing": the
complete, field-by-field list of what crossed for a run — **keys and token ids
only, never values**.

Extension seam for **WS1-M5** (NOT in scope here): the spec reuses Loom's
event-sourced backbone (ADR-062 ``events``) with a ``boundary.crossing`` event
type. That wiring is WS1-M5. This module ships the interface (:class:`ProvenanceSink`)
plus two local sinks — an in-memory default and a JSONL file sink — so the
boundary is fully functional and testable now, and a ``LoomProvenanceSink`` drops
in later without touching :mod:`lab.platform.result_boundary.boundary`.
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

# Whether a crossing's payload actually left (``crossed``) or was held (§6/§8).
Decision = Literal["crossed", "held"]


class ProvenanceRecord(BaseModel):
    """One append-only crossing record (§6). Keys + token ids only, never values."""

    model_config = ConfigDict(frozen=True)

    crossing_id: str = Field(..., min_length=1)
    run_id: str = Field(..., min_length=1)
    ts: str = Field(..., description="ISO-8601 UTC timestamp.")
    agent: str = Field(..., min_length=1)
    schema_id: str = Field(..., min_length=1)
    field_names: list[str] = Field(default_factory=list, description="Field KEYS only.")
    token_ids: list[str] = Field(default_factory=list, description="Token IDS only, never values.")
    content_hash: str = Field(..., description="sha256 hex of the serialized Crossing.")
    redaction_summary: dict[str, int] = Field(
        default_factory=dict, description="Count of redacted entities by type."
    )
    decision: Decision
    reason: str = ""


def utc_now_iso() -> str:
    """Current UTC time as an ISO-8601 string (the ``ts`` field format)."""
    return datetime.now(UTC).isoformat()


class ProvenanceSink(ABC):
    """The append-only persistence seam. WS1-M5 adds a Loom-backed sink."""

    @abstractmethod
    def append(self, record: ProvenanceRecord) -> None:
        """Append one record. Implementations MUST NOT mutate/delete prior records."""


@runtime_checkable
class QueryableSink(Protocol):
    """A sink that can enumerate its records (local sinks; a remote/write-only
    Loom sink need not implement this — hence the separate capability)."""

    def records(self) -> tuple[ProvenanceRecord, ...]: ...


class InMemoryProvenanceSink(ProvenanceSink):
    """Default in-memory append-only sink. Queryable for tests + local audit."""

    def __init__(self) -> None:
        self._records: list[ProvenanceRecord] = []

    def append(self, record: ProvenanceRecord) -> None:
        self._records.append(record)

    def records(self) -> tuple[ProvenanceRecord, ...]:
        return tuple(self._records)


class JsonlProvenanceSink(ProvenanceSink):
    """Append records as JSON lines to a local file (one record per line)."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, record: ProvenanceRecord) -> None:
        with self._path.open("a", encoding="utf-8") as fh:
            fh.write(record.model_dump_json() + "\n")

    def records(self) -> tuple[ProvenanceRecord, ...]:
        if not self._path.exists():
            return ()
        out: list[ProvenanceRecord] = []
        for line in self._path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                out.append(ProvenanceRecord.model_validate(json.loads(line)))
        return tuple(out)


class ProvenanceLog:
    """The append-only crossing log (§6). Wraps a :class:`ProvenanceSink`."""

    def __init__(self, sink: ProvenanceSink | None = None) -> None:
        self._sink: ProvenanceSink = sink if sink is not None else InMemoryProvenanceSink()

    def record(self, record: ProvenanceRecord) -> None:
        """Append one crossing record (append-only)."""
        self._sink.append(record)

    def records(self) -> tuple[ProvenanceRecord, ...]:
        """Return all records, if the underlying sink supports querying."""
        if isinstance(self._sink, QueryableSink):
            return self._sink.records()
        raise NotImplementedError(
            f"{type(self._sink).__name__} is write-only; cannot query records"
        )


__all__ = [
    "Decision",
    "InMemoryProvenanceSink",
    "JsonlProvenanceSink",
    "ProvenanceLog",
    "ProvenanceRecord",
    "ProvenanceSink",
    "QueryableSink",
    "utc_now_iso",
]
