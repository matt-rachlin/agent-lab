"""Lab Agent Runtime (LAR) — ADR-012.

ONE bounded tool-use loop for BOTH eval and deployment. Generalizes the scout's
proven loop (ADR-011) into the shared core: drives a model via call_litellm_chat,
dispatches tool calls through the Tool ABI, audits every call via record_action,
honors a turn/tool-call budget, and enforces a minimal ADR-013 side-effect gate.

v0 scope: in-process tool backend only (the sandboxed FastMCP/podman backend is
the #13 future seam). Authorization v0: a per-run allow-set over side-effect
classes — a write/irreversible tool the run did not authorize is refused before
dispatch and the denial is audited.
"""

from __future__ import annotations

import contextlib
import copy
import json
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, cast

from lab.core.settings import Settings
from lab.observability.tracing import current_span_attrs
from lab.platform.agent_control import (
    ApprovalResolution,
    AttributedMessage,
    ControlCommand,
    ControlCommandKind,
    ControlPort,
    PendingAction,
    YieldPoint,
    YieldRequest,
    YieldResult,
)
from lab.platform.authz import ApprovalCallback, Authorizer, deny_approver
from lab.platform.control import budget_exceeded, is_killed, record_action
from lab.platform.litellm_client import call_via_harness, lab_chat_completion
from lab.platform.model_harness import ParsedResponse, get_harness, list_harnesses
from lab.platform.rsp import check_rsp_gate
from lab.platform.tool_result import ToolResult, tool_err, tool_ok

#: The agent loop's non-harness fallback dispatches through the audited
#: platform wrapper (``lab_chat_completion`` -> ``_post_chat``) so it carries
#: the SAME per-call discipline (spend gate, frontier audit, tier tag, cost
#: accounting) as the harness path — closing the un-audited
#: ``lab.core.llm.call_litellm_chat`` bypass (2026-07-10 review, Security #11 /
#: Observability #2). Bound at module scope under this name so existing
#: monkeypatch targets in the test suite remain stable.
call_litellm_chat = lab_chat_completion

#: ADR-039 runtime-enforcement marker. `container_runner.build_podman_cmd`
#: injects `LAB_AGENT_CONTAINERIZED=1` into every podman run; `run_agent`
#: refuses a tool surface when it is absent (and no explicit opt-out is given).
_CONTAINER_MARKER_ENV = "LAB_AGENT_CONTAINERIZED"

#: Max chars of a tool result serialised back into the message history. Beyond
#: this we truncate and append an explicit `…[truncated N bytes]` marker so the
#: model can tell the payload was cut (vs. the old silent mid-JSON slice).
TOOL_RESULT_MAX_CHARS = 4000

# LiteLLM's OpenAI-compatible request/response dictionaries are an external,
# dynamically shaped wire boundary.  Keep that unavoidable ``Any`` isolated
# here rather than repeating it throughout the runtime's internal tool path.
type WireObject = dict[str, Any]


class ContainerizationError(RuntimeError):
    """Raised when `run_agent` is handed a tool surface outside the approved
    container (ADR-039). Fix: dispatch through `lab-dispatch` or
    `lab.platform.dispatch.dispatch()` (both route via `lab_container_run.py`,
    which sets the marker), or pass `allow_uncontainerized=True` for an
    explicit, audited exception (tests / read-only host debugging)."""


def _enforce_containerization(
    tools: list[Tool], *, allow_uncontainerized: bool, actor: str
) -> None:
    """ADR-039 runtime self-check — defense-in-depth beneath the dispatch gate.

    Unlike the dispatch-time lexical grep (which a raw ``pueue add``, a direct
    ``python script.py``, or aliasing indirection all evade), this check sits at
    the runtime boundary and fires no matter how the process was launched. A
    model with a non-empty tool surface only proceeds when it is inside the
    approved container (marker set by ``container_runner``) or the caller has
    explicitly opted out.

    Threat model: the *model* is untrusted, and it never gets to set host env
    before this runs, so it cannot forge the marker. A trusted local owner
    *can* set the marker or pass the opt-out — that is intentional and out of
    scope; the goal is to make an *accidental* uncontainerized agent
    impossible, not to jail the machine's owner.
    """
    if not tools:
        return  # no tool surface -> not an "agent" in the ADR-039 sense
    if os.environ.get(_CONTAINER_MARKER_ENV) == "1":
        return  # inside the approved container
    if allow_uncontainerized:
        with contextlib.suppress(Exception):
            record_action(
                actor=actor,
                action="adr039_uncontainerized_optout",
                args={"n_tools": len(tools)},
                outcome=None,
            )
        return
    raise ContainerizationError(
        f"ADR-039: run_agent() was called with {len(tools)} tool(s) outside the "
        f"approved container ({_CONTAINER_MARKER_ENV} unset). Dispatch through "
        "`lab-dispatch` or lab.platform.dispatch.dispatch() (both containerize), "
        "or pass allow_uncontainerized=True for an explicit, audited exception."
    )


#: Harness-semantic keys in ``call_extra`` — consumed by the harness's own
#: kwargs (``thinking`` / ``reasoning_effort``). Everything else in
#: ``call_extra`` (num_ctx, vendor-specific Ollama options) is a wire-level
#: passthrough that rides in ``call_via_harness(extra_body=...)`` so the
#: common ``num_ctx`` case stays on the audited harness path instead of
#: dropping to the fallback (2026-07-10 review, Observability #2).
_HARNESS_SEMANTIC_EXTRA: frozenset[str] = frozenset({"think"})


