"""The reference channel — an in-memory echo transport that exercises the whole
Channel SDK end-to-end.

This is NOT a real transport (Slack / Telegram / Signal are the deferred reach
follow-on): it is a faithful *reference implementation* of the :class:`Channel`
contract that routes a real message through the real routing seam
(:class:`lab.heddle.channel.sdk.Router` → :func:`lab.heddle.bundle.serve.serve_bundle`)
and captures the formatted reply in an in-memory outbox — so the SDK's ingress →
agent-run → egress pipeline, its filter hooks, and presence are all demonstrated
on a self-contained path with no network.

The transport's own message types are tiny local dataclasses:

* :class:`EchoInbound` — what an "echo transport" hands the SDK inbound.
* :class:`EchoOutbound` — the wire payload the SDK renders back onto it.

:class:`EchoChannel` binds ``Channel[EchoInbound, EchoOutbound]`` and adds a
convenience :meth:`~EchoChannel.deliver` that drives one inbound message through a
supplied :class:`Router`, records the outbound payload in
:attr:`~EchoChannel.outbox`, and returns the full :class:`RouteResult`."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from lab.heddle.channel.sdk import (
    AgentResponse,
    Attachment,
    NormalizedMessage,
    Presence,
    PresenceStatus,
    Router,
    RouteResult,
)


@dataclass(frozen=True, slots=True)
class EchoInbound:
    """A raw inbound message as the echo transport delivers it.

    Deliberately shaped UNLIKE :class:`NormalizedMessage` (different field names,
    ``files`` instead of ``attachments``) so :meth:`EchoChannel.normalize_inbound`
    does real mapping work rather than a passthrough."""

    user: str
    body: str
    conversation: str = "conv-0"
    thread: str | None = None
    files: tuple[Mapping[str, Any], ...] = ()
    id: str = ""


@dataclass(frozen=True, slots=True)
class EchoOutbound:
    """The wire payload the echo channel renders an agent response into.

    ``wire`` is the human-visible line the "transport" would put on the surface;
    the structured fields are what a real client library would send."""

    to: str
    conversation: str
    text: str
    thread: str | None
    reply_to: str
    blocked: bool
    wire: str


@dataclass
class EchoChannel:
    """A reference :class:`~lab.heddle.channel.sdk.Channel` over an in-memory echo transport.

    Implements the four contract members and adds :meth:`deliver` (drive one
    inbound message through a :class:`Router` and capture the reply). Presence is
    toggleable (:attr:`connected`) so a test can assert ONLINE vs OFFLINE."""

    name: str = "echo"
    connected: bool = True
    #: every outbound payload this channel has emitted, in send order.
    outbox: list[EchoOutbound] = field(default_factory=list)

    def normalize_inbound(self, raw: EchoInbound) -> NormalizedMessage:
        """Map an :class:`EchoInbound` onto the common shape (real field mapping)."""
        attachments = tuple(
            Attachment(
                kind=str(f.get("kind", "file")),
                name=str(f.get("name", "")),
                url=str(f.get("url", "")),
                content_type=str(f.get("content_type", "")),
            )
            for f in raw.files
        )
        return NormalizedMessage(
            sender=raw.user,
            text=raw.body,
            channel=self.name,
            channel_id=raw.conversation,
            thread=raw.thread,
            attachments=attachments,
            message_id=raw.id or f"echo-{raw.conversation}",
            raw={
                "user": raw.user,
                "body": raw.body,
                "conversation": raw.conversation,
                "thread": raw.thread,
            },
        )

    def format_outbound(self, response: AgentResponse) -> EchoOutbound:
        """Render an agent response into the echo transport's wire payload."""
        inbound = response.in_reply_to
        prefix = "[blocked] " if response.blocked else ""
        return EchoOutbound(
            to=inbound.sender,
            conversation=inbound.channel_id,
            text=response.text,
            thread=inbound.thread,
            reply_to=inbound.message_id,
            blocked=response.blocked,
            wire=f"{prefix}@{inbound.sender}: {response.text}",
        )

    def presence(self) -> Presence:
        """Report the (toggleable) connection state as presence."""
        status = PresenceStatus.ONLINE if self.connected else PresenceStatus.OFFLINE
        return Presence(
            channel=self.name,
            status=status,
            detail="echo transport up" if self.connected else "echo transport down",
            checked_at=datetime.now(UTC),
        )

    def deliver(self, router: Router, raw: EchoInbound) -> RouteResult:
        """Drive one inbound message through ``router`` and capture the reply.

        The end-to-end reference path: normalize → ingress filters → agent run →
        egress filters → format, with the formatted :class:`EchoOutbound` appended
        to :attr:`outbox` (what the transport "sent"). Returns the full
        :class:`RouteResult` for inspection."""
        result = router.route(self, raw)
        self.outbox.append(result.payload)
        return result
