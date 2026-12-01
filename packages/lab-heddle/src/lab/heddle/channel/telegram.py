"""The first real *reach* channel — a Telegram-Bot-API transport for the Channel SDK.

Where :class:`~lab.heddle.channel.echo.EchoChannel` is an in-memory reference, this
is a **live transport**: it turns "one serving endpoint" into "an agent you can
actually talk to on Telegram". It implements the same four-member
:class:`~lab.heddle.channel.sdk.Channel` contract EchoChannel does — mapping a
Telegram ``Message`` onto the SDK's :class:`~lab.heddle.channel.sdk.NormalizedMessage`,
rendering an :class:`~lab.heddle.channel.sdk.AgentResponse` back into a
``sendMessage`` payload, and reporting presence via ``getMe`` — and adds a thin
long-polling gateway loop (:class:`TelegramGateway`) that wires it to a
:class:`~lab.heddle.channel.sdk.Router` (so every inbound message passes the
SDK's inline injection-defense + PII filters BEFORE the agent, and every reply
passes the egress filters BEFORE it leaves the box) over a
:class:`~lab.heddle.channel.sdk.BundleRunner` (a run under a DEPLOYED Bundle).

Three parts:

* :class:`TelegramClient` — a thin ``httpx`` wrapper over
  ``https://api.telegram.org/bot<token>/<method>`` (``getUpdates`` long-poll,
  ``sendMessage``, ``sendChatAction`` for typing, ``getMe`` for presence). No
  heavyweight ``python-telegram-bot`` dependency — just the declared ``httpx``.
* :class:`TelegramChannel` — the :class:`Channel` adapter (normalize / format /
  presence), bound ``Channel[TelegramMessage, TelegramSendPayload]``.
* :class:`TelegramGateway` — poll → normalize → route (filters + agent run) →
  format → send, with durable ``update_id`` offset tracking and a stoppable
  loop (:meth:`TelegramGateway.serve_forever`).

**Runtime prerequisite (live operation only).** The bot token is read from the
environment at runtime via :func:`resolve_token` (``$TELEGRAM_BOT_TOKEN``) — it is
NEVER hardcoded and NEVER required to build or test. Provide it through the ``cs``
secret helper::

    cs use TELEGRAM_BOT_TOKEN -- heddle telegram gateway --digest <bundle-digest>

If the variable is absent the gateway exits with a clear "set TELEGRAM_BOT_TOKEN"
message. Every test in this package runs against a MOCKED Telegram API (an injected
``httpx`` client over ``httpx.MockTransport``) and needs no token and no network.

DAG: ``lab.heddle`` is the top of the ADR-017 package DAG; this imports only
sideways within ``lab.heddle`` (the routing seam) and downward, and adds no new
external dependency (``httpx`` is already a ``lab-heddle`` dependency).
"""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx
from lab.heddle.channel.sdk import (
    AgentResponse,
    Attachment,
    NormalizedMessage,
    Presence,
    PresenceStatus,
    Router,
    RouteResult,
)

logger = logging.getLogger(__name__)

#: A Telegram ``Update`` object as delivered by ``getUpdates`` (raw JSON).
TelegramUpdate = Mapping[str, Any]
#: A Telegram ``Message`` object (the ``.message`` of an Update) — the channel's raw inbound.
TelegramMessage = Mapping[str, Any]
#: The ``sendMessage`` payload the channel renders a reply into.
TelegramSendPayload = dict[str, Any]

#: The default Telegram Bot API root. Overridable so a test points at a mock.
DEFAULT_API_ROOT = "https://api.telegram.org"
#: Long-poll seconds passed to ``getUpdates`` — the connection blocks up to this
#: long for an update before returning empty, so an idle bot makes ~1 request/30s.
DEFAULT_LONG_POLL_S = 30
#: The env var the bot token is read from (populated by ``cs use TELEGRAM_BOT_TOKEN``).
TOKEN_ENV = "TELEGRAM_BOT_TOKEN"  # noqa: S105 — an env-var NAME, not a secret value