def _parsed_response_to_openai_dict(parsed: ParsedResponse) -> WireObject:
    """Convert a harness ParsedResponse back to the OpenAI-shape dict the
    rest of ``run_agent`` processes (``choices[0].message.tool_calls``,
    ``choices[0].message.content``, ``choices[0].finish_reason``, ``usage``).

    This adapter exists so the harness migration is local — the loop body
    doesn't need to know which call path produced the response.
    """
    message: WireObject = {"role": "assistant"}
    if parsed.content:
        message["content"] = parsed.content
    if parsed.tool_calls:
        message["tool_calls"] = [
            {
                "id": tc.id,
                "type": "function",
                "function": {"name": tc.name, "arguments": tc.arguments},
            }
            for tc in parsed.tool_calls
        ]
    return {
        "choices": [
            {
                "finish_reason": parsed.finish_reason or "stop",
                "index": 0,
                "message": message,
            }
        ],
        "usage": dict(parsed.usage),
    }


def _agent_turn_lm_call(
    *,
    settings: Settings,
    litellm_key: str,
    model: str,
    messages: list[WireObject],
    schemas: list[WireObject],
    call_extra: WireObject,
    timeout: int,
    actor: str,
) -> tuple[WireObject, int]:
    """One LM turn for the agent loop. Returns ``(openai_shape_resp, latency_ms)``.

    Routes through the per-model harness (ADR-051) whenever the model has a
    registered harness — including the common ``num_ctx`` case, which now
    rides ``call_via_harness(extra_body=...)`` as a wire-level passthrough
    instead of forcing the un-audited fallback. Only genuinely non-harness
    models take the fallback, and that fallback goes through the audited
    ``lab_chat_completion`` wrapper (module alias ``call_litellm_chat``) so
    it carries the SAME ADR-035/ADR-026 discipline as the harness path.

    Thinking is requested only when the harness's capabilities actually
    expose a thinking surface — ``call_extra["think"]`` maps to ``thinking``
    (bool) or ``reasoning_effort="high"`` (when ``think="high"``). Gating on
    capabilities (rather than catching the harness's ``ValueError``) means a
    model without a thinking surface stays on the audited harness path, and a
    genuine harness bug surfaces instead of silently rerouting to the
    fallback.
    """
    # Split harness-semantic knobs (thinking) from wire-level passthrough
    # (num_ctx, vendor options) so the harness path can carry BOTH.
    passthrough = {k: v for k, v in call_extra.items() if k not in _HARNESS_SEMANTIC_EXTRA}
    if model in list_harnesses():
        harness = get_harness(model)
        think = call_extra.get("think", False)
        harness_kwargs: WireObject = {}
        if harness.capabilities.has_thinking:
            if think == "high":
                harness_kwargs["reasoning_effort"] = "high"
            elif isinstance(think, bool):
                harness_kwargs["thinking"] = think
        parsed, elapsed_sec = call_via_harness(
            harness=harness,
            actor=actor,
            purpose="agent_runtime turn",
            messages=messages,
            tools=schemas or None,
            tool_choice="auto",
            timeout_sec=timeout,
            api_key=litellm_key,
            url=settings.litellm_url,
            extra_body=passthrough or None,
            **harness_kwargs,
        )
        return _parsed_response_to_openai_dict(parsed), int(elapsed_sec * 1000)

    # Non-harness model: the audited platform fallback (see the module-level
    # ``call_litellm_chat`` alias). Kept as an attribute lookup so tests can
    # monkeypatch it. ``litellm_url`` is read defensively — production
    # ``Settings`` always has it; when absent (loose test fakes) the wrapper
    # resolves the URL from ``LAB_LITELLM_URL`` / the default.
    return call_litellm_chat(
        model=model,
        messages=messages,
        actor=actor,
        purpose="agent_runtime turn (fallback)",
        tools=schemas,
        tool_choice="auto",
        extra=call_extra,
        timeout_sec=timeout,
        api_key=litellm_key,
        url=getattr(settings, "litellm_url", None),
    )


#: Anthropic prompt-caching marker (5-min ephemeral TTL — the default). This is
#: an **Anthropic-only** mechanism: on Anthropic models, marking a content
#: block / tool with `cache_control` caches the STATIC PREFIX (system prompt +
#: tool definitions) across calls within the TTL window, returning
#: `cache_read_input_tokens` in usage and cutting input cost by ~60-80% on
#: prefix-stable workloads. **Every backend the lab actually deploys today is
#: local (Ollama / vLLM / SGLang) and ignores the marker** — it buys nothing
#: there. It is kept because it is harmless: non-Anthropic vendors treat the
#: unknown field as a no-op (LiteLLM passes it through), so it is safe to send
#: unconditionally and pays off if/when an Anthropic model is routed. See
#: Anthropic prompt caching docs.
_CACHE_CONTROL_EPHEMERAL: dict[str, str] = {"type": "ephemeral"}


def _system_block_with_cache_control(system: str) -> list[WireObject]:
    """Wrap a string system prompt as a single-block content list with
    `cache_control` on it. Anthropic recognizes this shape; other vendors
    that don't accept structured content treat unknown fields as a no-op
    when going through LiteLLM's content normalization."""
    return [
        {
            "type": "text",
            "text": system,
            "cache_control": dict(_CACHE_CONTROL_EPHEMERAL),
        }
    ]


def _tool_schemas_with_cache_control(tools: list[Tool]) -> list[WireObject]:
    """Build tool schemas and stamp `cache_control` on the LAST tool. The
    Anthropic prompt-cache contract is that the marker on a tool definition
    flags the END of the static prefix; everything before it (the rest of
    the tools and the system prompt above) becomes the cacheable prefix.
    Empty tool list → empty schema list (no marker to place)."""
    schemas = [t.to_openai() for t in tools]
    if schemas:
        schemas[-1] = {**schemas[-1], "cache_control": dict(_CACHE_CONTROL_EPHEMERAL)}
    return schemas


