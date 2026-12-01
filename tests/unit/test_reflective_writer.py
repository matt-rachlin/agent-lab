"""Unit tests for `lab.bodies.reflective_writer`."""

from __future__ import annotations

from typing import Any

import pytest

from lab.bodies.reflective_writer.body import (
    ReflectionResult,
    _parse_critique,
    default_writer_tools,
    reflective_write,
)
from lab.platform.agent_runtime import AgentResult


class _FakeSettings:
    litellm_key = "k"


def _mk_result(text: str) -> AgentResult:
    return AgentResult(
        messages=[{"role": "assistant", "content": text}],
        tool_calls=0,
        tool_results=[],
        stop_reason="stop",
    )


def test_default_writer_tools_includes_kb_query() -> None:
    """F-028 #2 / 2026-06-18 agent-build plan Phase 0 #1: `kb_query` is
    default-on for the reflective_writer's writer LAR (lookup into lab-self
    KB when drafting findings / runbooks / ADRs). Regression test."""
    names = [t.name for t in default_writer_tools()]
    assert "kb_query" in names


def test_reflective_write_writer_tool_list_includes_kb_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The resolved writer tool list passed to run_agent includes `kb_query`;
    the critic remains toolless (it scores prose, doesn't research)."""
    seen: dict[str, list[str]] = {"reflective_writer": [], "reflective_writer_critic": []}

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        actor = str(kwargs.get("actor"))
        seen.setdefault(actor, []).extend(t.name for t in (kwargs.get("tools") or []))
        if actor == "reflective_writer":
            return AgentResult(
                messages=[{"role": "assistant", "content": "draft"}],
                tool_calls=0,
                tool_results=[],
                stop_reason="stop",
            )
        return AgentResult(
            messages=[{"role": "assistant", "content": '{"satisfied": true, "feedback": ""}'}],
            tool_calls=0,
            tool_results=[],
            stop_reason="stop",
        )

    monkeypatch.setattr("lab.bodies.reflective_writer.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.reflective_writer.body.run_agent", _fake_run_agent)
    reflective_write(task="Write a haiku.", max_revisions=0)
    assert "kb_query" in seen["reflective_writer"]
    assert seen["reflective_writer_critic"] == []  # critic stays toolless


def test_parse_critique_plain_json() -> None:
    sat, fb, ok = _parse_critique('{"satisfied": true, "feedback": ""}')
    assert sat is True
    assert fb == ""
    assert ok is True


def test_parse_critique_fenced_json() -> None:
    raw = '```json\n{"satisfied": false, "feedback": "Add a TL;DR"}\n```'
    sat, fb, ok = _parse_critique(raw)
    assert sat is False
    assert "TL;DR" in fb
    assert ok is True


def test_parse_critique_object_embedded_in_prose() -> None:
    raw = 'My take: {"satisfied": false, "feedback": "missing citations"} — done.'
    sat, fb, ok = _parse_critique(raw)
    assert sat is False
    assert "missing citations" in fb
    assert ok is True


def test_parse_critique_total_failure_is_fail_closed() -> None:
    sat, fb, ok = _parse_critique("looks fine to me!")
    assert sat is False  # fail-closed: another revision is cheap, false-accept is not
    assert ok is False
    assert "looks fine" in fb


def test_reflective_write_satisfied_on_first_round(monkeypatch: pytest.MonkeyPatch) -> None:
    """Writer drafts; critic immediately accepts; we stop after 1 round."""
    call_log: list[str] = []

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        actor = kwargs.get("actor")
        call_log.append(str(actor))
        if actor == "reflective_writer":
            return _mk_result("Here is the polished draft.")
        return _mk_result('{"satisfied": true, "feedback": ""}')

    monkeypatch.setattr("lab.bodies.reflective_writer.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.reflective_writer.body.run_agent", _fake_run_agent)

    out = reflective_write(task="Write a haiku about RAID0.", max_revisions=3)
    assert isinstance(out, ReflectionResult)
    assert out.satisfied is True
    assert out.iterations == 1
    assert out.final_draft == "Here is the polished draft."
    assert out.rounds[0].satisfied is True
    # Writer + critic each called once.
    assert call_log == ["reflective_writer", "reflective_writer_critic"]


def test_reflective_write_loops_until_satisfied(monkeypatch: pytest.MonkeyPatch) -> None:
    """Critic rejects, then accepts on revision 2. We see 2 rounds and the
    revision prompt got the critic's feedback."""
    drafts = ["draft v0 (lacks TL;DR)", "draft v1 (has TL;DR)"]
    critiques = [
        '{"satisfied": false, "feedback": "Needs a TL;DR up top."}',
        '{"satisfied": true, "feedback": ""}',
    ]
    writer_calls = 0
    critic_calls = 0
    captured_writer_user: list[str] = []

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        nonlocal writer_calls, critic_calls
        actor = kwargs.get("actor")
        if actor == "reflective_writer":
            captured_writer_user.append(str(kwargs.get("user") or ""))
            out = drafts[writer_calls]
            writer_calls += 1
            return _mk_result(out)
        out = critiques[critic_calls]
        critic_calls += 1
        return _mk_result(out)

    monkeypatch.setattr("lab.bodies.reflective_writer.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.reflective_writer.body.run_agent", _fake_run_agent)

    out = reflective_write(task="Write the section.", max_revisions=3)
    assert out.satisfied is True
    assert out.iterations == 2
    assert out.final_draft == "draft v1 (has TL;DR)"
    # The revision prompt carried the previous draft + feedback verbatim.
    assert "draft v0" in captured_writer_user[1]
    assert "Needs a TL;DR" in captured_writer_user[1]


def test_reflective_write_exhausts_max_revisions(monkeypatch: pytest.MonkeyPatch) -> None:
    """Critic never accepts → we stop at max_revisions + 1 rounds and return the
    final draft with satisfied=False."""

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        if kwargs.get("actor") == "reflective_writer":
            return _mk_result("(stubborn draft)")
        return _mk_result('{"satisfied": false, "feedback": "still bad"}')

    monkeypatch.setattr("lab.bodies.reflective_writer.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.reflective_writer.body.run_agent", _fake_run_agent)

    out = reflective_write(task="anything", max_revisions=2)
    assert out.satisfied is False
    assert out.iterations == 3  # initial + 2 revisions
    assert out.final_draft == "(stubborn draft)"
    # All rounds should record parse_ok=True because the critique was valid JSON
    # — the LOOP didn't terminate via parse failure, it ran out of budget.
    assert all(r.parse_ok for r in out.rounds)
    assert all(not r.satisfied for r in out.rounds)


def test_reflective_write_max_revisions_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    """`max_revisions=0` means draft once, critique once, return. The minimal
    useful invocation: 'just give me one shot + a verdict'."""

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        if kwargs.get("actor") == "reflective_writer":
            return _mk_result("one-shot draft")
        return _mk_result('{"satisfied": false, "feedback": "would want a revision"}')

    monkeypatch.setattr("lab.bodies.reflective_writer.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.reflective_writer.body.run_agent", _fake_run_agent)

    out = reflective_write(task="x", max_revisions=0)
    assert out.iterations == 1
    assert out.satisfied is False
    assert out.final_draft == "one-shot draft"
    assert out.rounds[0].feedback == "would want a revision"


def test_reflective_write_apply_critic_false_skips_critic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """EXP-031 no-refine control arm. ``apply_critic=False`` produces a
    single-shot draft with no critic call and no revision loop. The body
    must return ReflectionResult of the documented shape so callers can
    compare apples-to-apples with the with-critic arm."""
    calls: list[str] = []

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        calls.append(str(kwargs.get("actor")))
        return _mk_result("one-shot draft")

    monkeypatch.setattr("lab.bodies.reflective_writer.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.reflective_writer.body.run_agent", _fake_run_agent)

    out = reflective_write(task="x", max_revisions=3, apply_critic=False)
    # Writer fired exactly once; critic never fired.
    assert calls == ["reflective_writer"]
    assert out.iterations == 1
    assert out.satisfied is True  # control arm reports success-by-fiat
    assert out.final_draft == "one-shot draft"
    assert out.rounds[0].critique_raw.startswith("(critic skipped")
    assert out.critic_tool_calls == 0


def test_reflective_write_critic_parse_failure_treated_as_unsatisfied(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If the critic emits unparseable prose we record parse_ok=False and
    treat as unsatisfied (fail-closed). The loop then revises — which is
    the correct conservative behavior."""

    seen_critic_runs = 0

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        nonlocal seen_critic_runs
        if kwargs.get("actor") == "reflective_writer":
            return _mk_result("a draft")
        seen_critic_runs += 1
        if seen_critic_runs == 1:
            return _mk_result("yeah looks great")  # unparseable
        return _mk_result('{"satisfied": true, "feedback": ""}')

    monkeypatch.setattr("lab.bodies.reflective_writer.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.reflective_writer.body.run_agent", _fake_run_agent)

    out = reflective_write(task="x", max_revisions=2)
    assert out.iterations == 2
    assert out.rounds[0].parse_ok is False
    assert out.rounds[0].satisfied is False  # fail-closed
    assert out.rounds[1].satisfied is True
    assert out.satisfied is True
