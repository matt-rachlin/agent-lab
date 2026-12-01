"""Channel SDK — the adapter contract + routing seam a chat transport implements
to plug a deployed agent into a messaging surface (Wave-2 SDK substrate).

Public surface:

* the normalized shapes — :class:`NormalizedMessage` (alias :data:`InboundMessage`),
  :class:`Attachment`, :class:`AgentResponse`, :class:`Presence`;
* the contract — :class:`Channel`;
* the routing seam — :class:`Router`, :class:`RouteResult`, :class:`FilterRun`,
  and the agent-run seam :class:`AgentRunner` / :class:`BundleRunner` /
  :class:`CallableRunner`;
* the filter hooks — :class:`IngressFilter`, :class:`EgressFilter`,
  :class:`FilterOutcome` (the prompt-injection-defense + PII-redaction insertion
  points);
* the prompt-injection defense — :class:`PromptInjectionFilter` (the concrete
  Wave-4 §55 ingress filter), plus its :func:`scan_text` engine, the built-in
  :data:`INJECTION_SIGNATURES`, and :class:`Strictness`;
* the PII-redaction filters — :class:`PiiIngressFilter` / :class:`PiiEgressFilter`
  (+ :class:`PiiRedactor`, :class:`PiiPolicy`, :class:`RedactionStyle`) — a real
  ingress+egress filter pair that detects + masks/drops PII;
* the registry — :class:`ChannelRegistry`;
* the reference channel — :class:`EchoChannel` (+ :class:`EchoInbound` /
  :class:`EchoOutbound`).

See :mod:`lab.heddle.channel.sdk` for the contract, :mod:`lab.heddle.channel.echo`
for the reference implementation, :mod:`lab.heddle.channel.injection_defense` for
the prompt-injection ingress filter, and :mod:`lab.heddle.channel.pii` for the PII
filters.
"""

from __future__ import annotations

from lab.heddle.channel.echo import EchoChannel, EchoInbound, EchoOutbound
from lab.heddle.channel.injection_defense import (
    INJECTION_SIGNATURES,
    InjectionScan,
    InjectionSignal,
    InjectionSignature,
    PromptInjectionFilter,
    Severity,
    Strictness,
    scan_text,
)
from lab.heddle.channel.pii import (
    PII_KINDS,
    PiiEgressFilter,
    PiiIngressFilter,
    PiiPolicy,
    PiiRedactor,
    RedactionResult,
    RedactionStyle,
    default_pii_detector,
    secret_pattern_detector,
)
from lab.heddle.channel.sdk import (
    DEFAULT_BLOCK_TEXT,
    AgentResponse,
    AgentRunner,
    Attachment,
    BundleRunner,
    CallableRunner,
    Channel,
    ChannelRegistry,
    EgressFilter,
    EgressResult,
    FilterOutcome,
    FilterRun,
    InboundMessage,
    IngressFilter,
    IngressResult,
    NormalizedMessage,
    Presence,
    PresenceStatus,
    Router,
    RouteResult,
)
from lab.heddle.channel.telegram import (
    MissingTokenError,
    TelegramApiError,
    TelegramChannel,
    TelegramClient,
    TelegramGateway,
    message_from_update,
    resolve_token,
    updates_offset,
)

__all__ = [
    "DEFAULT_BLOCK_TEXT",
    "INJECTION_SIGNATURES",
    "PII_KINDS",
    "AgentResponse",
    "AgentRunner",
    "Attachment",
    "BundleRunner",
    "CallableRunner",
    "Channel",
    "ChannelRegistry",
    "EchoChannel",
    "EchoInbound",
    "EchoOutbound",
    "EgressFilter",
    "EgressResult",
    "FilterOutcome",
    "FilterRun",
    "InboundMessage",
    "IngressFilter",
    "IngressResult",
    "InjectionScan",
    "InjectionSignal",
    "InjectionSignature",
    "MissingTokenError",
    "NormalizedMessage",
    "PiiEgressFilter",
    "PiiIngressFilter",
    "PiiPolicy",
    "PiiRedactor",
    "Presence",
    "PresenceStatus",
    "PromptInjectionFilter",
    "RedactionResult",
    "RedactionStyle",
    "RouteResult",
    "Router",
    "Severity",
    "Strictness",
    "TelegramApiError",
    "TelegramChannel",
    "TelegramClient",
    "TelegramGateway",
    "default_pii_detector",
    "message_from_update",
    "resolve_token",
    "scan_text",
    "secret_pattern_detector",
    "updates_offset",
]