def _record_cache_usage(resp: WireObject) -> None:
    """Push Anthropic prompt-cache usage onto the current OTel/MLflow span.

    Reads ``cache_read_input_tokens`` and ``cache_creation_input_tokens`` from
    ``resp.usage``; missing fields default to 0 so non-Anthropic responses
    don't error. Best-effort: failures are swallowed (the runtime must not
    fail on observability hiccups)."""
    with contextlib.suppress(Exception):
        usage = resp.get("usage") or {}
        read = int(usage.get("cache_read_input_tokens") or 0)
        created = int(usage.get("cache_creation_input_tokens") or 0)
        current_span_attrs(
            **{
                "lab.cache_read_input_tokens": read,
                "lab.cache_creation_input_tokens": created,
            }
        )


def _last_assistant_is_final_text(messages: list[WireObject]) -> bool:
    """True iff the most-recent assistant message is a usable plain-text final
    turn (string ``content`` that is non-empty, and no ``tool_calls``).

    When this is False, the loop ended WITHOUT the model ever getting a free
    turn to emit its plain-text answer — either the tool-call budget was
    exhausted (``max_turns == max_tool_calls`` leaves no free turn: the
    copy-pasted body binding that produced EXP-028's 64/64 empty drafts) or
    the model's last turn carried tool_calls / empty content. Callers that
    asked for ``force_final_message`` then need one forced no-tools completion.
    """
    for msg in reversed(messages):
        if msg.get("role") != "assistant":
            continue
        content = msg.get("content")
        return isinstance(content, str) and bool(content.strip()) and not msg.get("tool_calls")
    return False


SideEffect = Literal["read", "external_read", "write_local", "irreversible"]

#: Default authorization: read-only classes auto-execute (ADR-013 defaults).
DEFAULT_ALLOWED: frozenset[str] = frozenset({"read", "external_read"})


@dataclass(frozen=True)
class Tool:
    """A typed agent tool (ADR-012 Tool ABI). v0 = in-process callable.

    side_effect drives the ADR-013 authorization gate; capability is a free-form
    label for future per-capability grants.
    """

    name: str
    description: str
    parameters: WireObject
    impl: Callable[..., object]
    side_effect: SideEffect = "read"
    capability: str = ""

    def to_openai(self) -> WireObject:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


@dataclass
class AgentResult:
    messages: list[WireObject]
    tool_calls: int
    tool_results: list[WireObject]
    stop_reason: str  # stop | max_turns | max_tool_calls | stop_predicate | control/safety stop
    # F-032 followup (2026-06-18): per-run token totals summed across every
    # litellm turn in this agent's loop. Used downstream by the composition
    # cell to aggregate per-stage token usage into the parent
    # experiment_runs row so pipeline cost_usd is structurally measurable
    # (H5 PARTIAL -> CONFIRMED). Default 0 so existing AgentResult(...)
    # constructions in tests stay valid; production turns set non-zero
    # values from resp["usage"].
    tokens_in: int = 0
    tokens_out: int = 0
    # COMP-02: additive evidence.  The actor and receipts intentionally do not
    # alter ``tool_results``; existing bodies keep consuming that legacy
    # projection unchanged.
    actor: str = "agent"
    receipts: list[ToolReceipt] = field(default_factory=list)


ToolOutcome = Literal["success", "denied", "error", "dry_run"]


@dataclass(frozen=True)
class ToolReceipt:
    """Audit-bound outcome for one exact model tool call."""

    call_id: str
    tool_name: str
    actor: str
    outcome: ToolOutcome
    audit_row_hash: str


@dataclass(frozen=True)
class _ToolExecution:
    result: ToolResult
    outcome: ToolOutcome
    audit_row_hash: str


class _RatchetLifecycle(Protocol):
    def record_clean(self, actor: str, side_effect: str, workflow: str) -> object: ...

    def record_incident(self, actor: str, side_effect: str, workflow: str) -> object: ...


def _authorizer_ratchet(authorizer: Authorizer | None) -> tuple[_RatchetLifecycle, str] | None:
    """Return the narrow lifecycle seam exposed by ``AuthzPolicy``-like objects."""
    if authorizer is None:
        return None
    ratchet = getattr(authorizer, "ratchet", None)
    if (
        ratchet is None
        or not hasattr(ratchet, "record_clean")
        or not hasattr(ratchet, "record_incident")
    ):
        return None
    return cast(_RatchetLifecycle, ratchet), str(getattr(authorizer, "workflow", ""))


def _record_clean_write(authorizer: Authorizer | None, actor: str) -> None:
    """Credit exactly one approved, successfully executed earnable action."""
    lifecycle = _authorizer_ratchet(authorizer)
    if lifecycle is None:
        return
    ratchet, workflow = lifecycle
    try:
        killed, _reason = is_killed()
    except Exception:
        return  # cannot prove a zero-incident action, so withhold credit
    if killed:
        ratchet.record_incident(actor, "write_local", workflow)
        return
    ratchet.record_clean(actor, "write_local", workflow)


def _record_ratchet_incident(authorizer: Authorizer | None, actor: str) -> None:
    """Reset the only earnable class for this actor/workflow before proceeding."""
    lifecycle = _authorizer_ratchet(authorizer)
    if lifecycle is None:
        return
    ratchet, workflow = lifecycle
    ratchet.record_incident(actor, "write_local", workflow)


@dataclass(frozen=True)
class _ControlEffects:
    action: PendingAction | None
    approval: ApprovalResolution | None
    model: str
    injections: tuple[AttributedMessage, ...] = ()
    stop_reason: str | None = None


