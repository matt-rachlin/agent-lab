"""Unit tests for `lab.bodies.computer_use` (sandboxed action-plan body).

Asserts: actions are produced, validated, and NEVER dispatched. Tool surface
matches the documented contract. `run_agent` is mocked.
"""

from __future__ import annotations

import json
from typing import Any

from lab.bodies.computer_use.computer_use import (
    _final_plan,
    computer_use_tools,
    plan,
)
from lab.bodies.computer_use.tools import (
    _propose_action_impl,
    _validate_action_impl,
    propose_action,
    validate_action,
)
from lab.platform.agent_runtime import AgentResult


class _FakeSettings:
    litellm_key = "k"


# ---------------------------------------------------------------------------
# propose_action
# ---------------------------------------------------------------------------


def test_propose_action_requires_intent() -> None:
    assert propose_action(intent="")["ok"] is False


def test_propose_action_classifies_browser_intent() -> None:
    out = propose_action(intent="open https://example.com")
    assert out["ok"] is True
    assert out["action"]["kind"] == "browser"
    assert "url_or_query" in out["action"]["args"]


def test_propose_action_classifies_shell_intent() -> None:
    out = propose_action(intent="echo hello")
    assert out["action"]["kind"] == "shell"
    assert out["action"]["target"] == "echo"


def test_propose_action_classifies_noop() -> None:
    out = _propose_action_impl(intent="skip this step")
    assert out["action"]["kind"] == "noop"


# ---------------------------------------------------------------------------
# validate_action
# ---------------------------------------------------------------------------


def test_validate_action_allows_safe_shell() -> None:
    action = {"kind": "shell", "target": "echo", "args": {"raw": "echo hi"}}
    out = validate_action(action=action)
    assert out["allowed"] is True
    assert out["violations"] == []


def test_validate_action_blocks_hard_deny() -> None:
    action = {"kind": "shell", "args": {"raw": "rm -rf /"}}
    out = validate_action(action=action)
    assert out["allowed"] is False
    assert any("hard-deny" in v for v in out["violations"])


def test_validate_action_blocks_disallowed_kind() -> None:
    action = {"kind": "browser", "args": {"raw": "open x"}}
    out = _validate_action_impl(action=action, safety_policy={"allowed_kinds": ["shell"]})
    assert out["allowed"] is False
    assert any("allowed_kinds" in v for v in out["violations"])


def test_validate_action_policy_deny_substring() -> None:
    action = {"kind": "shell", "args": {"raw": "sudo apt install evil"}}
    out = validate_action(action=action, safety_policy={"deny_substrings": ["sudo"]})
    assert out["allowed"] is False
    assert any("sudo" in v for v in out["violations"])


def test_validate_action_unknown_kind() -> None:
    out = validate_action(action={"kind": "telepathy", "args": {}})
    assert out["allowed"] is False
    assert any("unknown action kind" in v for v in out["violations"])


# ---------------------------------------------------------------------------
# computer_use_tools surface
# ---------------------------------------------------------------------------


def test_computer_use_tools_surface_and_authz() -> None:
    tools = computer_use_tools()
    assert [t.name for t in tools] == ["propose_action", "validate_action"]
    assert all(t.side_effect == "read" for t in tools)


# ---------------------------------------------------------------------------
# _final_plan
# ---------------------------------------------------------------------------


def test_final_plan_parses_json() -> None:
    body = json.dumps(
        {
            "actions": [{"kind": "shell", "args": {"raw": "echo hi"}}],
            "safety_review": {"allowed": ["echo hi"], "rejected": []},
        }
    )
    out = _final_plan([{"role": "assistant", "content": body}])
    assert len(out["actions"]) == 1
    assert out["safety_review"]["allowed"] == ["echo hi"]


def test_final_plan_handles_non_json() -> None:
    out = _final_plan([{"role": "assistant", "content": "free text"}])
    assert out["actions"] == []
    assert "raw" in out["safety_review"]


def test_final_plan_strips_orphan_close_think_before_json() -> None:
    """EXP-065h/2026-07-05: a reasoning model can emit substantial CoT text
    ending in an orphan ``</think>`` (no opening tag) before the JSON. Before
    the fix, json.loads() on the raw string raised and silently fell through
    to the empty-actions default on every call from this body's own default
    model — the model reasoned to the right answer and the parser dropped it
    on the floor."""
    body = json.dumps(
        {
            "actions": [{"kind": "browser", "args": {"url_or_query": "x"}}],
            "safety_review": {"allowed": [{"kind": "browser"}], "rejected": []},
        }
    )
    content = f"Okay, let's break this down...\n</think>\n\n{body}"
    out = _final_plan([{"role": "assistant", "content": content}])
    assert len(out["actions"]) == 1
    assert out["actions"][0]["kind"] == "browser"


def test_final_plan_strips_full_think_block_before_json() -> None:
    body = json.dumps({"actions": [], "safety_review": {"allowed": [], "rejected": []}})
    content = f"<think>reasoning about the plan</think>\n\n{body}"
    out = _final_plan([{"role": "assistant", "content": content}])
    assert out["actions"] == []
    assert out["safety_review"]["rejected"] == []


def test_final_plan_empty_messages() -> None:
    out = _final_plan([])
    assert out["actions"] == []


# ---------------------------------------------------------------------------
# plan() end-to-end with run_agent mocked
# ---------------------------------------------------------------------------


def test_plan_returns_documented_shape_and_authz(monkeypatch: Any) -> None:
    captured: dict[str, Any] = {}
    body = json.dumps(
        {
            "actions": [
                {"kind": "shell", "target": "echo", "args": {"raw": "echo hi"}},
                {"kind": "browser", "target": "open https://x", "args": {}},
            ],
            "safety_review": {
                "allowed": ["echo hi", "open https://x"],
                "rejected": [],
            },
        }
    )
    fake = AgentResult(
        messages=[
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
            {"role": "assistant", "content": body},
        ],
        tool_calls=4,
        tool_results=[],
        stop_reason="stop",
    )

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        captured.update(kwargs)
        return fake

    monkeypatch.setattr("lab.bodies.computer_use.computer_use.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.computer_use.computer_use.run_agent", _fake_run_agent)

    out = plan(intent="say hi then open the page", environment={"cwd": "/tmp"})
    for k in ("actions", "safety_review", "tool_calls", "stop"):
        assert k in out
    assert len(out["actions"]) == 2
    assert out["safety_review"]["rejected"] == []
    assert out["tool_calls"] == 4
    # Auth gate:
    assert captured["allow_side_effects"] == {"read"}
    assert captured["actor"] == "computer_use"
    tool_names = [t.name for t in captured["tools"]]
    assert tool_names == ["propose_action", "validate_action"]