# --------------------------------------------------------------------------- #
# Token resolution — runtime, never hardcoded
# --------------------------------------------------------------------------- #


class MissingTokenError(RuntimeError):
    """Raised when :func:`resolve_token` finds no ``$TELEGRAM_BOT_TOKEN``."""


class TelegramApiError(RuntimeError):
    """The Bot API returned ``ok=false`` (e.g. bad token, chat not found).

    ``error_code`` / ``description`` carry Telegram's own diagnostics; ``method``
    is the API method that failed."""

    def __init__(self, method: str, error_code: int | None, description: str) -> None:
        self.method = method
        self.error_code = error_code
        self.description = description
        super().__init__(f"telegram {method} failed ({error_code}): {description}")


def resolve_token(env: Mapping[str, str] | None = None) -> str:
    """Read the bot token from the environment at runtime; never hardcoded.

    Reads ``$TELEGRAM_BOT_TOKEN`` (supply it via ``cs use TELEGRAM_BOT_TOKEN --``).
    Raises :class:`MissingTokenError` with an actionable message when absent — the
    gateway CLI turns that into a clean non-zero exit."""
    src = os.environ if env is None else env
    token = (src.get(TOKEN_ENV) or "").strip()
    if not token:
        raise MissingTokenError(
            f"set {TOKEN_ENV}: the Telegram bot token is read from the environment at "
            f"runtime and is never hardcoded. Provide it via the cs secret helper, e.g. "
            f"`cs use {TOKEN_ENV} -- heddle telegram gateway --digest <bundle-digest>`."
        )
    return token


# --------------------------------------------------------------------------- #
# The thin httpx Bot-API client
# --------------------------------------------------------------------------- #


@dataclass
class TelegramClient:
    """A thin ``httpx`` client over the Telegram Bot API — no heavy SDK.

    Every method POSTs JSON to ``{api_root}/bot{token}/{method}`` and returns the
    unwrapped ``result`` (raising :class:`TelegramApiError` on ``ok=false``). An
    ``http`` client may be injected — the tests pass an ``httpx.Client`` over
    ``httpx.MockTransport`` so the whole path runs with zero network and no token."""

    token: str
    api_root: str = DEFAULT_API_ROOT
    long_poll_s: int = DEFAULT_LONG_POLL_S
    http: httpx.Client = field(default=None, repr=False)  # type: ignore[assignment]
    _owns_http: bool = field(default=False, repr=False)

    def __post_init__(self) -> None:
        if self.http is None:
            # Read timeout must exceed the long-poll window or getUpdates would abort.
            timeout = httpx.Timeout(self.long_poll_s + 15.0, connect=10.0)
            self.http = httpx.Client(timeout=timeout)
            self._owns_http = True

    # -- endpoint -------------------------------------------------------------- #

    def _url(self, method: str) -> str:
        return f"{self.api_root}/bot{self.token}/{method}"

    def _call(self, method: str, payload: Mapping[str, Any]) -> Any:
        resp = self.http.post(self._url(method), json=dict(payload))
        resp.raise_for_status()
        body = resp.json()
        if not body.get("ok", False):
            raise TelegramApiError(
                method, body.get("error_code"), str(body.get("description", "unknown error"))
            )
        return body.get("result")

    # -- API methods ----------------------------------------------------------- #

    def get_updates(self, *, offset: int, limit: int = 100) -> list[TelegramUpdate]:
        """Long-poll ``getUpdates`` from ``offset`` — the ingress pull."""
        result = self._call(
            "getUpdates",
            {"offset": offset, "limit": limit, "timeout": self.long_poll_s},
        )
        return list(result or [])

    def send_message(self, payload: TelegramSendPayload) -> TelegramMessage:
        """Send one ``sendMessage`` payload (the channel's formatted reply)."""
        result = self._call("sendMessage", payload)
        return result if isinstance(result, Mapping) else {}

    def send_chat_action(self, chat_id: int | str, action: str = "typing") -> None:
        """Emit a chat action (``typing``) — the presence/typing signal to the user."""
        self._call("sendChatAction", {"chat_id": chat_id, "action": action})

    def get_me(self) -> TelegramMessage:
        """``getMe`` — the identity probe backing :meth:`TelegramChannel.presence`."""
        result = self._call("getMe", {})
        return result if isinstance(result, Mapping) else {}

    def close(self) -> None:
        """Close the underlying ``httpx`` client (only if this client owns it)."""
        if self._owns_http:
            self.http.close()