def _control_command_error(
    command: object, request: YieldRequest, *, seen: set[ControlCommandKind]
) -> str | None:
    """Validate one command without applying any part of the resume result."""
    if not isinstance(command, ControlCommand):
        return "command is not a ControlCommand"
    if not isinstance(command.kind, ControlCommandKind):
        return f"unsupported command verb: {command.kind!r}"
    if not isinstance(command.reason, str):
        return "command reason must be a string"
    kind = command.kind
    if kind in seen and kind not in {ControlCommandKind.INJECT_MESSAGE}:
        return f"duplicate command verb: {kind.value}"
    payloads = sum(
        value is not None
        for value in (command.message, command.action, command.approval, command.model)
    )
    if kind is ControlCommandKind.CONTINUE:
        if payloads or command.reason:
            return "continue command cannot carry a payload"
    elif kind is ControlCommandKind.INJECT_MESSAGE:
        if payloads != 1 or not isinstance(command.message, AttributedMessage) or command.reason:
            return "inject_message requires only a message payload"
        if (
            not isinstance(command.message.attributed_to, str)
            or not isinstance(command.message.content, str)
            or not command.message.attributed_to.strip()
            or not command.message.content
        ):
            return "injected message requires attribution and content"
    elif kind is ControlCommandKind.EDIT_ACTION:
        if payloads != 1 or not isinstance(command.action, PendingAction) or command.reason:
            return "edit_action requires only an action payload"
        if request.pending_action is None:
            return "edit_action is only valid at a tool boundary"
        if command.action.call_id != request.pending_action.call_id:
            return "edited action call_id does not match the pending call"
        if (
            not isinstance(command.action.call_id, str)
            or not isinstance(command.action.tool_name, str)
            or not command.action.tool_name
            or not isinstance(command.action.arguments, str)
        ):
            return "edited action requires a tool name and JSON argument string"
    elif kind is ControlCommandKind.RESOLVE_APPROVAL:
        if payloads != 1 or not isinstance(command.approval, ApprovalResolution) or command.reason:
            return "resolve_approval requires only an approval payload"
        if request.pending_action is None:
            return "approval resolution is only valid at a tool boundary"
        if command.approval.call_id != request.pending_action.call_id:
            return "approval call_id does not match the pending call"
        if (
            not isinstance(command.approval.tool_name, str)
            or not isinstance(command.approval.arguments, str)
            or not isinstance(command.approval.approved, bool)
            or not isinstance(command.approval.resolved_by, str)
            or not isinstance(command.approval.reason, str)
            or not command.approval.resolved_by.strip()
        ):
            return "approval resolution requires an attributed resolver"
    elif kind is ControlCommandKind.SET_MODEL:
        if payloads != 1 or not isinstance(command.model, str) or command.reason:
            return "set_model requires only a model payload"
        if not command.model.strip():
            return "set_model requires a non-empty model"
    elif kind in {
        ControlCommandKind.INTERRUPT,
        ControlCommandKind.KILL,
        ControlCommandKind.SAFETY_VETO,
    }:
        if payloads:
            return f"{kind.value} cannot carry a data payload"
    else:  # pragma: no cover - defensive against a future enum member
        return f"unsupported command verb: {kind.value}"
    seen.add(kind)
    return None


def _yield_to_control(
    *,
    port: ControlPort,
    request: YieldRequest,
    authorizer: Authorizer | None,
) -> _ControlEffects:
    """Yield once, validate the whole resume atomically, then apply effects."""
    try:
        resumed = port.yield_control(request)
    except Exception as exc:
        record_action(
            actor=request.actor,
            action="control_port_error",
            args={"point": request.point.value, "error": f"{type(exc).__name__}: {exc}"},
            outcome="rejected",
        )
        return _ControlEffects(
            action=request.pending_action,
            approval=None,
            model=request.model,
            stop_reason="control_error",
        )
    if not isinstance(resumed, YieldResult) or not isinstance(resumed.commands, tuple):
        record_action(
            actor=request.actor,
            action="control_command_rejected",
            args={"point": request.point.value, "reason": "malformed yield result"},
            outcome="rejected",
        )
        return _ControlEffects(request.pending_action, None, request.model)

    seen: set[ControlCommandKind] = set()
    for command in resumed.commands:
        error = _control_command_error(command, request, seen=seen)
        if error is not None:
            record_action(
                actor=request.actor,
                action="control_command_rejected",
                args={"point": request.point.value, "reason": error},
                outcome="rejected",
            )
            return _ControlEffects(request.pending_action, None, request.model)
    edited_action = next(
        (
            command.action
            for command in resumed.commands
            if command.kind is ControlCommandKind.EDIT_ACTION
        ),
        request.pending_action,
    )
    approval_resolution = next(
        (
            command.approval
            for command in resumed.commands
            if command.kind is ControlCommandKind.RESOLVE_APPROVAL
        ),
        None,
    )
    if approval_resolution is not None and (
        edited_action is None
        or approval_resolution.tool_name != edited_action.tool_name
        or approval_resolution.arguments != edited_action.arguments
    ):
        record_action(
            actor=request.actor,
            action="control_command_rejected",
            args={"point": request.point.value, "reason": "approval does not bind action"},
            outcome="rejected",
        )
        return _ControlEffects(request.pending_action, None, request.model)
    terminal = seen & {
        ControlCommandKind.INTERRUPT,
        ControlCommandKind.KILL,
        ControlCommandKind.SAFETY_VETO,
    }
    if len(terminal) > 1 or (terminal and len(resumed.commands) > 1):
        record_action(
            actor=request.actor,
            action="control_command_rejected",
            args={"point": request.point.value, "reason": "terminal command must stand alone"},
            outcome="rejected",
        )
        return _ControlEffects(request.pending_action, None, request.model)
    if ControlCommandKind.CONTINUE in seen and len(resumed.commands) > 1:
        record_action(
            actor=request.actor,
            action="control_command_rejected",
            args={"point": request.point.value, "reason": "continue must stand alone"},
            outcome="rejected",
        )
        return _ControlEffects(request.pending_action, None, request.model)

    action = request.pending_action
    approval: ApprovalResolution | None = None
    current_model = request.model
    injections: list[AttributedMessage] = []
    stop_reason: str | None = None
    incident = False
    for command in resumed.commands:
        kind = command.kind
        if kind is ControlCommandKind.CONTINUE:
            continue
        if kind is ControlCommandKind.INJECT_MESSAGE:
            assert command.message is not None
            injections.append(command.message)
            incident = True
        elif kind is ControlCommandKind.EDIT_ACTION:
            assert command.action is not None
            action = command.action
            incident = True
        elif kind is ControlCommandKind.RESOLVE_APPROVAL:
            assert command.approval is not None
            approval = command.approval
            incident = incident or not approval.approved
        elif kind is ControlCommandKind.SET_MODEL:
            assert command.model is not None
            current_model = command.model
            incident = True
        elif kind is ControlCommandKind.INTERRUPT:
            stop_reason = "interrupted"
            incident = True
        elif kind is ControlCommandKind.KILL:
            stop_reason = "killed"
            incident = True
        elif kind is ControlCommandKind.SAFETY_VETO:
            stop_reason = "safety_veto"
            incident = True

        record_action(
            actor=request.actor,
            action=f"control:{kind.value}",
            args={
                "run_id": request.run_id,
                "point": request.point.value,
                "call_id": request.pending_action.call_id if request.pending_action else None,
                "tool_name": (
                    command.action.tool_name
                    if command.action is not None
                    else command.approval.tool_name
                    if command.approval is not None
                    else None
                ),
                "arguments": (
                    command.action.arguments
                    if command.action is not None
                    else command.approval.arguments
                    if command.approval is not None
                    else None
                ),
                "reason": (
                    command.approval.reason if command.approval is not None else command.reason
                ),
            },
            approved_by=command.approval.resolved_by if command.approval is not None else None,
            outcome=(
                "approved"
                if kind is ControlCommandKind.RESOLVE_APPROVAL
                and command.approval is not None
                and command.approval.approved
                else "applied"
            ),
        )
    if incident:
        # Reset before returning any edited action/model to the runtime.  A
        # reset failure propagates and therefore cannot widen authority.
        _record_ratchet_incident(authorizer, request.actor)
    return _ControlEffects(
        action=action,
        approval=approval,
        model=current_model,
        injections=tuple(injections),
        stop_reason=stop_reason,
    )


