"""Unit tests for `lab.bodies.blackboard_researcher`."""

from __future__ import annotations

from typing import Any

import pytest

from lab.bodies.blackboard_researcher.body import (
    BlackboardAnswer,
    blackboard_research,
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


def test_blackboard_research_judge_terminates_on_final(monkeypatch: pytest.MonkeyPatch) -> None:
    """Investigator asks once, synthesizer writes, judge rules final on
    round 1. Run terminates with the synthesis as the final answer."""
    call_log: list[str] = []

    def _fake(**kwargs: Any) -> AgentResult:
        actor = str(kwargs.get("actor"))
        call_log.append(actor)
        if actor == "blackboard_investigator":
            return _mk('{"action": "ask", "content": "what is X?"}')
        if actor == "blackboard_synthesizer":
            return _mk("X is the thing that does Y.")
        if actor == "blackboard_judge":
            return _mk('{"verdict": "final", "reason": "supported and complete"}')
        raise AssertionError(f"unexpected actor: {actor}")

    monkeypatch.setattr("lab.bodies.blackboard_researcher.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.blackboard_researcher.body.run_agent", _fake)

    out = blackboard_research(question="Tell me about X.", max_rounds=4)
    assert isinstance(out, BlackboardAnswer)
    assert out.final_answer == "X is the thing that does Y."
    # 2 rounds: judge skips round 0, then on round 1 rules final.
    assert out.rounds_run == 2
    # Investigator + synthesizer ran twice each; judge ran only on round 1.
    assert call_log.count("blackboard_investigator") == 2
    assert call_log.count("blackboard_synthesizer") == 2
    assert call_log.count("blackboard_judge") == 1


def test_blackboard_research_judge_never_terminates_run_exhausts_max_rounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If judge always says continue, max_rounds is the cap. Final answer
    is the last synthesis on the board."""

    def _fake(**kwargs: Any) -> AgentResult:
        actor = str(kwargs.get("actor"))
        if actor == "blackboard_investigator":
            return _mk('{"action": "ask", "content": "another question"}')
        if actor == "blackboard_synthesizer":
            return _mk("interim answer")
        if actor == "blackboard_judge":
            return _mk('{"verdict": "continue", "reason": "not enough"}')
        raise AssertionError(actor)

    monkeypatch.setattr("lab.bodies.blackboard_researcher.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.blackboard_researcher.body.run_agent", _fake)

    out = blackboard_research(question="x", max_rounds=3)
    assert out.rounds_run == 3
    assert out.final_answer == "interim answer"


def test_blackboard_research_investigator_stop_short_circuits_question(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Investigator returning `stop` posts a 'no further questions' entry
    instead of a new question. Synthesizer + judge still run as normal."""

    def _fake(**kwargs: Any) -> AgentResult:
        actor = str(kwargs.get("actor"))
        if actor == "blackboard_investigator":
            return _mk('{"action": "stop", "content": ""}')
        if actor == "blackboard_synthesizer":
            return _mk("answer with no extra evidence")
        if actor == "blackboard_judge":
            return _mk('{"verdict": "final", "reason": "ok"}')
        raise AssertionError(actor)

    monkeypatch.setattr("lab.bodies.blackboard_researcher.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.blackboard_researcher.body.run_agent", _fake)

    out = blackboard_research(question="trivial Q", max_rounds=4)
    # The board should contain the "no further questions" investigator
    # entry.
    keys = [e.key for e in out.board]
    assert "investigator_done" in keys
    assert out.final_answer == "answer with no extra evidence"


def test_blackboard_research_judge_parse_failure_continues(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If the judge returns unparseable text, the controller continues
    (no false-final). Run exhausts max_rounds."""

    def _fake(**kwargs: Any) -> AgentResult:
        actor = str(kwargs.get("actor"))
        if actor == "blackboard_investigator":
            return _mk('{"action": "ask", "content": "q"}')
        if actor == "blackboard_synthesizer":
            return _mk("draft")
        if actor == "blackboard_judge":
            return _mk("this is not JSON, just prose")
        raise AssertionError(actor)

    monkeypatch.setattr("lab.bodies.blackboard_researcher.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.blackboard_researcher.body.run_agent", _fake)

    out = blackboard_research(question="x", max_rounds=2)
    assert out.rounds_run == 2  # judge parse failures don't terminate early
    # Board should contain the judge_parse_error key as audit trail.
    assert any(e.key == "judge_parse_error" for e in out.board)


def test_blackboard_research_seeds_board_with_question(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The user's question is seeded as the first board entry with author=user."""
    captured_first_board_seen: list[str] = []

    def _fake(**kwargs: Any) -> AgentResult:
        actor = str(kwargs.get("actor"))
        if actor == "blackboard_investigator" and not captured_first_board_seen:
            captured_first_board_seen.append(str(kwargs.get("user") or ""))
        return (
            _mk('{"action": "stop", "content": ""}')
            if actor == "blackboard_investigator"
            else _mk("x")
            if actor == "blackboard_synthesizer"
            else _mk('{"verdict": "final", "reason": "y"}')
        )

    monkeypatch.setattr("lab.bodies.blackboard_researcher.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.blackboard_researcher.body.run_agent", _fake)

    out = blackboard_research(question="UNIQUE_SENTINEL_Q", max_rounds=2)
    # First investigator call should have seen the user's question on the board.
    assert any("UNIQUE_SENTINEL_Q" in s for s in captured_first_board_seen)
    # Board's first entry is the seed.
    assert out.board[0].author == "user"
    assert "UNIQUE_SENTINEL_Q" in out.board[0].payload


def test_blackboard_research_specialist_crash_returns_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A run_agent exception inside any specialist becomes a captured
    error on BlackboardAnswer rather than propagating."""

    def _fake(**kwargs: Any) -> AgentResult:
        if str(kwargs.get("actor")) == "blackboard_synthesizer":
            raise RuntimeError("synth crashed")
        return _mk('{"action": "stop", "content": ""}')

    monkeypatch.setattr("lab.bodies.blackboard_researcher.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.blackboard_researcher.body.run_agent", _fake)

    out = blackboard_research(question="x", max_rounds=2)
    assert out.error is not None
    assert "synth crashed" in out.error
    assert out.error_actor == "synthesizer"
    assert out.final_answer == ""
