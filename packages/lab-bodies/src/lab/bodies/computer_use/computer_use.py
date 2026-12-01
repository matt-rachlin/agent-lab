"""Computer-use body: produce an action plan, validate it, NEVER execute it.

Thin LAR caller mirroring the synthesizer/verifier pattern. Output is a list
of structured action dicts plus a safety review summarising which actions
passed validation and which were rejected.

# TODO(computer_use): wire to a sandboxed execution runtime (FastMCP /
# podman) when ADR-012 #13 backend lands. Until then, plans are returned
# but never executed by this body.
"""

from __future__ import annotations

import json
from typing import Any

from lab.bodies._common import strip_think_tags
from lab.bodies.computer_use.tools import computer_use_tool_list
from lab.core.settings import get_settings
from lab.platform.agent_runtime import Tool, run_agent

_SYSTEM = """You are the lab's computer-use PLANNER. Your job is to produce a
SEQUENCE of structured action dicts that, IF executed in a sandbox, would
fulfil the user's intent.

Method:
1. Call propose_action(intent) once per atomic step. Each call returns a
   structured action dict.
2. Call validate_action(action, safety_policy) on each proposed action.
3. Write a final JSON message:
   {"actions": [<action>, ...], "safety_review": {"allowed": [...],
   "rejected": [...]}}

You do NOT execute actions. Execution happens elsewhere under a sandboxed
runtime. If the safety policy rejects an action, drop it and continue."""


def computer_use_tools() -> list[Tool]:
    """Public alias for `computer_use_tool_list`."""
    return computer_use_tool_list()


def _final_plan(messages: list[dict[str, Any]]) -> dict[str, Any]:
    """Parse the model's final assistant message into `{actions, safety_review}`.

    Falls back to `{actions: [], safety_review: {...}}` when the model didn't
    emit JSON.
    """
    raw = ""
    for msg in reversed(messages):
        if msg.get("role") != "assistant":
            continue
        content = msg.get("content")
        if isinstance(content, str) and content.strip() and not msg.get("tool_calls"):
            raw = content.strip()
            break
    default: dict[str, Any] = {
        "actions": [],
        "safety_review": {"allowed": [], "rejected": [], "raw": raw},
    }
    if not raw:
        return default
    stripped = strip_think_tags(raw, block_ignore_case=False)
    parsed: Any = None
    for candidate in (stripped, raw):
        try:
            candidate_parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(candidate_parsed, dict):
            parsed = candidate_parsed
            break
    if parsed is None:
        return default
    actions = parsed.get("actions")
    safety = parsed.get("safety_review")
    return {
        "actions": list(actions) if isinstance(actions, list) else [],
        "safety_review": dict(safety)
        if isinstance(safety, dict)
        else {"allowed": [], "rejected": [], "raw": raw},
    }


def plan(
    *,
    intent: str,
    environment: dict[str, Any] | None = None,
    model: str = "qwen3-4b-ft-toolcall-q4-latest",
    max_tool_calls: int = 12,
    timeout: int = 90,
    num_ctx: int | None = None,
    litellm_key: str | None = None,
) -> dict[str, Any]:
    """Produce an action plan for `intent` given `environment` context.

    `environment` carries arbitrary caller-supplied state (cwd, available
    binaries, browser session id, safety_policy). It is passed verbatim in
    the user prompt; the body does not interpret it.

    Read-only: ``allow_side_effects={read}`` — every tool composes/validates
    strings. Returns ``{actions, safety_review, tool_calls, stop}``. NEVER
    executes actions.
    """
    settings = get_settings()
    env = environment or {}
    user = (
        f"Intent: {intent}\n\n"
        f"Environment: {json.dumps(env)}\n\n"
        "Plan the actions. Validate each. Return the JSON plan."
    )
    res = run_agent(
        settings=settings,
        litellm_key=litellm_key or settings.litellm_key,
        model=model,
        system=_SYSTEM,
        user=user,
        tools=computer_use_tools(),
        actor="computer_use",
        allow_side_effects={"read"},
        max_turns=max_tool_calls,
        max_tool_calls=max_tool_calls,
        force_final_message=True,  # Codex: reserve a forced final turn so exhausting the tool budget still yields a plan/action, not an empty result
        timeout=timeout,
        num_ctx=num_ctx,
    )
    parsed = _final_plan(res.messages)
    return {
        **parsed,
        "tool_calls": res.tool_calls,
        "stop": res.stop_reason,
    }