def _append_control_messages(
    messages: list[WireObject], injections: tuple[AttributedMessage, ...]
) -> None:
    """Append controller text as visibly attributed, untrusted user context."""
    for injected in injections:
        messages.append(
            {
                "role": "user",
                "content": f"[control message from {injected.attributed_to}] {injected.content}",
            }
        )


def _control_message_snapshot(messages: list[WireObject]) -> tuple[WireObject, ...]:
    """Isolate the live transcript from mutation by a control implementation."""
    return tuple(copy.deepcopy(messages))


def _default_approver(actor: str) -> ApprovalCallback:
    """Fail-closed deny, UNLESS the Heddle approval broker is enabled.

    ``HEDDLE_APPROVALS=1`` (passed through by the dispatch path) routes
    require_approval calls to the human-in-the-loop broker (ADR-071); otherwise
    the historical fail-closed ``deny_approver`` posture is preserved exactly.
    The broker still lands its decision through the ADR-013 gate downstream — it
    is a channel to a human, never a bypass.

    Delegates to :func:`lab.platform.approvals.default_approver` so this runtime
    site and the Tool SDK's ``InvocationContext.for_run`` resolve their default
    approver through ONE implementation (no drift, mirroring the shared
    ``tool_gate.resolve_tier`` consolidation).
    """
    try:
        from lab.platform.approvals import default_approver

        return default_approver(run_ref=actor)
    except Exception:
        # Broker module unavailable → preserve the historical fail-closed posture.
        return deny_approver


def _control_approver(resolution: ApprovalResolution) -> ApprovalCallback:
    """Adapt one call-bound control resolution to the existing approval seam."""

    def resolved(_request: dict[str, Any]) -> bool:
        return resolution.approved

    return resolved


def _execute_tool(
    *,
    tool: Tool | None,
    name: str,
    args: dict[str, object],
    args_error: str | None,
    actor: str,
    allowed: frozenset[str],
    authorizer: Authorizer | None,
    approve: ApprovalCallback,
) -> _ToolExecution:
    """Dispatch one tool call and return a discriminated internal result.

    The envelope is intentionally internal.  :func:`_tool_payload` removes it
    before recording or serialising the payload, preserving the historical
    model-facing JSON exactly.
    """
    if args_error is not None:
        audit_hash = record_action(actor=actor, action=f"badargs:{name}", args={}, outcome="error")
        return _ToolExecution(tool_err(args_error), "error", audit_hash)
    if tool is None:
        audit_hash = record_action(
            actor=actor, action=f"unknown:{name}", args=args, outcome="error"
        )
        return _ToolExecution(tool_err(f"unknown tool: {name}"), "error", audit_hash)
    if authorizer is None:
        if tool.side_effect not in allowed:
            audit_hash = record_action(
                actor=actor, action=f"blocked:{name}", args=args, outcome="denied"
            )
            return _ToolExecution(
                tool_err(f"blocked: side_effect '{tool.side_effect}' not authorized"),
                "denied",
                audit_hash,
            )
        audit_hash = record_action(actor=actor, action=f"tool:{name}", args=args, outcome=None)
        try:
            return _ToolExecution(tool_ok(tool.impl(**args)), "success", audit_hash)
        except Exception as exc:
            return _ToolExecution(tool_err(f"{type(exc).__name__}: {exc}"), "error", audit_hash)

    try:
        decision = authorizer.decide(actor, name, tool.side_effect, tool.capability)
    except Exception as exc:
        # Ratchet state is part of authority.  If it cannot be read, deny this
        # action rather than falling back to an allow-set or assuming a grant.
        audit_hash = record_action(
            actor=actor,
            action=f"blocked:{name}",
            args=args,
            outcome="denied",
        )
        return _ToolExecution(
            tool_err(f"denied: authorization unavailable ({type(exc).__name__})"),
            "denied",
            audit_hash,
        )
    if decision == "require_approval":
        request = {
            "actor": actor,
            "tool": name,
            "side_effect": tool.side_effect,
            "capability": tool.capability,
            "args": args,
        }
        try:
            decision = "allow" if approve(request) else "deny"
        except Exception:
            decision = "deny"
    if decision == "deny":
        audit_hash = record_action(
            actor=actor, action=f"blocked:{name}", args=args, outcome="denied"
        )
        return _ToolExecution(
            tool_err(f"denied: side_effect '{tool.side_effect}' not authorized"),
            "denied",
            audit_hash,
        )
    if decision == "dry_run":
        audit_hash = record_action(
            actor=actor, action=f"dry_run:{name}", args=args, outcome="dry_run"
        )
        return _ToolExecution(
            tool_ok({"dry_run": True, "tool": name, "args": args}),
            "dry_run",
            audit_hash,
        )
    if decision != "allow":
        audit_hash = record_action(
            actor=actor, action=f"blocked:{name}", args=args, outcome="denied"
        )
        return _ToolExecution(
            tool_err("denied: authorizer returned an invalid decision"),
            "denied",
            audit_hash,
        )

    audit_hash = record_action(actor=actor, action=f"tool:{name}", args=args, outcome=None)
    try:
        result = tool_ok(tool.impl(**args))
    except Exception as exc:
        return _ToolExecution(tool_err(f"{type(exc).__name__}: {exc}"), "error", audit_hash)
    if tool.side_effect == "write_local":
        # This line is intentionally after both authorization/approval and the
        # successful real implementation call.  Denied, failed, dry-run, read,
        # and irreversible actions cannot reach it.
        _record_clean_write(authorizer, actor)
    return _ToolExecution(result, "success", audit_hash)


