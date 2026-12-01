"""Channel SDK — the contract a chat transport implements to plug a *deployed*
agent into a messaging surface (Wave-2 SDK substrate).

A **Bundle** (:mod:`lab.heddle.bundle`) certifies *what to deploy*; the
Bundle-aware serving path (:func:`lab.heddle.bundle.serve.serve_bundle`) drives a
*run* under it; an **interaction** (:mod:`lab.heddle.runs.interaction`) is one
request→response cycle of that run. This module supplies the *last mile*: the
one-file adapter a real chat transport (Slack / Telegram / Signal / an in-house
web widget — those real transports are the deferred follow-on) implements to hand
a user's message to a deployed agent and render the agent's reply back onto the
wire. It is deliberately transport-agnostic — the SDK owns the *shape* and the
*pipeline*, a transport owns the *bytes*.

Four parts:

* **the normalized message** (:class:`NormalizedMessage`, aliased
  :data:`InboundMessage`) — the common shape every transport's inbound message is
  mapped onto (sender, text, attachments, channel-id, thread), so everything
  downstream (the agent run, the security filters, the trace) is written once
  against one shape rather than once per transport.
* **the channel contract** (:class:`Channel`) — the three-method adapter a
  transport implements: :meth:`~Channel.normalize_inbound` (raw → normalized),
  :meth:`~Channel.format_outbound` (agent response → transport payload), and
  :meth:`~Channel.presence`.
* **the routing seam** (:class:`Router`) — the ingress→agent-run→egress pipeline
  that carries a normalized message into a Bundle-backed run
  (:class:`AgentRunner`, default :class:`BundleRunner` over ``serve_bundle``) and
  returns the formatted reply. It has **explicit hook points** for INGRESS and
  EGRESS filtering.
* **the filter hooks** (:class:`IngressFilter` / :class:`EgressFilter`) — the real
  insertion points the later security projects plug into. Prompt-injection-defense
  registers an *ingress* filter that can **block** a poisoned message before it
  ever reaches the agent; PII-redaction registers an *ingress* filter that
  **transforms** the text (redact) and/or an *egress* filter that redacts the
  reply before it leaves. A blocked ingress short-circuits the agent entirely —
  no run happens — and returns a policy refusal, exactly the fail-closed behaviour
  a defense layer needs.

DAG: ``lab.heddle`` is the top of the ADR-017 package DAG, so this imports only
sideways within ``lab.heddle`` (the serving path + run model) and downward — never
up. It adds no new external dependency.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from lab.heddle.bundle.registry import BundleRegistry
from lab.heddle.bundle.serve import serve_bundle
from lab.heddle.runs.store import RunState, RunStatus
from lab.heddle.runs.worker import RunSink
from ulid import ULID

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# The normalized message — the common inbound shape
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class Attachment:
    """One inbound attachment, normalized across transports.

    A transport maps its own attachment representation (a Slack file object, a
    Telegram photo, a data URL) onto this: ``kind`` is a coarse class
    (``"image"`` / ``"file"`` / ``"audio"`` / …), ``url`` a fetch handle when the
    transport hosts the blob, and ``data`` the inline bytes when it delivered
    them. Both may be empty — the filters and the agent decide what to do with an
    attachment they cannot fetch."""

    kind: str = "file"
    name: str = ""
    url: str = ""
    content_type: str = ""
    size_bytes: int | None = None
    data: bytes | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class NormalizedMessage:
    """The common shape every transport's inbound message is mapped onto.

    This is the ONE shape the agent run, the security filters, and the trace are
    written against — a transport's :meth:`Channel.normalize_inbound` is the only
    place a transport-specific representation appears. Frozen so a filter can only
    produce a *new* message (via :meth:`with_text` / :func:`dataclasses.replace`),
    never mutate one in flight — the transform is always explicit and auditable.

    ``raw`` retains the transport's original payload verbatim so a filter or the
    agent can consult transport-specific fields the normalization dropped; it is
    never sent onward."""

    sender: str
    text: str
    channel: str
    channel_id: str = ""
    thread: str | None = None
    attachments: tuple[Attachment, ...] = ()
    message_id: str = ""
    received_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    raw: Mapping[str, Any] = field(default_factory=dict)
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def with_text(self, text: str) -> NormalizedMessage:
        """A copy with ``text`` replaced — the redaction primitive for filters."""
        return replace(self, text=text)


#: The interface name for the normalized *inbound* message — an alias of
#: :class:`NormalizedMessage` so :meth:`Channel.normalize_inbound`'s signature
#: reads ``raw -> InboundMessage`` while the canonical shape has one definition.
InboundMessage = NormalizedMessage


# --------------------------------------------------------------------------- #
# The agent response — the normalized outbound shape, pre-format
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class AgentResponse:
    """The agent's reply in a common shape, BEFORE a transport formats it.

    Produced by the routing seam from a served run's :class:`RunState` (or, on a
    blocked ingress, synthesized as a policy refusal). A transport's
    :meth:`Channel.format_outbound` turns this into its own wire payload. Frozen;
    an egress filter produces a new response (:meth:`with_text` / :meth:`as_blocked`)
    rather than mutating this one.

    ``blocked`` records that a security filter refused this message (ingress
    short-circuit, or an egress block) — the reply carries a policy message and
    ``ran_agent`` on the :class:`RouteResult` will be ``False`` for an ingress
    block. ``in_reply_to`` threads the reply back onto the originating message."""

    text: str
    in_reply_to: NormalizedMessage
    run_id: str = ""
    status: str = ""
    asb_digest: str | None = None
    blocked: bool = False
    block_reason: str = ""
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def from_run_state(
        cls,
        state: RunState,
        *,
        in_reply_to: NormalizedMessage,
        asb_digest: str | None = None,
    ) -> AgentResponse:
        """Build a response from a served run's projection.

        The reply text is the run's final result (the terminal assistant turn);
        when the run produced no result (e.g. it errored before a final message)
        it falls back to the last assistant message, else the error."""
        text = state.result
        if not text:
            assistant = [m for m in state.messages if m.get("role") == "assistant"]
            if assistant:
                text = assistant[-1].get("text", "")
            elif state.error:
                text = state.error
        return cls(
            text=text,
            in_reply_to=in_reply_to,
            run_id=state.run_id,
            status=state.status.value,
            asb_digest=asb_digest,
        )

    def with_text(self, text: str) -> AgentResponse:
        """A copy with ``text`` replaced — the egress redaction primitive."""
        return replace(self, text=text)

    def as_blocked(self, reason: str, *, text: str | None = None) -> AgentResponse:
        """A copy marked blocked, carrying an optional replacement ``text``."""
        return replace(
            self,
            blocked=True,
            block_reason=reason,
            text=text if text is not None else self.text,
        )


# --------------------------------------------------------------------------- #
# Presence
# --------------------------------------------------------------------------- #


class PresenceStatus(StrEnum):
    """Coarse liveness of a channel's transport connection."""

    ONLINE = "online"
    DEGRADED = "degraded"
    OFFLINE = "offline"


