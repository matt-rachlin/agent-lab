"""Unit tests for `lab.bodies.bdi` (Belief/Desire/Intention skeleton)."""

from __future__ import annotations

from typing import Any

from lab.bodies.bdi.bdi import _final_action, step
from lab.bodies.bdi.tools import (
    add_desire,
    bdi_tool_list,
    commit_intention,
    update_belief,
)
from lab.platform.agent_runtime import AgentResult


class _FakeSettings:
    litellm_key = "k"


# ---------------------------------------------------------------------------
# tools — direct mutation
# ---------------------------------------------------------------------------


def test_update_belief_writes_to_state() -> None:
    state: dict[str, Any] = {}
    r = update_belief(state, "sky", "blue")
    assert r["ok"] is True
    assert state["beliefs"] == {"sky": "blue"}


def test_update_belief_requires_key() -> None:
    state: dict[str, Any] = {}
    assert update_belief(state, "", "x")["ok"] is False


def test_add_desire_dedupes() -> None:
    state: dict[str, Any] = {"desires": ["ship-it"]}
    add_desire(state, "ship-it")
    add_desire(state, "test-it")
    assert state["desires"] == ["ship-it", "test-it"]


def test_commit_intention_requires_dict() -> None:
    state: dict[str, Any] = {}
    assert commit_intention(state, {})["ok"] is False
    r = commit_intention(state, {"action": "x"})
    assert r["ok"] is True
    assert state["intentions"] == [{"action": "x"}]


# ---------------------------------------------------------------------------
# bdi_tool_list — closure surface + auth
# ---------------------------------------------------------------------------


def test_bdi_tool_list_surface_and_authz() -> None:
    state: dict[str, Any] = {}
    tools = bdi_tool_list(state)
    assert [t.name for t in tools] == ["update_belief", "add_desire", "commit_intention"]
    assert all(t.side_effect == "read" for t in tools)


def test_bdi_tool_closures_mutate_shared_state() -> None:
    state: dict[str, Any] = {}
    tools = bdi_tool_list(state)
    by_name = {t.name: t for t in tools}
    by_name["update_belief"].impl(key="weather", value="rain")
    by_name["add_desire"].impl(goal="bring-umbrella")
    by_name["commit_intention"].impl(plan={"action": "open-umbrella"})
    assert state["beliefs"] == {"weather": "rain"}
    assert state["desires"] == ["bring-umbrella"]
    assert state["intentions"] == [{"action": "open-umbrella"}]


# ---------------------------------------------------------------------------
# _final_action
# ---------------------------------------------------------------------------


def test_final_action_parses_json() -> None:
    msgs = [
        {"role": "assistant", "content": '{"action": "go", "rationale": "because"}'},
    ]
    a = _final_action(msgs)
    assert a == {"action": "go", "rationale": "because"}


def test_final_action_falls_back_to_raw() -> None:
    msgs = [{"role": "assistant", "content": "just go"}]
    a = _final_action(msgs)
    assert a["action"] == "just go"
    assert a["rationale"] == ""


def test_final_action_empty() -> None:
    a = _final_action([])
    assert a == {"action": "", "rationale": ""}


# ---------------------------------------------------------------------------
# step() end-to-end with run_agent mocked
# ---------------------------------------------------------------------------


def test_step_returns_documented_shape_and_authz(monkeypatch: Any) -> None:
    captured: dict[str, Any] = {}
    fake = AgentResult(
        messages=[
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
            {
                "role": "assistant",
                "content": '{"action": "open-umbrella", "rationale": "rain"}',
            },
        ],
        tool_calls=3,
        tool_results=[],
        stop_reason="stop",
    )

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        captured.update(kwargs)
        # Simulate the model mutating state via the closure-bound tools so the
        # returned state reflects post-step values.
        tools = {t.name: t for t in kwargs["tools"]}
        tools["update_belief"].impl(key="weather", value="rain")
        tools["add_desire"].impl(goal="stay-dry")
        tools["commit_intention"].impl(plan={"action": "open-umbrella"})
        return fake

    monkeypatch.setattr("lab.bodies.bdi.bdi.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.bdi.bdi.run_agent", _fake_run_agent)

    prior = {"beliefs": {"day": "Tue"}, "desires": [], "intentions": []}
    out = step(observation="It started raining.", prior_state=prior)
    for k in ("beliefs", "desires", "intentions", "action", "tool_calls", "stop"):
        assert k in out
    # State reflects the simulated tool mutations + prior:
    assert out["beliefs"] == {"day": "Tue", "weather": "rain"}
    assert out["desires"] == ["stay-dry"]
    assert out["intentions"] == [{"action": "open-umbrella"}]
    assert out["action"] == {"action": "open-umbrella", "rationale": "rain"}
    assert out["tool_calls"] == 3
    # Caller's dict was not mutated.
    assert prior == {"beliefs": {"day": "Tue"}, "desires": [], "intentions": []}
    # Auth gate:
    assert captured["allow_side_effects"] == {"read"}
    assert captured["actor"] == "bdi"
    tool_names = [t.name for t in captured["tools"]]
    assert tool_names == ["update_belief", "add_desire", "commit_intention"]