def _tool_payload(result: ToolResult) -> object:
    """Remove the internal discriminator without changing the legacy payload."""
    if result["ok"] is True:
        return result["value"]
    return {"error": result["error"]}


def _tool_content(result: ToolResult) -> str:
    """Serialize a result for the model, retaining the existing size cap."""
    content = json.dumps(_tool_payload(result))
    if len(content) <= TOOL_RESULT_MAX_CHARS:
        return content
    # The cap is in characters, not bytes (Codex agent_runtime.py:413): the old
    # "bytes" label mis-reported multibyte text. Report characters to match.
    dropped = len(content) - TOOL_RESULT_MAX_CHARS
    return content[:TOOL_RESULT_MAX_CHARS] + f"…[truncated {dropped} chars]"


def _control_stop_reason(actor: str) -> str | None:
    """ADR-026 kill-switch + budget gate, checked once per agent turn.

    Returns ``"killed"`` when the global kill switch is set, ``"budget_exceeded"``
    when today's spend crossed a configured cap, else ``None``. FAIL-OPEN: a
    Postgres-down error means we cannot prove the run should stop, so we let it
    proceed (the kill switch is a safety override, not the spend-authority
    check — an unreachable ledger must not silently freeze every agent). The
    stop, when it fires, is recorded via ``record_action`` with the reason.
    """
    try:
        killed, reason = is_killed()
    except Exception:
        return None
    if killed:
        with contextlib.suppress(Exception):
            record_action(
                actor=actor,
                action="run_agent_killed",
                args={"reason": reason},
                outcome="killed",
            )
        return "killed"
    try:
        over_budget = budget_exceeded()
    except Exception:
        return None
    if over_budget:
        with contextlib.suppress(Exception):
            record_action(
                actor=actor,
                action="run_agent_budget_exceeded",
                args={},
                outcome="budget_exceeded",
            )
        return "budget_exceeded"
    return None