@dataclass(frozen=True, slots=True)
class Presence:
    """A channel's reported presence — is the transport reachable + serving.

    Returned by :meth:`Channel.presence`. A registry/health surface polls it to
    decide whether to route to a channel at all; a ``DEGRADED`` channel is
    reachable but impaired (rate-limited, partial outage)."""

    channel: str
    status: PresenceStatus = PresenceStatus.OFFLINE
    detail: str = ""
    checked_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @property
    def online(self) -> bool:
        return self.status is PresenceStatus.ONLINE


# --------------------------------------------------------------------------- #
# The channel contract
# --------------------------------------------------------------------------- #


@runtime_checkable
class Channel[RawT, OutT](Protocol):
    """The one-file adapter a chat transport implements.

    Generic in the transport's raw inbound type ``RawT`` and its outbound wire
    type ``OutT``. A concrete channel binds both (the reference
    :class:`~lab.heddle.channel.echo.EchoChannel` binds
    ``Channel[EchoInbound, EchoOutbound]``). Structural (a ``Protocol``): any
    object with these four members satisfies it — no base class to inherit."""

    @property
    def name(self) -> str:
        """The channel's stable id (``"echo"`` / ``"slack"`` / …)."""
        ...

    def normalize_inbound(self, raw: RawT) -> NormalizedMessage:
        """Map a transport's raw inbound message onto the common shape."""
        ...

    def format_outbound(self, response: AgentResponse) -> OutT:
        """Render the agent's response into the transport's wire payload."""
        ...

    def presence(self) -> Presence:
        """Report whether the transport is reachable + serving."""
        ...


