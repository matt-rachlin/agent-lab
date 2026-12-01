"""Unit tests for `lab.bodies.chain_of_verification`."""

from __future__ import annotations

from typing import Any

import pytest

from lab.bodies.chain_of_verification.body import (
    CoVeResult,
    VerificationQA,
    _parse_questions,
    chain_of_verification,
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


def test_parse_questions_happy() -> None:
    raw = '{"questions": ["When was X founded?", "Who is the CEO?"]}'
    qs, ok = _parse_questions(raw)
    assert ok is True
    assert qs == ["When was X founded?", "Who is the CEO?"]


def test_parse_questions_fenced() -> None:
    raw = '```json\n{"questions": ["Q1", "Q2"]}\n```'
    qs, ok = _parse_questions(raw)
    assert ok is True
    assert qs == ["Q1", "Q2"]


def test_parse_questions_caps_at_six() -> None:
    raw = '{"questions": ' + str([f"q{i}" for i in range(10)]).replace("'", '"') + "}"
    qs, ok = _parse_questions(raw)
    assert ok is True
    assert len(qs) == 6


def test_parse_questions_empty_returns_failure() -> None:
    qs, ok = _parse_questions("not json")
    assert ok is False
    assert qs == []


def test_chain_of_verification_full_pipeline(monkeypatch: pytest.MonkeyPatch) -> None:
    """Writer → planner → 2 verifiers → reviser. Each stage gets its own
    actor; the reviser sees the draft AND every verification answer in
    its user prompt."""
    seen_actors: list[str] = []
    reviser_user: list[str] = []

    plan_json = '{"questions": ["When was the project started?", "Who is the lead author?"]}'

    def _fake(**kwargs: Any) -> AgentResult:
        actor = str(kwargs.get("actor"))
        seen_actors.append(actor)
        if actor == "cove_writer":
            return _mk(
                "The project was started in 2024 by Jane Doe. It uses Python and is open-source."
            )
        if actor == "cove_planner":
            return _mk(plan_json)
        if actor == "cove_verifier":
            user = str(kwargs.get("user") or "")
            if "started" in user:
                return _mk("It was started in 2023, not 2024.")
            if "lead author" in user:
                return _mk("Jane Doe is correct.")
            return _mk("unknown")
        if actor == "cove_reviser":
            reviser_user.append(str(kwargs.get("user") or ""))
            return _mk("The project was started in 2023 by Jane Doe. (revised from draft)")
        raise AssertionError(f"unexpected actor: {actor}")

    monkeypatch.setattr("lab.bodies.chain_of_verification.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.chain_of_verification.body.run_agent", _fake)

    out = chain_of_verification(question="Tell me about the project.")
    assert isinstance(out, CoVeResult)
    # Every stage got exercised.
    assert "cove_writer" in seen_actors
    assert "cove_planner" in seen_actors
    assert seen_actors.count("cove_verifier") == 2
    assert "cove_reviser" in seen_actors
    # Planner parsed cleanly.
    assert out.planner_parse_ok is True
    assert len(out.verifications) == 2
    # Verifier order matches planner order (re-sorted after parallel returns).
    assert out.verifications[0].question.startswith("When was")
    assert out.verifications[1].question.startswith("Who is")
    # Reviser saw both draft and verifications in its user prompt.
    assert "Jane Doe" in reviser_user[0]
    assert "started in 2023" in reviser_user[0]
    assert "lead author" in reviser_user[0]
    assert out.final_answer.endswith("(revised from draft)")


def test_chain_of_verification_planner_parse_failure_skips_verifiers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If planner returns garbage, no verifiers fire; the reviser sees the
    draft alone."""
    verifier_calls = {"n": 0}
    reviser_user: list[str] = []

    def _fake(**kwargs: Any) -> AgentResult:
        actor = str(kwargs.get("actor"))
        if actor == "cove_writer":
            return _mk("draft text")
        if actor == "cove_planner":
            return _mk("LGTM here are the questions")  # unparseable
        if actor == "cove_verifier":
            verifier_calls["n"] += 1
            return _mk("(should not be called)")
        if actor == "cove_reviser":
            reviser_user.append(str(kwargs.get("user") or ""))
            return _mk("final answer from draft")
        raise AssertionError(actor)

    monkeypatch.setattr("lab.bodies.chain_of_verification.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.chain_of_verification.body.run_agent", _fake)

    out = chain_of_verification(question="x")
    assert out.planner_parse_ok is False
    assert out.verifications == []
    assert verifier_calls["n"] == 0
    # Reviser sees the fallback prompt (no verifications block).
    assert "no verification questions were generated" in reviser_user[0]
    assert out.final_answer == "final answer from draft"


def test_chain_of_verification_verifier_exception_captured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If one verifier raises, others still run; the failed one is captured
    as ok=False and the reviser sees an `[verifier errored]` tag."""
    plan_json = '{"questions": ["Q1", "Q2"]}'
    reviser_user: list[str] = []

    def _fake(**kwargs: Any) -> AgentResult:
        actor = str(kwargs.get("actor"))
        if actor == "cove_writer":
            return _mk("draft")
        if actor == "cove_planner":
            return _mk(plan_json)
        if actor == "cove_verifier":
            user = str(kwargs.get("user") or "")
            if "Q1" in user:
                raise RuntimeError("verifier crashed")
            return _mk("answer for Q2")
        if actor == "cove_reviser":
            reviser_user.append(str(kwargs.get("user") or ""))
            return _mk("final")
        raise AssertionError(actor)

    monkeypatch.setattr("lab.bodies.chain_of_verification.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.chain_of_verification.body.run_agent", _fake)

    out = chain_of_verification(question="x")
    by_q = {v.question: v for v in out.verifications}
    assert by_q["Q1"].ok is False
    assert "verifier crashed" in (by_q["Q1"].error or "")
    assert by_q["Q2"].ok is True
    assert "verifier errored" in reviser_user[0]


def test_chain_of_verification_apply_verification_false(monkeypatch: pytest.MonkeyPatch) -> None:
    """EXP-031 no-verify control arm. ``apply_verification=False`` returns the
    writer's draft as ``final_answer`` with no planner/verifier/reviser calls.
    Shape of CoVeResult must be preserved for apples-to-apples comparison."""
    calls: list[str] = []

    def _fake(**kwargs: Any) -> AgentResult:
        calls.append(str(kwargs.get("actor")))
        return _mk("draft only")

    monkeypatch.setattr("lab.bodies.chain_of_verification.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.chain_of_verification.body.run_agent", _fake)

    out = chain_of_verification(question="anything", apply_verification=False)
    assert calls == ["cove_writer"]
    assert out.final_answer == "draft only"
    assert out.initial_draft == "draft only"
    assert out.verifications == []
    assert "skipped" in out.stop_planner
    assert "skipped" in out.stop_reviser


def test_verification_qa_round_trip() -> None:
    """Basic dataclass sanity — used by callers to inspect per-Q results."""
    v = VerificationQA(question="Q", answer="A", ok=True)
    assert v.question == "Q"
    assert v.answer == "A"
    assert v.ok is True
    assert v.error is None
