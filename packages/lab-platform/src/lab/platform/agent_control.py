"""Heddle-agnostic yield/resume contract for the Lab Agent Runtime.

The control port is deliberately a data-only seam.  In particular, pending
actions carry only their call identity, tool name, and JSON arguments: there is
no authorization bit or resume token that could bypass ADR-013.  A runtime must
therefore feed every edited action back through its normal authorization path.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable


class YieldPoint(StrEnum):
    """Deterministic runtime boundaries at which a run may be controlled."""

    MODEL_REQUEST = "model_request"
    TOOL_DISPATCH = "tool_dispatch"


class ControlCommandKind(StrEnum):
    """Commands understood by the platform runtime.

    ``CONTINUE`` makes an explicit no-op resume available to adapters.  Pause
    is represented by the port blocking in :meth:`ControlPort.yield_control`
    until it can return a result; the runtime cannot spend or dispatch while
    that call is blocked.
    """

    CONTINUE = "continue"
    INJECT_MESSAGE = "inject_message"
    EDIT_ACTION = "edit_action"
    INTERRUPT = "interrupt"
    KILL = "kill"
    RESOLVE_APPROVAL = "resolve_approval"
    SET_MODEL = "set_model"
    SAFETY_VETO = "safety_veto"


@dataclass(frozen=True)
class AttributedMessage:
    """Untrusted model context supplied by a named controller."""

    content: str
    attributed_to: str


@dataclass(frozen=True)
class PendingAction:
    """A proposed tool action, intentionally devoid of authorization state."""

    call_id: str
    tool_name: str
    arguments: str


@dataclass(frozen=True)
class ApprovalResolution:
    """A controller's answer to an approval request for one exact call."""

    call_id: str
    tool_name: str
    arguments: str
    approved: bool
    resolved_by: str
    reason: str = ""


@dataclass(frozen=True)
class ControlCommand:
    """One validated resume effect.

    Payload fields are mutually exclusive by command kind.  The runtime checks
    that shape before applying any command, so malformed compound commands are
    rejected as a whole rather than partially accepted.
    """

    kind: ControlCommandKind
    message: AttributedMessage | None = None
    action: PendingAction | None = None
    approval: ApprovalResolution | None = None
    model: str | None = None
    reason: str = ""


@dataclass(frozen=True)
class YieldRequest:
    """Snapshot presented at one deterministic runtime boundary."""

    run_id: str
    point: YieldPoint
    actor: str
    model: str
    messages: tuple[dict[str, Any], ...]
    pending_action: PendingAction | None = None


@dataclass(frozen=True)
class YieldResult:
    """Commands released together when a paused yield resumes."""

    commands: tuple[ControlCommand, ...] = field(default_factory=tuple)


@runtime_checkable
class ControlPort(Protocol):
    """Synchronous run-control boundary implemented by Heddle or another UI."""

    def yield_control(self, request: YieldRequest) -> YieldResult:
        """Block while paused, then return the commands for this boundary."""
        ...
