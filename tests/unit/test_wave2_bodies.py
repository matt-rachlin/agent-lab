"""Unit tests for 3 of the wave-2 bodies: chain_of_agents, mixture_of_agents,
plan_then_execute. (self_discover was archived 2026-07-04 — ADR-055.)

Same pattern as prior body tests — monkeypatch run_agent at each body's
import site and verify the stage wiring + result shape."""

from __future__ import annotations

from typing import Any

import pytest

from lab.bodies.chain_of_agents.body import (
    ChainOfAgentsAnswer,
    _chunk_text,
    chain_of_agents,
)
from lab.bodies.mixture_of_agents.body import MoAResult, mixture_of_agents
from lab.bodies.plan_then_execute.body import (
    PlanThenExecuteResult,
    _parse_plan,
    plan_then_execute,
)
from lab.platform.agent_runtime import AgentResult


class _FakeSettings:
    litellm_key = "k"


def _mk(text: str) -> AgentResult:
    return AgentResult(
        messages=[{"role": "assistant", "content": text}],
        tool_calls=0,
        tool_results=[],
        stop_reason="stop",
    )


# ---------------------------------------------------------------------------
# chain_of_agents
# ---------------------------------------------------------------------------


def test_chunk_text_paragraph_boundary() -> None:
    """Splits on paragraph boundaries when possible."""
    text = "para a\n\npara b\n\npara c"
    chunks = _chunk_text(text, chunk_chars=10)
    assert len(chunks) >= 2
    assert "".join(chunks).replace("\n\n", "") == "para apara bpara c".replace("\n\n", "")


def test_chain_of_agents_runs_workers_then_manager(monkeypatch: pytest.MonkeyPatch) -> None:
    """3 chunks → 3 worker calls + 1 manager call. Final answer comes from manager."""
    actors: list[str] = []

    def _fake(**kwargs: Any) -> AgentResult:
        actor = str(kwargs.get("actor"))
        actors.append(actor)
        if actor == "chain_of_agents_worker":
            return _mk("updated summary")
        return _mk("manager answer")

    monkeypatch.setattr("lab.bodies.chain_of_agents.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.chain_of_agents.body.run_agent", _fake)

    long_source = "para1\n\npara2\n\npara3\n\npara4"
    out = chain_of_agents(question="Q", source_text=long_source, chunk_chars=10)
    assert isinstance(out, ChainOfAgentsAnswer)
    assert out.chunk_count >= 2
    # One worker call per chunk + one manager call.
    assert actors.count("chain_of_agents_manager") == 1
    assert actors.count("chain_of_agents_worker") == out.chunk_count
    assert out.final_answer == "manager answer"


def test_chain_of_agents_empty_source_short_circuits(monkeypatch: pytest.MonkeyPatch) -> None:
    """Empty source returns a canned message without invoking run_agent."""
    called = {"n": 0}

    def _fake(**_: Any) -> AgentResult:
        called["n"] += 1
        return _mk("never")

    monkeypatch.setattr("lab.bodies.chain_of_agents.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.chain_of_agents.body.run_agent", _fake)

    out = chain_of_agents(question="Q", source_text="")
    assert called["n"] == 0
    assert "empty source" in out.final_answer
    assert out.chunk_count == 0


# ---------------------------------------------------------------------------
# mixture_of_agents
# ---------------------------------------------------------------------------


def test_mixture_of_agents_layers_capped_at_three(monkeypatch: pytest.MonkeyPatch) -> None:
    """layers=10 is clamped to 3 (MARS / SPRT-debate finding)."""
    actor_calls: dict[str, int] = {}

    def _fake(**kwargs: Any) -> AgentResult:
        actor = str(kwargs.get("actor"))
        actor_calls[actor] = actor_calls.get(actor, 0) + 1
        return _mk("proposal" if "proposer" in actor else "aggregated")

    monkeypatch.setattr("lab.bodies.mixture_of_agents.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.mixture_of_agents.body.run_agent", _fake)

    out = mixture_of_agents(prompt="Q", proposer_models=["m1", "m2"], layers=10)
    assert isinstance(out, MoAResult)
    assert out.layers_run == 3  # clamped
    # 3 layers x 2 proposers = 6 proposer calls + 3 aggregator calls.
    assert sum(actor_calls.get(f"moa_proposer_layer{i}", 0) for i in range(3)) == 6
    assert sum(actor_calls.get(f"moa_aggregator_layer{i}", 0) for i in range(3)) == 3
    assert out.final_answer == "aggregated"


