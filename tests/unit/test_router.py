"""Unit tests for `lab.bodies.router` (meta-dispatcher)."""

from __future__ import annotations

from typing import Any

import pytest

from lab.bodies.router.router_body import (
    KNOWN_HINTS,
    RouterResult,
    _normalize_hint,
    route,
)


def test_known_hints_are_the_three_deployables() -> None:
    assert {"research", "debug", "judge"} == KNOWN_HINTS


def test_normalize_hint_resolves_known() -> None:
    h, notes = _normalize_hint("RESEARCH")
    assert h == "research"
    assert notes == []


def test_normalize_hint_unknown_falls_to_research_with_note() -> None:
    h, notes = _normalize_hint("synthesis")
    assert h == "research"
    assert any("unknown hint" in n for n in notes)


def test_normalize_hint_none_falls_to_research_with_note() -> None:
    h, notes = _normalize_hint(None)
    assert h == "research"
    assert any("no hint provided" in n for n in notes)


# ---------------------------------------------------------------------------
# Dispatch matrix
# ---------------------------------------------------------------------------


def test_route_research_dispatches_to_research_pipeline(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def _stub(**kwargs: Any) -> str:
        captured.update(kwargs)
        return "answer-stub"

    monkeypatch.setattr("lab.bodies.research_pipeline.answer", _stub)
    out = route(hint="research", question="Q?")
    assert isinstance(out, RouterResult)
    assert out.body == "research_pipeline"
    assert out.output == "answer-stub"
    assert captured["question"] == "Q?"


def test_route_research_without_question_errors() -> None:
    out = route(hint="research")
    assert out.pipeline_ok is False
    assert "requires `question=`" in (out.error or "")


def test_route_debug_synthetic_error_dispatches(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def _stub(**kwargs: Any) -> str:
        captured.update(kwargs)
        return "diag-stub"

    monkeypatch.setattr("lab.bodies.debugger.diagnose_run", _stub)
    out = route(hint="debug", error="Authentication Error")
    assert out.body == "debugger"
    assert captured["error"] == "Authentication Error"


def test_route_judge_dispatches(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def _stub(**kwargs: Any) -> str:
        captured.update(kwargs)
        return "verdict-stub"

    monkeypatch.setattr("lab.bodies.judge_ensemble.judge_with_ensemble", _stub)
    out = route(
        hint="judge",
        prompt="Q?",
        judges={"a": lambda _p: (0.9, "")},
        subject_model="qwen3-14b-q4",
    )
    assert out.body == "judge_ensemble"
    assert captured["prompt"] == "Q?"
    assert captured["subject_model"] == "qwen3-14b-q4"


def test_route_judge_missing_kwargs_errors() -> None:
    out = route(hint="judge", prompt="P?")  # missing judges
    assert out.pipeline_ok is False
    assert "requires `prompt=` and `judges=`" in (out.error or "")


# ---------------------------------------------------------------------------
# Unknown-hint fallback + dispatch errors
# ---------------------------------------------------------------------------


def test_route_unknown_hint_falls_to_research(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("lab.bodies.research_pipeline.answer", lambda **k: "answer-stub")
    out = route(hint="synthesis", question="Q?")
    assert out.body == "research_pipeline"
    assert any("unknown hint" in n for n in out.notes)


def test_route_propagates_body_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(**_: Any) -> str:
        raise RuntimeError("body crashed")

    monkeypatch.setattr("lab.bodies.research_pipeline.answer", _boom)
    out = route(hint="research", question="Q?")
    assert out.pipeline_ok is False
    assert "body crashed" in (out.error or "")
    assert out.body.startswith("(dispatch-failed")
