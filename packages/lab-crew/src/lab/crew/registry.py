"""Registry operations — register / heartbeat / status / leave.

Thin composition over ``store`` (durable) + ``bus`` (live). Used by the CLI and
the SessionStart/SessionEnd hook branches. Never raises on bus failure.

Every lifecycle transition also writes a durable ``crew_event`` row carrying a
``reason``. Before 2026-07-15 only ``message.new`` was ever logged, so when a
roster emptied there was no way to tell an ``evict`` from a reaper sweep from a
crash — the incident that motivated ADR-069's amendment left literally no trace
to read. The Valkey emit stays a *live* notification, never the record.
"""

from __future__ import annotations

from lab.crew import protocol as P
from lab.crew import store
from lab.crew.bus import Bus
from lab.crew.identity import SelfIdentity


def register(
    ident: SelfIdentity,
    *,
    status: str = P.STATUS_IDLE,
    activity: str | None = None,
    bus: Bus | None = None,
) -> None:
    """Upsert the session row, refresh the heartbeat, announce the join."""
    store.upsert_session(ident, status=status, activity=activity)
    _log(
        ident.session_id,
        P.EV_JOIN,
        {
            "name": ident.name,
            "role": ident.role,
            "reason": "register",
            "anchor": ident.meta.get("anchor_kind"),
            "pid": ident.pid,
        },
    )
    bus = bus or Bus()
    bus.heartbeat(ident.session_id)
    bus.emit(P.EV_JOIN, session_id=ident.session_id, name=ident.name, role=ident.role)


def heartbeat(session_id: str, *, bus: Bus | None = None) -> None:
    """Refresh liveness (Valkey key + Postgres last_seen)."""
    (bus or Bus()).heartbeat(session_id)
    store.touch(session_id)


def set_status(
    session_id: str, status: str, *, activity: str | None = None, bus: Bus | None = None
) -> None:
    store.set_status(session_id, status, activity)
    b = bus or Bus()
    b.heartbeat(session_id)
    b.emit(P.EV_STATUS, session_id=session_id, status=status)


def rename(session_id: str, new_name: str, *, bus: Bus | None = None) -> None:
    store.rename(session_id, new_name)
    (bus or Bus()).emit(P.EV_RENAME, session_id=session_id, name=new_name)


def leave(
    session_id: str,
    *,
    reason: str = "session-end",
    detail: dict[str, object] | None = None,
    bus: Bus | None = None,
) -> None:
    """Mark the session gone and release its claims (SessionEnd / evict / reap).

    ``reason`` lands in the durable audit row — it is what lets an operator ask
    "what removed my session?" and get an answer instead of a guess.
    """
    store.mark_gone(session_id)
    bus = bus or Bus()
    # mark_gone releases this session's claims directly in SQL, so the Valkey
    # fast-filter index would otherwise keep advertising them and gate other
    # sessions' writes against a dead owner.
    from lab.crew.claims import refresh_claim_index

    refresh_claim_index(bus=bus)
    _log(session_id, P.EV_LEAVE, {"reason": reason, **(detail or {})})
    bus.emit(P.EV_LEAVE, session_id=session_id, reason=reason)


def _log(session_id: str, kind: str, payload: dict[str, object]) -> None:
    """Durable audit row; never let logging break a lifecycle transition."""
    import contextlib

    with contextlib.suppress(Exception):
        store.log_event(session_id, kind, {k: v for k, v in payload.items() if v is not None})
