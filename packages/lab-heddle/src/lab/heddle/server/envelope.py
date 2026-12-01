"""The normalized event envelope every adapter emits (spec §4.1).

Substrate (``lab.heddle.runs``) events pass through 1:1; every other source is
adapted onto this shape. The adapter is responsible for stamping ``fidelity``
honestly (spec §3.8 — never fake liveness) and the hub stamps nothing.
"""

from __future__ import annotations

import enum
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from ulid import ULID


class Source(enum.StrEnum):
    """Where an event came from (one value per adapter)."""

    RUNS = "runs"
    LABJOBS = "labjobs"
    CREW = "crew"
    PUEUE = "pueue"
    PODMAN = "podman"
    PG = "pg"
    FILES = "files"
    DIFFUSION = "diffusion"  # gen_jobs / gen_artifacts deltas (lab-diffusion domain)
    SERVER = "server"  # hub-internal: freshness flips, index deltas


class Fidelity(enum.StrEnum):
    """Data-fidelity class carried on every event (spec §3.8)."""

    LIVE_EXACT = "live-exact"  # durable substrate fact
    LIVE_ESTIMATED = "live-estimated"  # e.g. TokenTally ~4 chars/token
    LIVE_ACTION_ONLY = "live-action-only"  # bridged body via committed action log
    POST_HOC = "post-hoc"  # persisted traces read after the fact


class Freshness(enum.StrEnum):
    """Typed liveness verdict per source (spec §3.7)."""

    LIVE = "live"
    DURABLE_ONLY = "durable-only"
    STALE = "stale"
    UNREACHABLE = "unreachable"
    UNKNOWN = "unknown"


class FreshnessReport(BaseModel):
    """One source's current liveness, shipped in the periodic status frame."""

    model_config = ConfigDict(frozen=True)

    source: str
    state: Freshness
    detail: str = ""
    #: Seconds since the source last produced/confirmed data (None = never).
    age_s: float | None = None


class HeddleEvent(BaseModel):
    """The normalized envelope (design §4.1)."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(default_factory=lambda: str(ULID()))
    source: Source
    #: Canonical entity ref: ``run:<id>``, ``job:pueue:42``, ``exp:EXP-072``,
    #: ``container:lab-pueue-42``, ``session:crew:<name>``, ``labjob:<id>``.
    entity: str
    #: Per-entity ordering where the source provides one (substrate seq etc.).
    seq: int | None = None
    #: Namespaced type: ``runs.ToolRequested``, ``labjobs.bar.update``, …
    type: str
    ts: datetime = Field(default_factory=lambda: datetime.now(tz=UTC))
    caused_by: str | None = None
    fidelity: Fidelity = Fidelity.LIVE_EXACT
    payload: dict[str, Any] = Field(default_factory=dict)


def run_entity(run_id: str) -> str:
    return f"run:{run_id}"


def topics_for(event: HeddleEvent) -> list[str]:
    """Route an event to its WebSocket topics (design §4.5).

    Every event lands on ``fleet`` (the board is the whole-lab view); entity
    topics give per-run/per-exp detail streams; infra sources land on ``infra``.
    """
    topics = ["fleet"]
    if event.entity.startswith("run:"):
        topics.append(event.entity)
    if event.entity.startswith("exp:"):
        topics.append(event.entity)
    exp = event.payload.get("exp_slug")
    if isinstance(exp, str) and exp:
        topics.append(f"exp:{exp}")
    if event.source in (Source.PODMAN, Source.PUEUE, Source.SERVER):
        topics.append("infra")
    if event.source is Source.CREW:
        topics.append("crew")
    if event.source is Source.DIFFUSION:
        topics.append("gallery")
    if event.entity.startswith("approval:") or event.type.startswith("runs.Confirmation"):
        topics.append("approvals")
    return topics
