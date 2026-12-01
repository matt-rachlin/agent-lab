"""labjobs v2 completion callbacks — normalize + deliver.

A ``callback`` is an optional field on a job (one spec or a list). ``labjobsd``
delivers it **exactly once** on entry to a terminal state, recording a
``callback.delivered`` / ``callback.error`` event. Four kinds (ADR-077 §4):

- ``publish``  — publish the terminal ``job.update`` JSON to a Valkey channel.
- ``crew-msg`` — durable crew inbox message (plain SQL INSERT into
  ``crew_message``; we do NOT import ``lab.crew`` — cross-package dep order).
- ``ntfy``     — phone/desktop push via the env-configured ntfy relay.
- ``command``  — run an argv (no shell, 60 s timeout) with ``LABJOBS_JOB_ID`` /
  ``LABJOBS_STATUS`` in env; argv[0] realpath must resolve under
  ``/data/lab/code/scripts/`` or ``~/scripts/``.

The client-facing spec helpers (:class:`CrewMsg`, :class:`Ntfy`, :class:`Publish`,
:class:`Command`) are thin dataclasses that serialize to the plain-dict wire form;
:func:`normalize` accepts helpers, dicts, or a list of either and returns a
validated list of plain dicts safe to store as jsonb.
"""

from __future__ import annotations

import json
import os
import subprocess
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from lab.platform.labjobs import _protocol as P

if TYPE_CHECKING:
    from lab.platform.labjobs._store import LabJob


# argv[0] for a ``command`` callback must resolve under one of these roots.
def _allowed_command_roots() -> tuple[Path, ...]:
    from lab.core.settings import get_settings

    return (
        get_settings().code_root / "scripts",
        Path.home() / "scripts",
    )


_COMMAND_TIMEOUT_SECONDS = 60


# ── client-facing spec helpers ────────────────────────────────────────────────
@dataclass(slots=True)
class CrewMsg:
    """Deliver a durable crew inbox message to a name, role, or ``all``."""

    to: str

    def to_dict(self) -> dict[str, Any]:
        return {"kind": "crew-msg", "to": self.to}


@dataclass(slots=True)
class Ntfy:
    """Push to an ntfy topic on any terminal state."""

    topic: str

    def to_dict(self) -> dict[str, Any]:
        return {"kind": "ntfy", "topic": self.topic}


@dataclass(slots=True)
class Publish:
    """Publish the terminal ``job.update`` JSON to a Valkey channel."""

    channel: str

    def to_dict(self) -> dict[str, Any]:
        return {"kind": "publish", "channel": self.channel}


@dataclass(slots=True)
class Command:
    """Run a constrained argv (under scripts roots) on any terminal state."""

    argv: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {"kind": "command", "argv": list(self.argv)}


CallbackSpec = CrewMsg | Ntfy | Publish | Command | dict[str, Any]


# ── normalization ─────────────────────────────────────────────────────────────
def command_allowed(argv0: str) -> bool:
    """True if ``argv0`` realpath resolves under an allowed scripts root."""
    if not argv0:
        return False
    try:
        real = Path(argv0).expanduser().resolve()
    except OSError:
        return False
    for root in _allowed_command_roots():
        try:
            real.relative_to(root.resolve())
            return True
        except ValueError:
            continue
    return False


def normalize(callback: CallbackSpec | list[CallbackSpec] | None) -> list[dict[str, Any]]:
    """Validate + flatten a callback spec (or list) to plain dicts for jsonb storage.

    Raises ``ValueError`` on an unknown kind, a malformed spec, or a ``command``
    whose argv[0] escapes the allowed scripts roots. Callers at *submission* time
    treat that as a programming error (the workload never sees it); delivery time
    never re-raises into anything load-bearing.
    """
    if callback is None:
        return []
    items = callback if isinstance(callback, list) else [callback]
    out: list[dict[str, Any]] = []
    for item in items:
        spec = item.to_dict() if not isinstance(item, dict) else dict(item)
        kind = spec.get("kind")
        if kind == "publish":
            if not spec.get("channel"):
                raise ValueError("publish callback needs a 'channel'")
            out.append({"kind": "publish", "channel": str(spec["channel"])})
        elif kind == "crew-msg":
            if not spec.get("to"):
                raise ValueError("crew-msg callback needs a 'to'")
            out.append({"kind": "crew-msg", "to": str(spec["to"])})
        elif kind == "ntfy":
            if not spec.get("topic"):
                raise ValueError("ntfy callback needs a 'topic'")
            out.append({"kind": "ntfy", "topic": str(spec["topic"])})
        elif kind == "command":
            argv = spec.get("argv")
            if not isinstance(argv, list) or not argv:
                raise ValueError("command callback needs a non-empty 'argv' list")
            if not command_allowed(str(argv[0])):
                raise ValueError(
                    "command callback argv[0] must resolve under "
                    f"{[str(r) for r in _allowed_command_roots()]}: {argv[0]!r}"
                )
            out.append({"kind": "command", "argv": [str(a) for a in argv]})
        else:
            raise ValueError(f"unknown callback kind: {kind!r}")
    return out


