"""Inbox — durable, addressable messaging between sessions (subsumes push).

A message lands in Postgres (durable: the target need not be live, or even
started yet — it is delivered on the target's next SessionStart) and is
best-effort announced on the bus. If the resolved target is live and has a tmux
address, it is additionally nudged into the pane. Addressing: a session name, a
role (all sessions in that role), or broadcast.
"""

from __future__ import annotations

from dataclasses import dataclass

from lab.crew import nudge as _nudge
from lab.crew import protocol as P
from lab.crew import store
from lab.crew.bus import Bus
from lab.crew.identity import SelfIdentity
from lab.crew.store import Message

BROADCAST_TOKENS = frozenset({"all", "*", "everyone", "@all"})


@dataclass(slots=True)
class SendResult:
    message_id: int
    broadcast: bool
    to_name: str | None
    to_role: str | None
    nudged: list[str]  # names of live sessions poked in their tmux pane


def send(
    from_ident: SelfIdentity | None, target: str, body: str, *, bus: Bus | None = None
) -> SendResult:
    """Send ``body`` to ``target`` (a session name, a role, or a broadcast token).

    Role vs name is disambiguated against the live roster: an exact session-name
    match wins; otherwise if the token matches any session's role it is treated
    as a role fan-out; otherwise it is stored as a name (delivered if/when a
    session by that name registers).
    """
    bus = bus or Bus()
    from_session = from_ident.session_id if from_ident else None
    from_name = from_ident.name if from_ident else None

    broadcast = target.lower() in BROADCAST_TOKENS
    to_name: str | None = None
    to_role: str | None = None
    nudged: list[str] = []

    if not broadcast:
        sessions = store.list_sessions()
        by_name = {s.name: s for s in sessions}
        roles = {s.role for s in sessions if s.role}
        if target in by_name:
            to_name = target
        elif target in roles:
            to_role = target
        else:
            to_name = target  # not-yet-live name; delivered on their next start

    mid = store.send_message(
        from_session=from_session,
        from_name=from_name,
        to_name=to_name,
        to_role=to_role,
        broadcast=broadcast,
        body=body,
    )
    bus.emit(
        P.EV_MESSAGE,
        session_id=from_session,
        to_name=to_name,
        to_role=to_role,
        broadcast=broadcast,
    )
    store.log_event(from_session, P.EV_MESSAGE, {"to_name": to_name, "to_role": to_role})

    # Flag every live recipient so their next UserPromptSubmit hook delivers this
    # mid-session instead of sitting on it until their next start (ADR-069
    # amendment). Best-effort: a down Valkey just means they read it at start,
    # which is the pre-amendment behavior.
    for s in store.list_sessions():
        if s.status == P.STATUS_GONE or s.session_id == from_session:
            continue
        matches = broadcast or (to_name and s.name == to_name) or (to_role and s.role == to_role)
        if not matches:
            continue
        bus.flag_unread(s.session_id)
        # Live accelerator: poke a tmux-addressable pane so a session sitting at
        # an idle prompt reacts now rather than on its next turn.
        if s.tmux_session:
            label = from_name or "crew"
            if _nudge.nudge(s.tmux_session, f"[crew msg from {label}] {body}"):
                nudged.append(s.name)

    return SendResult(
        message_id=mid, broadcast=broadcast, to_name=to_name, to_role=to_role, nudged=nudged
    )


def fetch(ident: SelfIdentity, *, unread_only: bool = True) -> list[Message]:
    """Messages addressed to this session (by name, its role, or broadcast)."""
    return store.inbox_for(
        ident.name, ident.role, session_id=ident.session_id, unread_only=unread_only
    )


def mark_read(ident: SelfIdentity, messages: list[Message]) -> None:
    """Retire ``messages`` for *this* session only.

    Scoped to the reader because a broadcast has many recipients: the old global
    ``read_at`` stamp let whoever read first retire the message for everybody
    else (ADR-069 amendment).
    """
    store.mark_read([m.id for m in messages], session_id=ident.session_id)