# --------------------------------------------------------------------------- #
# Update / message extraction helpers
# --------------------------------------------------------------------------- #


def message_from_update(update: TelegramUpdate) -> TelegramMessage | None:
    """The user-authored message an Update carries, or ``None`` (skip it).

    Telegram multiplexes many event kinds onto one Update; the gateway only routes
    genuine incoming messages (``message`` / ``edited_message`` / ``channel_post``).
    Everything else (callback queries, poll updates, …) yields ``None`` and is
    skipped — but its ``update_id`` still advances the offset (in the gateway)."""
    for key in ("message", "edited_message", "channel_post", "edited_channel_post"):
        msg = update.get(key)
        if isinstance(msg, Mapping):
            return msg
    return None


def _sender_name(message: TelegramMessage) -> str:
    frm = message.get("from")
    if isinstance(frm, Mapping):
        username = frm.get("username")
        if username:
            return str(username)
        first = frm.get("first_name")
        if first:
            return str(first)
        fid = frm.get("id")
        if fid is not None:
            return str(fid)
    chat = message.get("chat")
    if isinstance(chat, Mapping) and chat.get("id") is not None:
        return str(chat["id"])
    return "unknown"


def _chat_id(message: TelegramMessage) -> int | str | None:
    chat = message.get("chat")
    if isinstance(chat, Mapping):
        cid = chat.get("id")
        if isinstance(cid, (int, str)):
            return cid
    return None


def _attachments(message: TelegramMessage) -> tuple[Attachment, ...]:
    """Map Telegram media onto normalized :class:`Attachment`s (no blob fetch).

    We do not resolve ``getFile`` URLs here — the ``file_id`` is preserved in
    metadata so a downstream fetch can, but the SDK filters + agent see the media's
    class + name only, which is exactly what the injection scanner inspects."""
    out: list[Attachment] = []
    photos = message.get("photo")
    if isinstance(photos, list) and photos:
        # PhotoSize list is smallest→largest; keep the largest.
        largest = photos[-1]
        if isinstance(largest, Mapping):
            out.append(
                Attachment(
                    kind="image",
                    name="photo",
                    content_type="image/jpeg",
                    size_bytes=largest.get("file_size"),
                    metadata={"file_id": largest.get("file_id", "")},
                )
            )
    doc = message.get("document")
    if isinstance(doc, Mapping):
        out.append(
            Attachment(
                kind="file",
                name=str(doc.get("file_name", "")),
                content_type=str(doc.get("mime_type", "")),
                size_bytes=doc.get("file_size"),
                metadata={"file_id": doc.get("file_id", "")},
            )
        )
    for media_key, kind in (("voice", "audio"), ("audio", "audio"), ("video", "video")):
        media = message.get(media_key)
        if isinstance(media, Mapping):
            out.append(
                Attachment(
                    kind=kind,
                    name=str(media.get("file_name", media_key)),
                    content_type=str(media.get("mime_type", "")),
                    size_bytes=media.get("file_size"),
                    metadata={"file_id": media.get("file_id", "")},
                )
            )
    return tuple(out)


# --------------------------------------------------------------------------- #
# The channel adapter
# --------------------------------------------------------------------------- #


