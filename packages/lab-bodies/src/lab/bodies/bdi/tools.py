"""BDI tools — `update_belief`, `add_desire`, `commit_intention`.

The tools operate on a mutable state dict bound via the closure factory
``bdi_tool_list(state)``. Mirrors the analyst/verifier closure pattern: tool
impls keep the kwargs-only signature the runtime expects while state is held
out-of-band rather than threaded through ``run_agent``'s ``extra``.

State shape:
    {
        "beliefs": dict[str, Any],     # facts the agent knows
        "desires": list[str],          # goals (deduped by string equality)
        "intentions": list[dict],      # committed plans, FIFO queue
    }
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from lab.platform.agent_runtime import Tool


def _ensure_state(state: dict[str, Any]) -> None:
    """Defensive: backfill missing top-level keys with empty containers."""
    state.setdefault("beliefs", {})
    state.setdefault("desires", [])
    state.setdefault("intentions", [])


def update_belief(state: dict[str, Any], key: str, value: Any) -> dict[str, Any]:
    """Add or overwrite a single belief. Returns the updated belief view."""
    _ensure_state(state)
    if not key:
        return {"ok": False, "error": "key required"}
    state["beliefs"][key] = value
    return {"ok": True, "beliefs": dict(state["beliefs"])}


def add_desire(state: dict[str, Any], goal: str) -> dict[str, Any]:
    """Append a goal to desires (deduped). Returns the updated list."""
    _ensure_state(state)
    if not goal:
        return {"ok": False, "error": "goal required"}
    if goal not in state["desires"]:
        state["desires"].append(goal)
    return {"ok": True, "desires": list(state["desires"])}


def commit_intention(state: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    """Commit a structured plan to the intention queue. Returns the queue."""
    _ensure_state(state)
    if not isinstance(plan, dict) or not plan:
        return {"ok": False, "error": "plan must be a non-empty dict"}
    state["intentions"].append(plan)
    return {"ok": True, "intentions": list(state["intentions"])}


def _make_update_belief_impl(state: dict[str, Any]) -> Callable[..., dict[str, Any]]:
    def impl(key: str = "", value: Any = None, **_: Any) -> dict[str, Any]:
        return update_belief(state, key, value)

    return impl


def _make_add_desire_impl(state: dict[str, Any]) -> Callable[..., dict[str, Any]]:
    def impl(goal: str = "", **_: Any) -> dict[str, Any]:
        return add_desire(state, goal)

    return impl


def _make_commit_intention_impl(state: dict[str, Any]) -> Callable[..., dict[str, Any]]:
    def impl(plan: dict[str, Any] | None = None, **_: Any) -> dict[str, Any]:
        return commit_intention(state, plan or {})

    return impl


def bdi_tool_list(state: dict[str, Any]) -> list[Tool]:
    """Bind ``state`` into the three BDI tools via closure. All three are
    ``read`` side-effect — they mutate in-memory state owned by the body, not
    the outside world. ADR-013 reserves ``write_local`` for filesystem writes,
    which we do not perform here.
    """
    _ensure_state(state)
    return [
        Tool(
            name="update_belief",
            description=(
                "Add or overwrite a single belief in the agent's working state. "
                "Returns the updated beliefs dict."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "value": {"description": "Any JSON value."},
                },
                "required": ["key", "value"],
            },
            impl=_make_update_belief_impl(state),
            side_effect="read",
        ),
        Tool(
            name="add_desire",
            description=(
                "Append a goal to the desires list. Deduped by string equality. "
                "Returns the updated desires list."
            ),
            parameters={
                "type": "object",
                "properties": {"goal": {"type": "string"}},
                "required": ["goal"],
            },
            impl=_make_add_desire_impl(state),
            side_effect="read",
        ),
        Tool(
            name="commit_intention",
            description=(
                "Commit a structured plan dict to the intention queue (FIFO). "
                "Returns the updated intentions list."
            ),
            parameters={
                "type": "object",
                "properties": {"plan": {"type": "object"}},
                "required": ["plan"],
            },
            impl=_make_commit_intention_impl(state),
            side_effect="read",
        ),
    ]
