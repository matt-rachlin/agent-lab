"""Unit tests for `lab.bodies.research_pipeline` — first production
deployable multi-agent body.

We monkeypatch :func:`lab.bodies.synthesizer.synthesize` and
:func:`lab.bodies.verifier.verify` at the body's import site so the test
exercises:

  - the pipeline-wiring (researcher's dict flows into verifier),
  - the coalesce logic (verifier-clean → verifier answer; verifier-stripped
    → researcher answer + note),
  - the error path (researcher raises → pipeline_ok=False with the
    error_stage),
  - the verifier-input type-guard (researcher returns non-dict → verifier
    stage raises TypeError → recorded as error_stage='verifier').
"""

from __future__ import annotations

from typing import Any

import pytest

from lab.bodies.research_pipeline.pipeline_body import (
    PipelineAnswer,
    _coalesce_answer,
    answer,
    default_researcher_tools,
)
from lab.platform.composition import PipelineResult


def test_default_researcher_tools_includes_kb_query() -> None:
    """F-028 #2 / 2026-06-18 agent-build plan Phase 0 #1: `kb_query` is
    default-on for the research_pipeline's researcher stage. Regression test."""
    names = [t.name for t in default_researcher_tools()]
    assert "kb_query" in names


def _researcher_ok(*, captured: dict[str, Any] | None = None) -> Any:
    """Returns a synthesize stub yielding a clean researcher output dict."""

    def _stub(**kwargs: Any) -> dict[str, Any]:
        if captured is not None:
            captured["researcher_kwargs"] = kwargs
        return {
            "answer": "Krizhevsky et al. (2012)",
            "citations": ["https://papers.nips.cc/paper/2012/alexnet"],
            "tool_results": [
                {
                    "name": "fetch_url",
                    "args": {"url": "https://papers.nips.cc/paper/2012/alexnet"},
                    "result": {"status": 200, "text": "AlexNet ..."},
                }
            ],
            "tool_calls": 3,
            "stop": "stop",
        }

    return _stub


def _verifier_clean(*, captured: dict[str, Any] | None = None) -> Any:
    """Stub verifier that keeps the citation as verified."""

    def _stub(**kwargs: Any) -> dict[str, Any]:
        if captured is not None:
            captured["verifier_kwargs"] = kwargs
        return {
            "verified_answer": "Krizhevsky et al. (2012) [verified]",
            "verified_citations": ["https://papers.nips.cc/paper/2012/alexnet"],
            "deviation_signals": [],
            "verification_tool_calls": 2,
            "stop": "stop",
        }

    return _stub


def _verifier_strips_all() -> Any:
    """Stub verifier that strips every citation (no quote() succeeded)."""

    def _stub(**kwargs: Any) -> dict[str, Any]:
        return {
            "verified_answer": "Could not verify any citations.",
            "verified_citations": [],
            "deviation_signals": [],
            "verification_tool_calls": 1,
            "stop": "stop",
        }

    return _stub