@dataclass
class TelegramChannel:
    """A :class:`~lab.heddle.channel.sdk.Channel` over the Telegram Bot API.

    Binds ``Channel[TelegramMessage, TelegramSendPayload]`` and implements the four
    contract members exactly as :class:`~lab.heddle.channel.echo.EchoChannel` does —
    the only difference is the transport is real. :meth:`presence` probes the live
    API through ``client`` (``getMe``); the client may be ``None`` for a pure
    normalize/format use (presence then reports OFFLINE)."""

    name: str = "telegram"
    client: TelegramClient | None = None

    # -- ingress: raw Telegram Message → normalized common shape --------------- #

    def normalize_inbound(self, raw: TelegramMessage) -> NormalizedMessage:
        """Map a Telegram ``Message`` onto the SDK's common inbound shape."""
        text = str(raw.get("text") or raw.get("caption") or "")
        chat_id = _chat_id(raw)
        thread = raw.get("message_thread_id")
        message_id = raw.get("message_id")
        return NormalizedMessage(
            sender=_sender_name(raw),
            text=text,
            channel=self.name,
            channel_id="" if chat_id is None else str(chat_id),
            thread=None if thread is None else str(thread),
            attachments=_attachments(raw),
            message_id="" if message_id is None else str(message_id),
            raw=dict(raw),
            metadata={"chat_id": chat_id},
        )

    # -- egress: agent response → sendMessage payload ------------------------- #

    def format_outbound(self, response: AgentResponse) -> TelegramSendPayload:
        """Render an :class:`AgentResponse` into a Telegram ``sendMessage`` payload."""
        inbound = response.in_reply_to
        chat_id = inbound.metadata.get("chat_id") if inbound.metadata else None
        if chat_id is None:
            chat_id = inbound.channel_id
        text = response.text or ("(no reply)" if not response.blocked else response.block_reason)
        payload: TelegramSendPayload = {"chat_id": chat_id, "text": text}
        if inbound.thread:
            payload["message_thread_id"] = _as_int(inbound.thread)
        reply_mid = _as_int(inbound.message_id)
        if reply_mid is not None:
            payload["reply_parameters"] = {"message_id": reply_mid}
        payload["metadata"] = {"blocked": response.blocked}
        return payload

    # -- presence: live reachability via getMe -------------------------------- #

    def presence(self) -> Presence:
        """Report the transport's reachability by probing ``getMe`` (fail-soft)."""
        if self.client is None:
            return Presence(
                channel=self.name,
                status=PresenceStatus.OFFLINE,
                detail="no telegram client bound",
                checked_at=datetime.now(UTC),
            )
        try:
            me = self.client.get_me()
        except TelegramApiError as exc:
            # Reachable, but the API rejected us (e.g. bad token) — impaired.
            return Presence(
                channel=self.name,
                status=PresenceStatus.DEGRADED,
                detail=f"getMe rejected: {exc.description}",
                checked_at=datetime.now(UTC),
            )
        except httpx.HTTPError as exc:
            return Presence(
                channel=self.name,
                status=PresenceStatus.OFFLINE,
                detail=f"getMe unreachable: {exc}",
                checked_at=datetime.now(UTC),
            )
        username = me.get("username", "") if isinstance(me, Mapping) else ""
        return Presence(
            channel=self.name,
            status=PresenceStatus.ONLINE,
            detail=f"bot @{username}" if username else "online",
            checked_at=datetime.now(UTC),
            metadata={"bot": dict(me) if isinstance(me, Mapping) else {}},
        )


def _as_int(value: str | int | None) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- #
# The gateway loop — poll → route (filters + agent) → send
# --------------------------------------------------------------------------- #