# --------------------------------------------------------------------------- #
# The filter hooks — the security-project insertion points
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class FilterOutcome[T]:
    """The result of running one ingress/egress filter over a value.

    A filter either **allows** (optionally returning a *transformed* value — the
    redaction case) or **blocks** (the value stops here; ``reason`` explains it).
    ``value`` always carries the value to carry forward (for a block, the
    replacement/refusal value). Use the classmethods rather than the constructor.

    A filter may also return the bare value directly (an allow-with-transform
    shorthand); the router coerces it (:func:`_coerce`)."""

    value: T
    blocked: bool = False
    reason: str = ""
    filter_name: str = ""

    @classmethod
    def allow(cls, value: T, *, filter_name: str = "") -> FilterOutcome[T]:
        """Let ``value`` (possibly transformed) continue down the pipeline."""
        return cls(value=value, blocked=False, filter_name=filter_name)

    @classmethod
    def block(cls, value: T, reason: str, *, filter_name: str = "") -> FilterOutcome[T]:
        """Stop the pipeline here; ``value`` is the refusal/replacement to carry."""
        return cls(value=value, blocked=True, reason=reason, filter_name=filter_name)


#: What an ingress/egress filter may return: an explicit :class:`FilterOutcome`,
#: or the bare (possibly transformed) value as an allow shorthand.
IngressResult = FilterOutcome[NormalizedMessage] | NormalizedMessage
EgressResult = FilterOutcome[AgentResponse] | AgentResponse


@runtime_checkable
class IngressFilter(Protocol):
    """A filter run on the normalized message BEFORE it reaches the agent.

    This is the prompt-injection-defense / PII-redaction-on-input hook: it may
    pass the message through, return a transformed copy (redact), or **block** it
    (a poisoned message never reaches the agent — the run is short-circuited).
    ``name`` labels it in the :class:`RouteResult` trace."""

    name: str

    def __call__(self, message: NormalizedMessage) -> IngressResult: ...


@runtime_checkable
class EgressFilter(Protocol):
    """A filter run on the agent's response BEFORE the transport formats it.

    The PII-redaction-on-output / policy hook: pass through, transform (redact the
    reply), or **block** (replace the reply with a policy message before it leaves
    the box)."""

    name: str

    def __call__(self, response: AgentResponse) -> EgressResult: ...


def _coerce[T](result: FilterOutcome[T] | T, *, fallback_name: str) -> FilterOutcome[T]:
    """Normalize a filter's return (bare value or :class:`FilterOutcome`) to an outcome."""
    if isinstance(result, FilterOutcome):
        if not result.filter_name:
            return replace(result, filter_name=fallback_name)
        return result
    return FilterOutcome.allow(result, filter_name=fallback_name)


# --------------------------------------------------------------------------- #
# The agent-run seam
# --------------------------------------------------------------------------- #


@runtime_checkable
class AgentRunner(Protocol):
    """The seam the router carries a normalized message *into* — one agent run.

    The default is :class:`BundleRunner` (a real ``serve_bundle`` run under a
    deployed Bundle). A test/stand-in runner is any callable of the same shape,
    so the pipeline can be exercised without a Postgres-backed registry."""

    def __call__(self, message: NormalizedMessage) -> AgentResponse: ...


@dataclass
class BundleRunner:
    """Route a normalized message into a run under a DEPLOYED Bundle.

    The concrete agent-run seam: it maps the message's ``text`` onto
    :func:`lab.heddle.bundle.serve.serve_bundle`'s ``input``, drives a run under
    ``digest`` (resolved in ``registry``, a fresh Postgres-backed
    :class:`BundleRegistry` when not supplied), and folds the returned
    :class:`RunState` into an :class:`AgentResponse` stamped with the deployed
    ``digest``. ``serve_bundle`` re-verifies the record at serve time and refuses a
    non-deployed / tampered / surface-reduced Bundle — those refusals propagate.

    ``store_factory`` supplies a fresh event sink per message (default: a
    Postgres :class:`~lab.heddle.runs.store.EventStore` inside ``serve_bundle``);
    an offline caller passes ``lambda: ListSink()``. ``stub=True`` runs the worker
    route offline with the scripted ``StubLLM``. ``serve_kwargs`` forwards any
    remaining ``serve_bundle`` option (``body_job``, ``require_state``,
    ``unattended_confirm``, …)."""

    digest: str
    registry: BundleRegistry | None = None
    store_factory: Callable[[], RunSink] | None = None
    stub: bool = False
    serve_kwargs: Mapping[str, Any] = field(default_factory=dict)

    def __call__(self, message: NormalizedMessage) -> AgentResponse:
        store = self.store_factory() if self.store_factory is not None else None
        state = serve_bundle(
            self.digest,
            message.text,
            registry=self.registry,
            store=store,
            stub=self.stub,
            **dict(self.serve_kwargs),
        )
        return AgentResponse.from_run_state(state, in_reply_to=message, asb_digest=self.digest)


