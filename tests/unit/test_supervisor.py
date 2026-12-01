"""Unit tests for `lab.bodies.supervisor`."""

from __future__ import annotations

from typing import Any

import pytest

from lab.bodies.supervisor.body import (
    SupervisorResult,
    _parse_plan,
    supervise,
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


def test_parse_plan_happy() -> None:
    raw = (
        '{"sub_tasks": ['
        '{"specialist": "research", "sub_task": "Find facts about X."},'
        '{"specialist": "write", "sub_task": "Compose the summary."}'
        "]}"
    )
    plan = _parse_plan(raw, ["research", "write"])
    assert plan.parse_ok is True
    assert len(plan.sub_tasks) == 2
    assert plan.sub_tasks[0]["specialist"] == "research"


def test_parse_plan_filters_unknown_specialist() -> None:
    raw = (
        '{"sub_tasks": ['
        '{"specialist": "research", "sub_task": "ok"},'
        '{"specialist": "bogus", "sub_task": "no"}'
        "]}"
    )
    plan = _parse_plan(raw, ["research", "write"])
    assert plan.parse_ok is True
    assert len(plan.sub_tasks) == 1
    assert plan.sub_tasks[0]["specialist"] == "research"


def test_parse_plan_caps_at_six() -> None:
    entries = [{"specialist": "x", "sub_task": f"t{i}"} for i in range(10)]
    raw = '{"sub_tasks": ' + str(entries).replace("'", '"') + "}"
    plan = _parse_plan(raw, ["x"])
    assert len(plan.sub_tasks) == 6


def test_parse_plan_total_failure() -> None:
    plan = _parse_plan("not json at all", ["research"])
    assert plan.parse_ok is False
    assert plan.sub_tasks == []


def test_supervise_empty_registry_short_circuits(monkeypatch: pytest.MonkeyPatch) -> None:
    """No specialists → no decomposer call, no aggregator call, error message."""
    called = {"n": 0}

    def _fake(**_: Any) -> AgentResult:
        called["n"] += 1
        return _mk("(should not be called)")

    monkeypatch.setattr("lab.bodies.supervisor.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.supervisor.body.run_agent", _fake)

    out = supervise(task="anything", specialists={})
    assert isinstance(out, SupervisorResult)
    assert "no specialists registered" in out.final_answer
    assert called["n"] == 0


def test_supervise_happy_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """Decomposer returns a 2-task plan; each specialist runs; aggregator
    synthesizes. We see every sub-result and the final answer."""
    specialist_log: list[str] = []

    def _research(sub_task: str) -> str:
        specialist_log.append(f"R:{sub_task}")
        return f"facts about: {sub_task}"

    def _write(sub_task: str) -> str:
        specialist_log.append(f"W:{sub_task}")
        return f"draft: {sub_task}"

    plan_json = (
        '{"sub_tasks": ['
        '{"specialist": "research", "sub_task": "Find the facts."},'
        '{"specialist": "write", "sub_task": "Compose the summary."}'
        "]}"
    )

    def _fake(**kwargs: Any) -> AgentResult:
        actor = kwargs.get("actor")
        if actor == "supervisor_decomposer":
            return _mk(plan_json)
        if actor == "supervisor_aggregator":
            user = str(kwargs.get("user") or "")
            # Aggregator should have received both sub-results in its prompt.
            assert "facts about" in user
            assert "draft:" in user
            return _mk("unified final answer")
        raise AssertionError(f"unexpected actor: {actor}")

    monkeypatch.setattr("lab.bodies.supervisor.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.supervisor.body.run_agent", _fake)

    out = supervise(
        task="Answer a complex question.",
        specialists={"research": _research, "write": _write},
    )
    assert out.final_answer == "unified final answer"
    assert len(out.sub_results) == 2
    assert out.sub_results[0].specialist == "research"
    assert out.sub_results[0].ok is True
    assert out.sub_results[1].specialist == "write"
    assert specialist_log == ["R:Find the facts.", "W:Compose the summary."]


def test_supervise_specialist_exception_captured(monkeypatch: pytest.MonkeyPatch) -> None:
    """A specialist that raises is captured as ok=False with the error
    string surfaced in the SubTaskResult and the aggregator prompt."""

    def _bad(_: str) -> str:
        raise RuntimeError("specialist exploded")

    plan_json = '{"sub_tasks": [{"specialist": "bad", "sub_task": "do thing"}]}'

    seen_agg_user: list[str] = []

    def _fake(**kwargs: Any) -> AgentResult:
        if kwargs.get("actor") == "supervisor_decomposer":
            return _mk(plan_json)
        seen_agg_user.append(str(kwargs.get("user") or ""))
        return _mk("partial answer despite failure")

    monkeypatch.setattr("lab.bodies.supervisor.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.supervisor.body.run_agent", _fake)

    out = supervise(task="x", specialists={"bad": _bad})
    assert out.sub_results[0].ok is False
    assert "specialist exploded" in (out.sub_results[0].error or "")
    assert "[error]" in out.sub_results[0].output
    # Aggregator saw the error too.
    assert "specialist exploded" in seen_agg_user[0]
    assert out.final_answer == "partial answer despite failure"


def test_supervise_decomposer_parse_failure_aborts_before_dispatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If the decomposer returns unparseable garbage, NO specialist runs and
    the aggregator is skipped — we fail loudly with an error message that
    names the available registry."""
    dispatched: list[str] = []

    def _research(sub_task: str) -> str:
        dispatched.append(sub_task)
        return "should not be called"

    def _fake(**kwargs: Any) -> AgentResult:
        if kwargs.get("actor") == "supervisor_decomposer":
            return _mk("hi there I'm a decomposer and I refuse to JSON")
        raise AssertionError("aggregator should never be called on parse failure")

    monkeypatch.setattr("lab.bodies.supervisor.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.supervisor.body.run_agent", _fake)

    out = supervise(task="x", specialists={"research": _research})
    assert dispatched == []
    assert out.sub_results == []
    assert out.plan.parse_ok is False
    assert "no usable sub-tasks" in out.final_answer
    assert "research" in out.final_answer  # registry surfaced