# ── delivery (daemon side) ────────────────────────────────────────────────────
def _duration_str(job: LabJob) -> str:
    start = job.started_at or job.created_at
    end = job.finished_at
    if start is None or end is None:
        return "?"
    secs = int((end - start).total_seconds())
    if secs < 60:
        return f"{secs}s"
    if secs < 3600:
        return f"{secs // 60}m"
    return f"{secs // 3600}h{(secs % 3600) // 60}m"


def _crew_body(job: LabJob) -> str:
    return (
        f"labjobs: {job.title} → {job.status} in {_duration_str(job)} — "
        f"clear with: labjobs clear {job.job_id}"
    )


def deliver(spec: dict[str, Any], job: LabJob) -> None:
    """Deliver one callback spec for a terminal ``job``. Raises on failure.

    The daemon wraps this in try/except and records ``callback.delivered`` /
    ``callback.error`` — delivery failure must never crash the daemon loop.
    """
    kind = spec.get("kind")
    if kind == "publish":
        _deliver_publish(spec, job)
    elif kind == "crew-msg":
        _deliver_crew_msg(spec, job)
    elif kind == "ntfy":
        _deliver_ntfy(spec, job)
    elif kind == "command":
        _deliver_command(spec, job)
    else:
        raise ValueError(f"unknown callback kind: {kind!r}")


def _deliver_publish(spec: dict[str, Any], job: LabJob) -> None:
    from lab.platform.labjobs._live import Live

    live = Live()
    if not live.enabled:
        raise RuntimeError("publish callback: Valkey unavailable")
    live.publish(
        str(spec["channel"]),
        {
            "type": P.EVT_JOB_UPDATE,
            "job_id": job.job_id,
            "status": job.status,
            "title": job.title,
            "error": job.error,
        },
    )


def _deliver_crew_msg(spec: dict[str, Any], job: LabJob) -> None:
    # Plain SQL INSERT into crew_message — do NOT import lab.crew (dep order).
    from lab.core.pg_pool import pg_connection

    to = str(spec["to"])
    broadcast = to == "all"
    to_name = None if broadcast else to
    with pg_connection() as conn:
        conn.execute(
            "INSERT INTO crew_message (from_session, from_name, to_name, to_role, "
            "broadcast, body) VALUES (%s,%s,%s,%s,%s,%s)",
            (None, "labjobs", to_name, None, broadcast, _crew_body(job)),
        )
        conn.commit()


def _deliver_ntfy(spec: dict[str, Any], job: LabJob) -> None:
    # Env-configured relay (best-effort push, as the v1 mirror did for orphans).
    base = os.environ.get("LABJOBS_NTFY_URL", "https://ntfy.sh").rstrip("/")
    topic = str(spec["topic"])
    token = os.environ.get("LABJOBS_NTFY_TOKEN")
    body = _crew_body(job).encode("utf-8")
    req = urllib.request.Request(f"{base}/{topic}", data=body, method="POST")  # noqa: S310
    req.add_header("Title", f"lab: {job.status}")
    req.add_header("Priority", "high" if job.status == P.STATUS_FAILED else "default")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310
        if resp.status >= 400:
            raise RuntimeError(f"ntfy returned {resp.status}")


def _deliver_command(spec: dict[str, Any], job: LabJob) -> None:
    argv = [str(a) for a in spec["argv"]]
    if not command_allowed(argv[0]):
        raise ValueError(f"command argv[0] escapes allowed roots: {argv[0]!r}")
    env = dict(os.environ)
    env["LABJOBS_JOB_ID"] = job.job_id
    env["LABJOBS_STATUS"] = job.status
    subprocess.run(
        argv,
        env=env,
        timeout=_COMMAND_TIMEOUT_SECONDS,
        check=True,
        capture_output=True,
    )


def payload_for_publish(job: LabJob) -> str:
    """The JSON a ``publish`` waiter receives (also used by the CLI ``wait`` verb)."""
    return json.dumps(
        {
            "type": P.EVT_JOB_UPDATE,
            "job_id": job.job_id,
            "status": job.status,
            "title": job.title,
            "error": job.error,
            "finished_at": job.finished_at.isoformat()
            if isinstance(job.finished_at, datetime)
            else None,
        },
        default=str,
    )