def _researcher_raises() -> Any:
    def _stub(**kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("researcher crashed: rate limit")

    return _stub


def _researcher_returns_string() -> Any:
    """Edge case: researcher returns a string, which the verifier stage's
    type-guard rejects with TypeError."""

    def _stub(**kwargs: Any) -> Any:
        return "this is the researcher's prose, not a dict"

    return _stub


# ---------------------------------------------------------------------------
# Happy path: clean researcher → clean verifier
# ---------------------------------------------------------------------------


def test_answer_clean_pipeline(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    monkeypatch.setattr(
        "lab.bodies.research_pipeline.pipeline_body.synthesize",
        _researcher_ok(captured=captured),
    )
    monkeypatch.setattr(
        "lab.bodies.research_pipeline.pipeline_body.verify",
        _verifier_clean(captured=captured),
    )
    out = answer(question="Who wrote AlexNet?")
    assert isinstance(out, PipelineAnswer)
    assert out.pipeline_ok is True
    assert out.error is None
    assert out.answer == "Krizhevsky et al. (2012) [verified]"
    assert out.citations == ["https://papers.nips.cc/paper/2012/alexnet"]
    assert out.notes == []
    # The researcher's tool_results flow to the verifier:
    rv = captured["verifier_kwargs"]
    assert rv["researcher_output"]["tool_results"][0]["name"] == "fetch_url"


# ---------------------------------------------------------------------------
# Verifier strips everything → fall back to researcher's answer + note
# ---------------------------------------------------------------------------


def test_answer_verifier_stripped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "lab.bodies.research_pipeline.pipeline_body.synthesize",
        _researcher_ok(),
    )
    monkeypatch.setattr(
        "lab.bodies.research_pipeline.pipeline_body.verify",
        _verifier_strips_all(),
    )
    out = answer(question="Who wrote AlexNet?")
    assert out.pipeline_ok is True
    assert out.answer == "Krizhevsky et al. (2012)"  # researcher's answer
    assert out.citations == ["https://papers.nips.cc/paper/2012/alexnet"]
    assert any("verifier_stripped_all_citations" in n for n in out.notes)


# ---------------------------------------------------------------------------
# Stage error path
# ---------------------------------------------------------------------------


def test_answer_researcher_crashes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "lab.bodies.research_pipeline.pipeline_body.synthesize",
        _researcher_raises(),
    )
    monkeypatch.setattr(
        "lab.bodies.research_pipeline.pipeline_body.verify",
        _verifier_clean(),
    )
    out = answer(question="Q")
    assert out.pipeline_ok is False
    assert out.error_stage == "researcher"
    assert "rate limit" in (out.error or "")


def test_answer_verifier_rejects_non_dict_input(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "lab.bodies.research_pipeline.pipeline_body.synthesize",
        _researcher_returns_string(),
    )
    monkeypatch.setattr(
        "lab.bodies.research_pipeline.pipeline_body.verify",
        _verifier_clean(),
    )
    out = answer(question="Q")
    assert out.pipeline_ok is False
    assert out.error_stage == "verifier"
    assert "expected researcher_output dict" in (out.error or "")


# ---------------------------------------------------------------------------
# Tier routing — researcher_model / verifier_model are wired through
# ---------------------------------------------------------------------------


def test_answer_routes_models_per_stage(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    monkeypatch.setattr(
        "lab.bodies.research_pipeline.pipeline_body.synthesize",
        _researcher_ok(captured=captured),
    )
    monkeypatch.setattr(
        "lab.bodies.research_pipeline.pipeline_body.verify",
        _verifier_clean(captured=captured),
    )
    answer(
        question="Q",
        researcher_model="glm-5.1-cloud",
        verifier_model="kimi-k2.6-cloud",
        litellm_key="sk-test",
    )
    assert captured["researcher_kwargs"]["model"] == "glm-5.1-cloud"
    assert captured["verifier_kwargs"]["model"] == "kimi-k2.6-cloud"
    # litellm_key flows to both stages
    assert captured["researcher_kwargs"]["litellm_key"] == "sk-test"
    assert captured["verifier_kwargs"]["litellm_key"] == "sk-test"


# ---------------------------------------------------------------------------
# _coalesce_answer pure-logic checks (no monkeypatch needed)
# ---------------------------------------------------------------------------


def test_coalesce_no_verifier_stage() -> None:
    pr = PipelineResult(
        stage_outputs=[{"answer": "researcher only", "citations": ["https://x"]}],
        final_output={"answer": "researcher only", "citations": ["https://x"]},
    )
    ans, cites, notes, verified = _coalesce_answer(pr)
    assert ans == "researcher only"
    assert cites == ["https://x"]
    assert not verified  # no verifier stage → unverified (Codex batch 4)
    assert any("unverified" in n for n in notes)


def test_coalesce_verifier_clean() -> None:
    pr = PipelineResult(
        stage_outputs=[
            {"answer": "researcher answer", "citations": ["https://x"]},
            {
                "verified_answer": "verifier answer",
                "verified_citations": ["https://x"],
            },
        ],
        final_output={},
    )
    ans, cites, notes, verified = _coalesce_answer(pr)
    assert ans == "verifier answer"
    assert cites == ["https://x"]
    assert verified  # clean verifier surface (Codex batch 4)
    assert notes == []
