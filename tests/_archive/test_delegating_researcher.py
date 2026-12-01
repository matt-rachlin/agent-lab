"""Unit tests for `lab.bodies.delegating_researcher`."""

from __future__ import annotations

from typing import Any

import pytest

from lab.bodies._archive.delegating_researcher.body import (
    DelegationResult,
    _verifier_calls_from_tool_results,
    answer_with_delegation,
    default_researcher_tools,
)
from lab.platform.agent_runtime import AgentResult


class _FakeSettings:
    litellm_key = "k"


def test_verifier_calls_extraction() -> None:
    tr = [
        {"name": "web_search", "args": {"query": "x"}, "result": []},
        {
            "name": "check_citations",
            "args": {"input": "verify https://a"},
            "result": {"content": "OK", "tool_calls": 2, "stop_reason": "stop"},
        },
        {"name": "fetch_url", "args": {"url": "https://a"}, "result": {"status": 200}},
        {
            "name": "check_citations",
            "args": {"input": "verify https://b"},
            "result": {"content": "FAIL", "tool_calls": 1, "stop_reason": "stop"},
        },
    ]
    out = _verifier_calls_from_tool_results(tr)
    assert len(out) == 2
    assert out[0]["prompt"] == "verify https://a"
    assert out[1]["summary"]["content"] == "FAIL"


def test_verifier_calls_extraction_skips_non_check_citations() -> None:
    tr = [
        {"name": "web_search", "args": {}, "result": []},
        {"name": "fetch_url", "args": {}, "result": {}},
    ]
    assert _verifier_calls_from_tool_results(tr) == []


def test_answer_with_delegation_happy_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """run_agent is monkeypatched at the body's import site; the test
    verifies that the researcher's tool list includes `check_citations`
    and that the result extracts verifier_calls from tool_results."""
    captured_tool_names: list[str] = []

    fake = AgentResult(
        messages=[
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{"id": "c", "function": {"name": "fetch_url"}}],
            },
            {"role": "tool", "tool_call_id": "c", "content": "{}"},
            {"role": "assistant", "content": "X is true (https://a)."},
        ],
        tool_calls=3,
        tool_results=[
            {
                "name": "fetch_url",
                "args": {"url": "https://a"},
                "result": {"status": 200, "text": "X is true"},
            },
            {
                "name": "check_citations",
                "args": {"input": "verify https://a supports 'X is true'"},
                "result": {"content": "verified", "tool_calls": 1, "stop_reason": "stop"},
            },
        ],
        stop_reason="stop",
    )

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        captured_tool_names.extend(t.name for t in kwargs.get("tools") or [])
        return fake

    monkeypatch.setattr("lab.bodies.delegating_researcher.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.delegating_researcher.body.run_agent", _fake_run_agent)

    out = answer_with_delegation(question="Is X true?")
    assert isinstance(out, DelegationResult)
    # Researcher's tool list includes the search tools PLUS check_citations.
    assert "check_citations" in captured_tool_names
    assert "web_search" in captured_tool_names
    assert "fetch_url" in captured_tool_names
    # Verifier calls extracted.
    assert len(out.verifier_calls) == 1
    assert "verify https://a" in out.verifier_calls[0]["prompt"]
    # Citations grounded in fetch_url result.
    assert out.citations == ["https://a"]
    # Final answer.
    assert out.answer == "X is true (https://a)."


def test_default_researcher_tools_includes_kb_query() -> None:
    """F-028 #2 / 2026-06-18 agent-build plan Phase 0 #1: `kb_query` is
    default-on for the delegating_researcher. Regression test."""
    names = [t.name for t in default_researcher_tools()]
    assert "kb_query" in names


def test_answer_with_delegation_tool_list_includes_kb_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The resolved researcher tool list passed to run_agent includes
    `kb_query` alongside the verifier-as-tool wrapper. F-028 #2."""
    captured_tool_names: list[str] = []
    fake = AgentResult(
        messages=[{"role": "assistant", "content": "ok"}],
        tool_calls=0,
        tool_results=[],
        stop_reason="stop",
    )

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        captured_tool_names.extend(t.name for t in kwargs.get("tools") or [])
        return fake

    monkeypatch.setattr("lab.bodies.delegating_researcher.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.delegating_researcher.body.run_agent", _fake_run_agent)
    answer_with_delegation(question="Q")
    assert "kb_query" in captured_tool_names
    assert "check_citations" in captured_tool_names  # composition preserved


def test_answer_with_delegation_zero_verifier_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    """The model may decide NOT to call check_citations; the body handles 0
    verifier calls cleanly (the whole point — dynamic vs static)."""
    fake = AgentResult(
        messages=[
            {"role": "assistant", "content": "Trivial fact: water is wet."},
        ],
        tool_calls=0,
        tool_results=[],
        stop_reason="stop",
    )
    monkeypatch.setattr("lab.bodies.delegating_researcher.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.delegating_researcher.body.run_agent", lambda **_: fake)
    out = answer_with_delegation(question="Is water wet?")
    assert out.verifier_calls == []
    assert out.citations == []  # nothing fetched, nothing cited
    assert out.answer == "Trivial fact: water is wet."
