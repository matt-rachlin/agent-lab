"""BDI body (skeleton): one step of belief-desire-intention deliberation.

Single step shape:
    update_beliefs(observation) → revise_desires() → commit_intention() → act()

This is a *skeleton*. A real BDI runtime maintains plan libraries, goal
prioritization, and a full deliberation loop — none of that is here. The body
DOES drive the model through one bounded turn-budget pass over the three
mutation tools, parses the model's final action choice, and returns the
post-step state.

# TODO(bdi): wire a proper BDI deliberation runtime (plan library, goal
# arbitration, commitment policy) when EXP for it is registered.
"""

from __future__ import annotations

import copy
import json
from typing import Any

from lab.bodies._verifier_wiring import VERIFIER_STAGE, assert_verifier_wired, verify_emission
from lab.bodies.bdi.tools import bdi_tool_list
from lab.core.settings import get_settings
from lab.platform.agent_runtime import Tool, run_agent
from lab.platform.composition import Verdict, VerifierBackend

_PIPELINE_STAGES = ["bdi", VERIFIER_STAGE]

_SYSTEM = """You are the lab's Belief/Desire/Intention agent. One observation
arrives; you take ONE step.

Method:
1. Call update_belief(key, value) for each new fact you learn from the
   observation. Existing beliefs you do not update remain unchanged.
2. Call add_desire(goal) for any goal the observation reveals or refines.
3. Call commit_intention(plan) ONCE to commit a single plan that pursues one
   of your desires given current beliefs. plan must be a dict with at least
   {"action": "...", "rationale": "..."}.
4. Write a final assistant message in JSON form:
   {"action": "<single concrete action>", "rationale": "..."}

Be terse. Do not deliberate forever — one step, one action."""


def bdi_tools(state: dict[str, Any]) -> list[Tool]:
    """Public alias around ``bdi_tool_list``."""
    return bdi_tool_list(state)


def _final_action(messages: list[dict[str, Any]]) -> dict[str, Any]:
    """Parse the last assistant message as ``{action, rationale}``.

    Non-JSON output is wrapped as ``{"action": <raw>, "rationale": ""}`` so the
    body always returns the documented action shape.
    """
    raw = ""
    for msg in reversed(messages):
        if msg.get("role") != "assistant":
            continue
        content = msg.get("content")
        if isinstance(content, str) and content.strip() and not msg.get("tool_calls"):
            raw = content.strip()
            break
    if not raw:
        return {"action": "", "rationale": ""}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {"action": raw, "rationale": ""}
    if not isinstance(parsed, dict):
        return {"action": raw, "rationale": ""}
    return {
        "action": parsed.get("action", ""),
        "rationale": parsed.get("rationale", ""),
    }


def _intention_verifier_backend(intentions: list[dict[str, Any]]) -> VerifierBackend:
    """Require the emitted action to match the last committed intention."""

    def backend(claim: str, _context: str) -> Verdict:
        expected = intentions[-1].get("action") if intentions else None
        valid = isinstance(expected, str) and bool(expected) and claim == expected
        return Verdict(valid=valid, reason=f"last committed action={expected!r}")

    return backend


def step(
    *,
    observation: str,
    prior_state: dict[str, Any] | None = None,
    model: str = "qwen3-4b-ft-toolcall-q4-latest",
    max_tool_calls: int = 8,
    timeout: int = 60,
    num_ctx: int | None = None,
    litellm_key: str | None = None,
) -> dict[str, Any]:
    """Take one BDI step on `observation` given `prior_state`.

    `prior_state` is deep-copied before the run so the caller's dict is never
    mutated in place. The post-step state is returned alongside the action.

    Read-only auth: ``allow_side_effects={read}`` — the three tools mutate the
    body's in-memory state dict; no filesystem or network egress. Returns
    ``{beliefs, desires, intentions, action, tool_calls, stop}``.
    """
    assert_verifier_wired(body_name="bdi", stages=_PIPELINE_STAGES)
    state: dict[str, Any] = copy.deepcopy(prior_state) if prior_state else {}
    settings = get_settings()
    tools = bdi_tools(state)
    user = (
        f"Observation: {observation}\n\n"
        f"Prior beliefs: {json.dumps(state.get('beliefs') or {})}\n"
        f"Prior desires: {json.dumps(state.get('desires') or [])}\n"
        f"Prior intentions: {json.dumps(state.get('intentions') or [])}\n\n"
        "Take one BDI step. Update beliefs, revise desires, commit one intention,"
        " then write the action JSON."
    )
    res = run_agent(
        settings=settings,
        litellm_key=litellm_key or settings.litellm_key,
        model=model,
        system=_SYSTEM,
        user=user,
        tools=tools,
        actor="bdi",
        allow_side_effects={"read"},
        max_turns=max_tool_calls,
        max_tool_calls=max_tool_calls,
        force_final_message=True,  # Codex: reserve a forced final turn so exhausting the tool budget still yields a plan/action, not an empty result
        timeout=timeout,
        num_ctx=num_ctx,
    )
    action = _final_action(res.messages)
    intentions = list(state.get("intentions") or [])
    verdict = verify_emission(
        backend=_intention_verifier_backend(intentions),
        claim=str(action.get("action") or ""),
    )
    return {
        "beliefs": dict(state.get("beliefs") or {}),
        "desires": list(state.get("desires") or []),
        "intentions": intentions,
        "action": action,
        "tool_calls": res.tool_calls,
        "stop": res.stop_reason,
        "verifier_verdict": verdict,
    }
