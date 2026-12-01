"""Schema-reading shim for the council TUI (design §4, R23).

Per the ``apps/`` venv-isolation rule the TUI does **not** depend on
``lab-council``; it re-declares the tiny slice of the event envelope it
needs. Stdlib only (no pydantic): the envelope is a flat JSON object and we
tolerate unknown fields (R23) by ignoring anything we don't read.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

SCHEMA_VERSION = 1
CHANNEL_EVENTS = "council:events"

# Event-type → colour family for the live stream (design §11 pane 1).
TYPE_STYLES: dict[str, str] = {
    "consult.start": "green",
    "consult.end": "green",
    "agent.spawn": "blue",
    "agent.stop": "blue",
    "lab.agent.start": "cyan",
    "lab.agent.end": "cyan",
    "lab.agent.consult": "green",
    "executor.start": "magenta",
    "executor.event": "magenta",
    "executor.end": "magenta",
    "executor.parse_failure": "red",
}


def style_for(event_type: str) -> str:
    """Colour for an event type; errors (``ok=false``) recolour to red at
    the call site."""
    return TYPE_STYLES.get(event_type, "white")


@dataclass
class Event:
    """A council bus envelope (design §4), parsed with stdlib only."""

    type: str
    event_id: str = ""
    ts: float = 0.0
    session_id: str | None = None
    parent_id: str | None = None
    schema_version: int = SCHEMA_VERSION
    payload: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Event | None:
        """Build from a decoded JSON dict; ``None`` if it isn't an envelope."""
        etype = data.get("type")
        if not isinstance(etype, str):
            return None
        payload = data.get("payload")
        payload = payload if isinstance(payload, dict) else {}
        ts_raw = data.get("ts", 0.0)
        try:
            ts = float(ts_raw)
        except (TypeError, ValueError):
            ts = 0.0
        return cls(
            type=etype,
            event_id=str(data.get("event_id") or ""),
            ts=ts,
            session_id=_opt_str(data.get("session_id")),
            parent_id=_opt_str(data.get("parent_id")),
            schema_version=int(data.get("schema_version") or SCHEMA_VERSION),
            payload=payload,
        )

    @classmethod
    def from_json(cls, raw: str) -> Event | None:
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            return None
        if not isinstance(data, dict):
            return None
        return cls.from_dict(data)

    @property
    def is_error(self) -> bool:
        return self.payload.get("ok") is False

    def summary(self) -> str:
        """One-line human summary for the live stream."""
        p = self.payload
        if self.type in ("agent.spawn", "agent.stop"):
            at = p.get("agent_type") or "?"
            desc = p.get("description")
            tail = f" — {desc}" if desc else ""
            return f"{at}{tail}"
        if self.type in ("consult.start", "consult.end"):
            models = ",".join(p.get("model_ids") or []) or "?"
            cost = p.get("cost_usd")
            cost_s = f" ${cost:.4f}" if isinstance(cost, int | float) else ""
            return f"{p.get('mode', '')} [{models}]{cost_s}".strip()
        if self.type.startswith("executor"):
            return str(p.get("task_summary") or p.get("summary") or p.get("adapter") or "")
        return ""


def _opt_str(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value)
    return s or None