@dataclass
class CallableRunner:
    """A faithful stand-in runner wrapping a plain ``(text) -> reply`` function.

    For exercising the routing seam (and the filter hooks) without building a
    deployed Bundle — the message's ``text`` goes in, the returned string becomes
    the reply. NOT a production path: the production seam is :class:`BundleRunner`
    over ``serve_bundle``."""

    fn: Callable[[str], str]
    run_id: str = ""

    def __call__(self, message: NormalizedMessage) -> AgentResponse:
        return AgentResponse(
            text=self.fn(message.text),
            in_reply_to=message,
            run_id=self.run_id or f"call-{ULID()}",
            status=RunStatus.FINISHED.value,
        )


# --------------------------------------------------------------------------- #
# The routing seam — ingress → agent-run → egress
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class FilterRun:
    """One filter's effect on a message/response — the auditable pipeline trace."""

    filter_name: str
    stage: str  # "ingress" | "egress"
    blocked: bool
    transformed: bool
    reason: str = ""


@dataclass(frozen=True, slots=True)
class RouteResult:
    """The outcome of routing one raw inbound message end-to-end.

    Carries the normalized inbound, the (post-egress) agent response, the
    transport payload the channel produced, and the ordered per-filter trace for
    both stages. ``ran_agent`` is ``False`` when an ingress filter blocked (the
    agent was never invoked); ``blocked`` is set by an ingress OR egress block."""

    channel: str
    inbound: NormalizedMessage
    response: AgentResponse
    payload: Any
    ran_agent: bool
    blocked: bool
    block_reason: str
    ingress_trace: tuple[FilterRun, ...]
    egress_trace: tuple[FilterRun, ...]


#: The refusal text a blocked ingress returns when a filter names no replacement.
DEFAULT_BLOCK_TEXT = "This message was blocked by a channel policy filter."