def test_mixture_of_agents_empty_proposer_pool_short_circuits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called = {"n": 0}

    def _fake(**_: Any) -> AgentResult:
        called["n"] += 1
        return _mk("never")

    monkeypatch.setattr("lab.bodies.mixture_of_agents.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.mixture_of_agents.body.run_agent", _fake)

    out = mixture_of_agents(prompt="Q", proposer_models=[])
    assert called["n"] == 0
    assert "empty proposer pool" in out.final_answer


def test_mixture_of_agents_aggregator_sees_all_proposals(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The aggregator's user message should contain all proposer outputs from
    its layer for re-synthesis."""
    captured_aggregator_user: list[str] = []
    proposer_count = {"n": 0}

    def _fake(**kwargs: Any) -> AgentResult:
        actor = str(kwargs.get("actor"))
        if "proposer" in actor:
            proposer_count["n"] += 1
            return _mk(f"proposal-{proposer_count['n']}")
        captured_aggregator_user.append(str(kwargs.get("user") or ""))
        return _mk("aggregated")

    monkeypatch.setattr("lab.bodies.mixture_of_agents.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.mixture_of_agents.body.run_agent", _fake)

    mixture_of_agents(prompt="Q", proposer_models=["m1", "m2", "m3"], layers=1)
    assert any("proposal-1" in u for u in captured_aggregator_user)
    assert any("proposal-3" in u for u in captured_aggregator_user)


# ---------------------------------------------------------------------------
# plan_then_execute
# ---------------------------------------------------------------------------


def test_parse_plan_happy() -> None:
    raw = '{"steps": [{"id": "s1", "instruction": "do A"}, {"id": "s2", "instruction": "do B"}]}'
    steps, ok = _parse_plan(raw)
    assert ok is True
    assert len(steps) == 2
    assert steps[0]["id"] == "s1"


def test_parse_plan_total_failure() -> None:
    steps, ok = _parse_plan("not json")
    assert ok is False
    assert steps == []


def test_plan_then_execute_full_pipeline(monkeypatch: pytest.MonkeyPatch) -> None:
    """Planner emits 2 steps; executor runs each; synthesizer combines."""
    plan_json = (
        '{"steps": [{"id": "s1", "instruction": "find X"}, {"id": "s2", "instruction": "find Y"}]}'
    )
    actor_calls: dict[str, int] = {}

    def _fake(**kwargs: Any) -> AgentResult:
        actor = str(kwargs.get("actor"))
        actor_calls[actor] = actor_calls.get(actor, 0) + 1
        if actor == "plan_then_execute_planner":
            return _mk(plan_json)
        if actor == "plan_then_execute_executor":
            return _mk(f"executed step {actor_calls[actor]}")
        if actor == "plan_then_execute_synthesizer":
            user = str(kwargs.get("user") or "")
            assert "executed step 1" in user
            assert "executed step 2" in user
            return _mk("unified answer")
        raise AssertionError(actor)

    monkeypatch.setattr("lab.bodies.plan_then_execute.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.plan_then_execute.body.run_agent", _fake)

    out = plan_then_execute(task="task")
    assert isinstance(out, PlanThenExecuteResult)
    assert out.plan_parse_ok is True
    assert len(out.steps) == 2
    assert out.steps[0].step_id == "s1"
    assert actor_calls.get("plan_then_execute_executor") == 2
    assert out.final_answer == "unified answer"


def test_plan_then_execute_planner_failure_short_circuits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If planner returns garbage, no executor / synthesizer runs."""

    def _fake(**kwargs: Any) -> AgentResult:
        actor = str(kwargs.get("actor"))
        if actor == "plan_then_execute_planner":
            return _mk("hi there I'm a planner and I refuse JSON")
        raise AssertionError("executor/synthesizer must not be called on parse failure")

    monkeypatch.setattr("lab.bodies.plan_then_execute.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.plan_then_execute.body.run_agent", _fake)

    out = plan_then_execute(task="x")
    assert out.plan_parse_ok is False
    assert "planner failed" in out.final_answer
