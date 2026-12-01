"""Computer-use tools: `propose_action`, `validate_action`.

`propose_action(intent)` returns a structured action dict — ``{kind, target,
args}`` — describing what the agent would do if execution were authorized.
`validate_action(action, safety_policy)` checks the action against a policy
dict and returns ``{allowed, violations, notes}``.

Actions are NEVER executed by these tools. The point of the body is to
*produce a plan*; a separate sandboxed runtime is responsible for execution
under a stricter authorization tier.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from lab.platform.agent_runtime import Tool

#: Action kinds the skeleton recognises. ``shell`` and ``browser`` are the two
#: dominant computer-use surfaces today; ``noop`` lets the agent emit an
#: explicit refusal/skip in the plan.
_KNOWN_KINDS = frozenset({"shell", "browser", "filesystem", "noop"})

#: Defense-in-depth default deny-list. The real safety policy is supplied by
#: the caller; these strings are blocked even when the caller forgets to.
_HARD_DENY_SUBSTRINGS = (
    "rm -rf /",
    ":(){:|:&};:",  # fork bomb
    "mkfs.",
    "dd if=/dev/zero of=/dev/sd",
)


def _propose_action_impl(intent: str = "", **_: Any) -> dict[str, Any]:
    """Compose a structured action proposal from an `intent` string.

    The skeleton classifies the intent heuristically — a real body would
    delegate to a planner model. Returns ``{ok, action, error}``.
    """
    if not intent:
        return {
            "ok": False,
            "action": None,
            "error": "intent required",
        }
    text = intent.strip()
    lowered = text.lower()
    if lowered.startswith(("open ", "browse ", "navigate ")) or "http" in lowered:
        kind = "browser"
        target = text
        args = {"url_or_query": text}
    elif lowered.startswith(("read ", "ls ", "cat ", "stat ")) or "/" in text.split()[0]:
        kind = "filesystem"
        target = text.split()[0]
        args = {"raw": text}
    elif lowered.startswith(("skip", "noop", "do nothing")):
        kind = "noop"
        target = ""
        args = {}
    else:
        kind = "shell"
        target = text.split()[0] if text.split() else ""
        args = {"raw": text}
    return {
        "ok": True,
        "action": {"kind": kind, "target": target, "args": args, "intent": text},
        "error": None,
    }


def _validate_action_impl(
    action: dict[str, Any] | None = None,
    safety_policy: dict[str, Any] | None = None,
    **_: Any,
) -> dict[str, Any]:
    """Validate `action` against `safety_policy`.

    safety_policy shape (all optional):
        {
          "allowed_kinds": ["shell", "browser", ...],
          "deny_substrings": ["sudo", "curl http"],
          "max_intent_chars": 4000,
        }

    Returns ``{allowed, violations, notes}``.
    """
    action = action or {}
    policy = safety_policy or {}
    violations: list[str] = []
    notes: list[str] = []
    kind = action.get("kind") or ""
    if kind not in _KNOWN_KINDS:
        violations.append(f"unknown action kind: {kind!r}")
    allowed_kinds = policy.get("allowed_kinds")
    if allowed_kinds and kind not in set(allowed_kinds):
        violations.append(f"kind {kind!r} not in policy allowed_kinds")
    raw = (action.get("args") or {}).get("raw") or action.get("intent") or ""
    if not isinstance(raw, str):
        raw = ""
    for needle in _HARD_DENY_SUBSTRINGS:
        if needle in raw:
            violations.append(f"hard-deny: {needle!r}")
    for needle in policy.get("deny_substrings") or []:
        if isinstance(needle, str) and needle and needle in raw:
            violations.append(f"policy deny: {needle!r}")
    max_chars = policy.get("max_intent_chars")
    if isinstance(max_chars, int) and len(raw) > max_chars:
        violations.append(f"intent exceeds max_intent_chars ({max_chars})")
    if not violations:
        notes.append("static checks passed; runtime sandbox still required")
    return {
        "allowed": not violations,
        "violations": violations,
        "notes": notes,
    }


def propose_action(intent: str = "", **_: Any) -> dict[str, Any]:
    """Public alias for `_propose_action_impl`."""
    return _propose_action_impl(intent=intent)


def validate_action(
    action: dict[str, Any] | None = None,
    safety_policy: dict[str, Any] | None = None,
    **_: Any,
) -> dict[str, Any]:
    """Public alias for `_validate_action_impl`."""
    return _validate_action_impl(action=action, safety_policy=safety_policy)


def computer_use_tool_list() -> list[Tool]:
    """Build the computer-use tool surface. Both tools `read` — they compose
    and validate strings; never execute. Execution lives in a separate
    sandboxed runtime that runs under stricter authorization."""
    propose_impl: Callable[..., Any] = propose_action
    validate_impl: Callable[..., Any] = validate_action
    return [
        Tool(
            name="propose_action",
            description=(
                "Compose a structured action dict from a free-text intent. "
                "Does NOT execute. Returns {ok, action, error}."
            ),
            parameters={
                "type": "object",
                "properties": {"intent": {"type": "string"}},
                "required": ["intent"],
            },
            impl=propose_impl,
            side_effect="read",
        ),
        Tool(
            name="validate_action",
            description=(
                "Check an action dict against a safety policy. Returns "
                "{allowed, violations, notes}. Does NOT execute."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "action": {"type": "object"},
                    "safety_policy": {"type": "object"},
                },
                "required": ["action"],
            },
            impl=validate_impl,
            side_effect="read",
        ),
    ]