@dataclass
class Router:
    """The ingress→agent-run→egress pipeline — the SDK's routing seam.

    Holds an :class:`AgentRunner` (the agent-run seam) and two ordered filter
    chains. :meth:`route` normalizes a raw inbound message, runs the **ingress**
    filters (an early block short-circuits the agent and returns a policy
    refusal), drives the agent run, runs the **egress** filters over the response
    (a block replaces the outgoing text), and formats the result onto the
    transport. The two ``add_*_filter`` methods are the ONLY surface the later
    security projects touch — the SDK itself never changes to gain a filter."""

    runner: AgentRunner
    ingress_filters: list[IngressFilter] = field(default_factory=list)
    egress_filters: list[EgressFilter] = field(default_factory=list)
    block_text: str = DEFAULT_BLOCK_TEXT

    def add_ingress_filter(self, flt: IngressFilter) -> Router:
        """Append an ingress filter (runs before the agent). Returns self (chainable)."""
        self.ingress_filters.append(flt)
        return self

    def add_egress_filter(self, flt: EgressFilter) -> Router:
        """Append an egress filter (runs after the agent). Returns self (chainable)."""
        self.egress_filters.append(flt)
        return self

    def route[RawT, OutT](self, channel: Channel[RawT, OutT], raw: RawT) -> RouteResult:
        """Carry one raw inbound message through the whole pipeline.

        ``normalize_inbound`` → ingress filters → (agent run | ingress-block
        refusal) → egress filters → ``format_outbound``. Deterministic given
        deterministic filters + runner + channel."""
        inbound = channel.normalize_inbound(raw)

        message, ingress_trace, i_blocked, i_reason = self._apply_ingress(inbound)

        if i_blocked:
            # Fail-closed: the agent is NEVER invoked on a blocked ingress.
            response = AgentResponse(
                text=self.block_text,
                in_reply_to=message,
                status="blocked",
                blocked=True,
                block_reason=i_reason,
            )
            ran_agent = False
        else:
            response = self.runner(message)
            ran_agent = True

        response, egress_trace, e_blocked, e_reason = self._apply_egress(response)

        blocked = i_blocked or e_blocked
        reason = i_reason or e_reason
        payload = channel.format_outbound(response)
        return RouteResult(
            channel=channel.name,
            inbound=inbound,
            response=response,
            payload=payload,
            ran_agent=ran_agent,
            blocked=blocked,
            block_reason=reason,
            ingress_trace=ingress_trace,
            egress_trace=egress_trace,
        )

    def _apply_ingress(
        self, message: NormalizedMessage
    ) -> tuple[NormalizedMessage, tuple[FilterRun, ...], bool, str]:
        trace: list[FilterRun] = []
        current = message
        for flt in self.ingress_filters:
            fallback = getattr(flt, "name", flt.__class__.__name__)
            outcome = _coerce(flt(current), fallback_name=fallback)
            transformed = outcome.value is not current and outcome.value != current
            trace.append(
                FilterRun(
                    filter_name=outcome.filter_name,
                    stage="ingress",
                    blocked=outcome.blocked,
                    transformed=transformed and not outcome.blocked,
                    reason=outcome.reason,
                )
            )
            if outcome.blocked:
                return current, tuple(trace), True, outcome.reason
            current = outcome.value
        return current, tuple(trace), False, ""

    def _apply_egress(
        self, response: AgentResponse
    ) -> tuple[AgentResponse, tuple[FilterRun, ...], bool, str]:
        trace: list[FilterRun] = []
        current = response
        blocked = False
        reason = ""
        for flt in self.egress_filters:
            fallback = getattr(flt, "name", flt.__class__.__name__)
            outcome = _coerce(flt(current), fallback_name=fallback)
            transformed = outcome.value is not current and outcome.value != current
            trace.append(
                FilterRun(
                    filter_name=outcome.filter_name,
                    stage="egress",
                    blocked=outcome.blocked,
                    transformed=transformed and not outcome.blocked,
                    reason=outcome.reason,
                )
            )
            if outcome.blocked:
                # Replace the outgoing text with the filter's value, marked blocked;
                # unlike ingress this does not un-run the agent (it already ran).
                current = outcome.value.as_blocked(outcome.reason)
                blocked = True
                reason = outcome.reason
                break
            current = outcome.value
        return current, tuple(trace), blocked, reason


# --------------------------------------------------------------------------- #
# The channel registry
# --------------------------------------------------------------------------- #


class ChannelRegistry:
    """A name→channel registry — the lookup a dispatcher uses to pick a transport.

    In-memory and process-local: a deployment registers each live channel once,
    then routes an inbound event to ``registry.get(event.channel)``. Refuses a
    duplicate name (a transport is registered exactly once) so a mis-wired second
    registration is a loud error, not a silent shadow."""

    def __init__(self) -> None:
        self._channels: dict[str, Channel[Any, Any]] = {}

    def register(self, channel: Channel[Any, Any]) -> Channel[Any, Any]:
        """Register ``channel`` under its :attr:`Channel.name`; refuse a duplicate."""
        name = channel.name
        if name in self._channels:
            raise ValueError(f"channel {name!r} is already registered")
        self._channels[name] = channel
        return channel

    def get(self, name: str) -> Channel[Any, Any] | None:
        """The channel registered under ``name``, or ``None``."""
        return self._channels.get(name)

    def require(self, name: str) -> Channel[Any, Any]:
        """The channel under ``name``, or raise :class:`KeyError`."""
        channel = self._channels.get(name)
        if channel is None:
            raise KeyError(f"no channel registered under {name!r}")
        return channel

    def names(self) -> list[str]:
        """Registered channel names, in registration order."""
        return list(self._channels)

    def presence(self) -> dict[str, Presence]:
        """A presence snapshot across every registered channel."""
        return {name: ch.presence() for name, ch in self._channels.items()}

    def __contains__(self, name: object) -> bool:
        return name in self._channels

    def __iter__(self) -> Iterator[Channel[Any, Any]]:
        return iter(self._channels.values())

    def __len__(self) -> int:
        return len(self._channels)