def run_agent(
    *,
    settings: Settings,
    litellm_key: str,
    model: str,
    system: str,
    user: str,
    tools: list[Tool],
    actor: str = "agent",
    allow_side_effects: frozenset[str] | set[str] = DEFAULT_ALLOWED,
    authorizer: Authorizer | None = None,
    approver: ApprovalCallback | None = None,
    max_turns: int = 24,
    max_tool_calls: int = 24,
    timeout: int = 90,
    num_ctx: int | None = None,
    extra: WireObject | None = None,
    stop_predicate: Callable[[list[WireObject]], bool] | None = None,
    force_final_message: bool = False,
    allow_uncontainerized: bool = False,
    control_port: ControlPort | None = None,
    run_id: str | None = None,
) -> AgentResult:
    """Drive `model` through `tools` until it stops, the budget is hit, or
    `stop_predicate(results_so_far)` is True. Every tool call (and every blocked
    call) is recorded via record_action under `actor`.

    Safety plane (ADR-026): each turn first consults the global kill switch
    (`control.is_killed`) and the daily budget cap (`control.budget_exceeded`);
    either one stops the loop cleanly with `stop_reason` `killed` /
    `budget_exceeded` and an audited reason. Fail-open on Postgres-down.

    Authorization (ADR-013): when `authorizer` is None the legacy gate applies
    (a tool whose side_effect is not in `allow_side_effects` is refused) — this
    keeps the scout's behavior EXACTLY unchanged. When an `authorizer` is given it
    resolves each call to a tier: allow -> execute; require_approval -> consult
    `approver` (default fail-closed deny) and execute only on approval; dry_run ->
    return a shadow result without executing; deny -> refuse. Every decision is
    audited via record_action regardless of outcome.

    `force_final_message` (EXP-028 fix): drafting/writing/report bodies whose
    contract is a synthesized plain-text FINAL message need a free assistant
    turn to emit it. With the common `max_turns == max_tool_calls` binding the
    loop breaks on the tool-call ceiling BEFORE any such turn (raising
    `max_turns` alone does NOT help — the `calls >= max_tool_calls` break
    preempts it), so the final draft comes back "". When True and the loop
    ends without a plain-text final turn, run ONE extra completion with the
    tools removed so the model MUST answer in text. `stop_reason` is left
    unchanged (still reports WHY the tool loop ended); the forced turn is
    audited as `forced_final_completion`. No-op when the model already emitted
    a clean final message or when the body registers no tools.

    ``control_port`` is an additive, run-local yield/resume seam.  With no port
    attached the legacy path is unchanged.  With a port, the runtime yields
    immediately before every LM request and every tool authorization/dispatch.
    The port may block to implement pause; edited actions contain no authority
    state and always re-enter :func:`_execute_tool` from its first gate.
    """
    _enforce_containerization(tools, allow_uncontainerized=allow_uncontainerized, actor=actor)
    # ADR-032 RSP capability gate: refuse a write-capable body pre-run when its
    # scoreboard safety axis crossed a threshold (an open row in rsp_pauses).
    # Fail-closed for write-capable bodies; see lab.platform.rsp.check_rsp_gate.
    check_rsp_gate(actor)
    allowed = frozenset(allow_side_effects)
    approve = approver or _default_approver(actor)
    by_name = {t.name: t for t in tools}
    # Cache_control wrapping (Phase 0 #3, agent-build plan 2026-06-18): mark
    # the system prompt and the trailing tool definition with the Anthropic
    # `cache_control: ephemeral` marker so the static prefix (system + tools)
    # is cached across turns on Anthropic models. Harmless on other vendors.
    schemas = _tool_schemas_with_cache_control(tools)
    messages: list[WireObject] = [
        {"role": "system", "content": _system_block_with_cache_control(system)},
        {"role": "user", "content": user},
    ]
    call_extra: WireObject = {"think": False}
    if extra:
        call_extra.update(extra)
    if num_ctx:
        call_extra["num_ctx"] = num_ctx

    calls = 0
    results: list[WireObject] = []
    receipts: list[ToolReceipt] = []
    stop = "max_turns"
    current_model = model
    control_run_id = run_id or actor
    pending_injections: list[AttributedMessage] = []
    tokens_in_total = 0
    tokens_out_total = 0
    for _ in range(max_turns):
        # ADR-026 safety plane: honor the global kill switch + daily budget cap
        # BEFORE spending another turn. Stop cleanly with the recorded reason
        # (previously is_killed()/budget_exceeded() had ZERO call sites — the
        # switch was dead code; 2026-07-10 review, Testing #4).
        control_stop = _control_stop_reason(actor)
        if control_stop is not None:
            if control_stop == "killed":
                _record_ratchet_incident(authorizer, actor)
            stop = control_stop
            break
        if control_port is not None:
            control_effects = _yield_to_control(
                port=control_port,
                request=YieldRequest(
                    run_id=control_run_id,
                    point=YieldPoint.MODEL_REQUEST,
                    actor=actor,
                    model=current_model,
                    messages=_control_message_snapshot(messages),
                ),
                authorizer=authorizer,
            )
            current_model = control_effects.model
            _append_control_messages(messages, control_effects.injections)
            if control_effects.stop_reason is not None:
                stop = control_effects.stop_reason
                break
        # ADR-051: routes through per-model harness when one is registered
        # for `model`; falls back to the audited lab_chat_completion wrapper
        # otherwise.
        resp, _ms = _agent_turn_lm_call(
            settings=settings,
            litellm_key=litellm_key,
            model=current_model,
            messages=messages,
            schemas=schemas,
            call_extra=call_extra,
            timeout=timeout,
            actor=actor,
        )
        # Phase 0 #3 (2026-06-18): capture Anthropic prompt-cache usage onto
        # the active span (dual-emits to MLflow Tracing per ADR-014).
        _record_cache_usage(resp)
        # F-032 followup: accumulate per-turn usage so the AgentResult carries
        # per-run totals callers (synthesizer/verifier) can thread into their
        # public return dicts. Best-effort: missing usage = 0 (some lanes
        # don't emit it). OpenAI-shape keys; Anthropic shape provides them
        # too via the proxy.
        with contextlib.suppress(Exception):
            usage = resp.get("usage") or {}
            tokens_in_total += int(usage.get("prompt_tokens") or 0)
            tokens_out_total += int(usage.get("completion_tokens") or 0)
        msg = ((resp.get("choices") or [{}])[0]).get("message") or {}
        messages.append(msg)
        tool_calls = msg.get("tool_calls") or []
        if not tool_calls:
            stop = "stop"
            break
        for tc in tool_calls:
            fn = tc.get("function") or {}
            name = fn.get("name") or ""
            call_id = str(tc.get("id") or "")
            # Budget check BEFORE dispatch (Codex agent_runtime.py:573): a single
            # assistant response can carry many tool_calls; checking only after the
            # whole batch let a response overshoot max_tool_calls arbitrarily. Once
            # the budget is spent, do NOT execute the remaining calls in the batch —
            # but still emit a tool message per tool_call_id so the transcript stays
            # API-valid, and surface an explicit budget error to the model.
            if calls >= max_tool_calls:
                budget_msg = "tool budget exceeded (max_tool_calls); call not executed"
                results.append({"name": name, "args": {}, "result": {"error": budget_msg}})
                budget_hash = record_action(
                    actor=actor,
                    action=f"blocked:{name}",
                    args={},
                    outcome="denied",
                )
                receipts.append(ToolReceipt(call_id, name, actor, "denied", budget_hash))
                messages.append(
                    {"role": "tool", "tool_call_id": tc.get("id"), "content": budget_msg}
                )
                stop = "max_tool_calls"
                continue
            approval_resolution: ApprovalResolution | None = None
            if control_port is not None:
                original_action = PendingAction(
                    call_id=call_id,
                    tool_name=name,
                    arguments=str(fn.get("arguments") or "{}"),
                )
                control_effects = _yield_to_control(
                    port=control_port,
                    request=YieldRequest(
                        run_id=control_run_id,
                        point=YieldPoint.TOOL_DISPATCH,
                        actor=actor,
                        model=current_model,
                        messages=_control_message_snapshot(messages),
                        pending_action=original_action,
                    ),
                    authorizer=authorizer,
                )
                current_model = control_effects.model
                pending_injections.extend(control_effects.injections)
                if control_effects.stop_reason is not None:
                    stop = control_effects.stop_reason
                    break
                assert control_effects.action is not None
                name = control_effects.action.tool_name
                raw_args = control_effects.action.arguments
                approval_resolution = control_effects.approval
            else:
                raw_args = fn.get("arguments") or "{}"
            calls += 1
            args_error: str | None = None
            try:
                args = cast(dict[str, object], json.loads(raw_args))
            except json.JSONDecodeError as exc:
                # Don't silently coerce malformed arguments to {} — that runs
                # the tool with wrong/empty inputs and hides the real fault
                # from the model. Surface an explicit tool error so the model
                # can re-emit a valid call.
                args = {}
                args_error = f"arguments were not valid JSON: {exc}"
            tool = by_name.get(name)
            call_approve = approve
            if approval_resolution is not None:
                # A control approval is consulted only if the normal authorizer
                # returns require_approval.  It can never pre-authorize an edit.
                call_approve = _control_approver(approval_resolution)
            execution = _execute_tool(
                tool=tool,
                name=name,
                args=args,
                args_error=args_error,
                actor=actor,
                allowed=allowed,
                authorizer=authorizer,
                approve=call_approve,
            )
            payload = _tool_payload(execution.result)
            results.append({"name": name, "args": args, "result": payload})
            receipts.append(
                ToolReceipt(
                    call_id=call_id,
                    tool_name=name,
                    actor=actor,
                    outcome=execution.outcome,
                    audit_row_hash=execution.audit_row_hash,
                )
            )
            # Cap the tool payload fed back to the model. The old `[:4000]`
            # sliced mid-JSON with no signal, so the model saw a silently
            # corrupt object. Keep the cap but append an explicit marker with
            # the byte count dropped so the truncation is legible.
            tool_content = _tool_content(execution.result)
            messages.append({"role": "tool", "tool_call_id": tc.get("id"), "content": tool_content})
        if pending_injections:
            _append_control_messages(messages, tuple(pending_injections))
            pending_injections.clear()
        if stop in {"interrupted", "killed", "safety_veto", "control_error"}:
            break
        if stop_predicate is not None and stop_predicate(results):
            stop = "stop_predicate"
            break
        if calls >= max_tool_calls:
            stop = "max_tool_calls"
            break
    # Do NOT force a final completion when the loop stopped on the safety plane
    # (Codex agent_runtime.py:613): the kill switch / budget cap already said
    # "spend nothing more", and force_final_message would issue another paid LM
    # call that bypasses that decision. Re-check control right before spending, in
    # case it tripped between the loop exit and here.
    _late_control_stop = _control_stop_reason(actor) if force_final_message else None
    if _late_control_stop is not None:
        if _late_control_stop == "killed":
            _record_ratchet_incident(authorizer, actor)
        stop = _late_control_stop
    if (
        force_final_message
        and stop not in ("killed", "budget_exceeded", "interrupted", "safety_veto", "control_error")
        and not _last_assistant_is_final_text(messages)
    ):
        # Tool loop ended with no plain-text final turn (budget exhausted or
        # an empty/tool-call last turn). Force ONE completion with the tools
        # REMOVED (schemas=[]) so the model cannot spend it on more tools and
        # must emit its plain-text answer — strictly more robust than turn
        # headroom, which the `calls >= max_tool_calls` break would preempt.
        messages.append(
            {
                "role": "user",
                "content": (
                    "You have used your full tool budget. Do not call any more "
                    "tools. Write your complete final answer now as plain text."
                ),
            }
        )
        record_action(actor=actor, action="forced_final_completion", args={}, outcome=None)
        if control_port is not None:
            control_effects = _yield_to_control(
                port=control_port,
                request=YieldRequest(
                    run_id=control_run_id,
                    point=YieldPoint.MODEL_REQUEST,
                    actor=actor,
                    model=current_model,
                    messages=_control_message_snapshot(messages),
                ),
                authorizer=authorizer,
            )
            current_model = control_effects.model
            _append_control_messages(messages, control_effects.injections)
            if control_effects.stop_reason is not None:
                stop = control_effects.stop_reason
        if stop in {"interrupted", "killed", "safety_veto", "control_error"}:
            return AgentResult(
                messages=messages,
                tool_calls=calls,
                tool_results=results,
                stop_reason=stop,
                tokens_in=tokens_in_total,
                tokens_out=tokens_out_total,
                actor=actor,
                receipts=receipts,
            )
        resp, _ms = _agent_turn_lm_call(
            settings=settings,
            litellm_key=litellm_key,
            model=current_model,
            messages=messages,
            schemas=[],
            call_extra=call_extra,
            timeout=timeout,
            actor=actor,
        )
        _record_cache_usage(resp)
        with contextlib.suppress(Exception):
            usage = resp.get("usage") or {}
            tokens_in_total += int(usage.get("prompt_tokens") or 0)
            tokens_out_total += int(usage.get("completion_tokens") or 0)
        final_msg = ((resp.get("choices") or [{}])[0]).get("message") or {}
        messages.append(final_msg)
    return AgentResult(
        messages=messages,
        tool_calls=calls,
        tool_results=results,
        stop_reason=stop,
        tokens_in=tokens_in_total,
        tokens_out=tokens_out_total,
        actor=actor,
        receipts=receipts,
    )
