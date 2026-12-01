"""Unit tests for the ADR-026 kill switch + budget gate in run_agent.

Before this wiring, ``control.is_killed`` / ``control.budget_exceeded`` had
ZERO call sites (2026-07-10 review, Testing #4). These tests assert the turn
loop consults both each turn and stops cleanly with the recorded reason.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from lab.platform import agent_runtime
from lab.platform.agent_runtime import run_agent


@dataclass
class _FakeSettings:
    litellm_url: str = "http://test-proxy:4000"


def _msg(content: str = "done") -> dict[str, Any]:
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


def _run(
    monkeypatch: pytest.MonkeyPatch, *, killed: tuple[bool, str | None], over_budget: bool
) -> Any:
    audit: list[dict[str, Any]] = []
    lm_calls: list[Any] = []

    def _lm(**kw: Any) -> tuple[dict[str, Any], int]:
        lm_calls.append(kw)
        return _msg(), 1

    monkeypatch.setattr(agent_runtime, "is_killed", lambda: killed)
    monkeypatch.setattr(agent_runtime, "budget_exceeded", lambda: over_budget)
    monkeypatch.setattr(agent_runtime, "call_litellm_chat", _lm)
    monkeypatch.setattr(agent_runtime, "record_action", lambda **kw: audit.append(kw) or "")
    res = run_agent(
        settings=_FakeSettings(),  # type: ignore[arg-type]
        litellm_key="k",
        model="m",  # non-harness -> would hit the (patched) fallback
        system="s",
        user="u",
        tools=[],
        max_turns=5,
    )
    return res, audit, lm_calls


def test_kill_switch_stops_loop_before_any_lm_call(monkeypatch: pytest.MonkeyPatch) -> None:
    res, audit, lm_calls = _run(monkeypatch, killed=(True, "manual stop"), over_budget=False)
    assert res.stop_reason == "killed"
    assert lm_calls == []  # never dispatched a turn
    assert any(a["action"] == "run_agent_killed" for a in audit)
    killed_row = next(a for a in audit if a["action"] == "run_agent_killed")
    assert killed_row["args"]["reason"] == "manual stop"


def test_budget_exceeded_stops_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    res, audit, lm_calls = _run(monkeypatch, killed=(False, None), over_budget=True)
    assert res.stop_reason == "budget_exceeded"
    assert lm_calls == []
    assert any(a["action"] == "run_agent_budget_exceeded" for a in audit)


def test_not_killed_under_budget_runs_normally(monkeypatch: pytest.MonkeyPatch) -> None:
    res, _audit, lm_calls = _run(monkeypatch, killed=(False, None), over_budget=False)
    assert res.stop_reason == "stop"
    assert len(lm_calls) == 1  # one turn, model emitted a final text message


def test_control_check_fail_open_on_db_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """A Postgres-down error in the control check must NOT freeze the agent —
    fail-open: the loop proceeds (the kill switch is a safety override, not the
    fail-closed spend-authority check)."""

    def _boom() -> tuple[bool, str | None]:
        raise RuntimeError("postgres down")

    audit: list[dict[str, Any]] = []
    lm_calls: list[Any] = []
    monkeypatch.setattr(agent_runtime, "is_killed", _boom)
    monkeypatch.setattr(agent_runtime, "budget_exceeded", lambda: False)
    monkeypatch.setattr(
        agent_runtime, "call_litellm_chat", lambda **kw: (lm_calls.append(kw), (_msg(), 1))[1]
    )
    monkeypatch.setattr(agent_runtime, "record_action", lambda **kw: audit.append(kw) or "")
    res = run_agent(
        settings=_FakeSettings(),  # type: ignore[arg-type]
        litellm_key="k",
        model="m",
        system="s",
        user="u",
        tools=[],
        max_turns=3,
    )
    assert res.stop_reason == "stop"
    assert len(lm_calls) == 1