@dataclass
class TelegramGateway:
    """Wire a :class:`TelegramChannel` to a :class:`Router` and pump messages.

    One :meth:`poll_once` cycle = long-poll ``getUpdates`` from :attr:`offset`,
    then for each update: advance the offset, extract the message, send a ``typing``
    action, drive it through ``router`` (which applies the SDK's inline
    injection-defense + PII filters, runs the agent under the deployed Bundle only
    if ingress allowed, then the egress filters), and ``sendMessage`` the formatted
    reply. :meth:`serve_forever` loops :meth:`poll_once` until a stop event is set —
    the CLI wraps that in a ``kind="service"`` labjob with signal-driven shutdown.

    ``offset`` is the Telegram acknowledgement cursor: advancing it past an update's
    ``update_id`` tells the server that update is handled and must not be re-sent —
    so it is advanced for EVERY update seen (even skipped non-message ones)."""

    channel: TelegramChannel
    client: TelegramClient
    router: Router
    offset: int = 0
    #: send a typing action before running the (possibly slow) agent.
    send_typing: bool = True

    def poll_once(self) -> list[RouteResult]:
        """One poll→route→send cycle; returns a :class:`RouteResult` per message."""
        updates = self.client.get_updates(offset=self.offset)
        results: list[RouteResult] = []
        for update in updates:
            self._advance_offset(update)
            message = message_from_update(update)
            if message is None:
                continue
            self._maybe_typing(message)
            try:
                result = self.router.route(self.channel, message)
            except Exception:  # pragma: no cover - defensive: one bad msg must not kill the loop
                logger.exception("telegram: routing failed for update %s", update.get("update_id"))
                continue
            self._send(result)
            results.append(result)
        return results

    def serve_forever(
        self,
        *,
        stop: threading.Event,
        on_poll: Callable[[int, list[RouteResult]], None] | None = None,
    ) -> int:
        """Loop :meth:`poll_once` until ``stop`` is set; return the poll count.

        Graceful: the loop checks ``stop`` between polls and returns cleanly, so a
        SIGINT/SIGTERM handler that sets ``stop`` shuts the service down without
        dropping an in-flight reply. ``on_poll`` (poll #, results) drives the
        service's progress bar."""
        polls = 0
        while not stop.is_set():
            try:
                results = self.poll_once()
            except httpx.HTTPError:
                # A transient network blip: back off briefly, then retry.
                logger.warning("telegram: getUpdates network error; retrying", exc_info=True)
                stop.wait(timeout=3.0)
                continue
            polls += 1
            if on_poll is not None:
                on_poll(polls, results)
        return polls

    # -- helpers --------------------------------------------------------------- #

    def _advance_offset(self, update: TelegramUpdate) -> None:
        uid = update.get("update_id")
        if isinstance(uid, int):
            self.offset = max(self.offset, uid + 1)

    def _maybe_typing(self, message: TelegramMessage) -> None:
        if not self.send_typing:
            return
        chat_id = _chat_id(message)
        if chat_id is None:
            return
        try:
            self.client.send_chat_action(chat_id, "typing")
        except (TelegramApiError, httpx.HTTPError):  # fail-soft: typing is cosmetic
            logger.debug("telegram: sendChatAction failed", exc_info=True)

    def _send(self, result: RouteResult) -> None:
        try:
            self.client.send_message(result.payload)
        except (TelegramApiError, httpx.HTTPError):
            logger.warning(
                "telegram: sendMessage failed for chat %s",
                result.payload.get("chat_id") if isinstance(result.payload, Mapping) else "?",
                exc_info=True,
            )


def updates_offset(updates: Iterable[TelegramUpdate], start: int = 0) -> int:
    """The next offset after ``updates`` — ``max(update_id)+1`` (or ``start``).

    A pure helper mirroring the gateway's offset rule, for callers/tests that want
    the acknowledgement cursor without pumping a full poll cycle."""
    offset = start
    for update in updates:
        uid = update.get("update_id")
        if isinstance(uid, int):
            offset = max(offset, uid + 1)
    return offset


__all__ = [
    "DEFAULT_API_ROOT",
    "DEFAULT_LONG_POLL_S",
    "TOKEN_ENV",
    "MissingTokenError",
    "TelegramApiError",
    "TelegramChannel",
    "TelegramClient",
    "TelegramGateway",
    "TelegramMessage",
    "TelegramSendPayload",
    "TelegramUpdate",
    "message_from_update",
    "resolve_token",
    "updates_offset",
]
