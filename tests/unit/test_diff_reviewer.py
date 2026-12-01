"""Unit tests for `lab.bodies.diff_reviewer`."""

from __future__ import annotations

from typing import Any

import pytest

from lab.bodies.diff_reviewer.body import (
    DiffFinding,
    DiffReview,
    _merge_findings,
    _parse_findings,
    review_diff,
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


def test_parse_findings_happy() -> None:
    raw = (
        '{"findings": [{"severity": "high", "file": "a.py", "line": 12, '
        '"title": "Null check missing", "detail": "x may be None"}]}'
    )
    out, ok = _parse_findings(raw, "correctness")
    assert ok is True
    assert len(out) == 1
    assert out[0].severity == "high"
    assert out[0].line == 12
    assert out[0].title == "Null check missing"
    assert out[0].lens == "correctness"


def test_parse_findings_empty_is_ok() -> None:
    out, ok = _parse_findings('{"findings": []}', "security")
    assert ok is True
    assert out == []


def test_parse_findings_fenced_json() -> None:
    raw = '```json\n{"findings": [{"severity": "low", "title": "t", "detail": "d"}]}\n```'
    out, ok = _parse_findings(raw, "style")
    assert ok is True
    assert out[0].title == "t"


def test_parse_findings_unknown_severity_defaults_low() -> None:
    raw = '{"findings": [{"severity": "critical", "title": "t", "detail": "d"}]}'
    out, ok = _parse_findings(raw, "x")
    assert ok is True
    assert out[0].severity == "low"


def test_parse_findings_garbage_fails() -> None:
    out, ok = _parse_findings("not json", "x")
    assert ok is False
    assert out == []


def test_merge_findings_same_title_across_lenses_bumps_consensus() -> None:
    findings = [
        DiffFinding("correctness", "medium", "a.py", 5, "Null check missing", "x", 1),
        DiffFinding("security", "high", "a.py", None, "Null check missing", "y", 1),
    ]
    merged = _merge_findings(findings)
    assert len(merged) == 1
    assert merged[0].consensus_count == 2
    assert merged[0].severity == "high"  # promoted to the highest reported
    assert "correctness" in merged[0].lens
    assert "security" in merged[0].lens


def test_merge_findings_sorts_high_first_then_consensus() -> None:
    findings = [
        DiffFinding("style", "low", "a.py", None, "trailing whitespace", "", 1),
        DiffFinding("correctness", "high", "b.py", 10, "off by one", "", 1),
        DiffFinding("security", "high", "b.py", None, "off by one", "", 1),
    ]
    merged = _merge_findings(findings)
    assert merged[0].title == "off by one"
    assert merged[0].consensus_count == 2
    assert merged[1].title == "trailing whitespace"


def test_review_diff_runs_three_lenses_and_merges(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each lens produces its own findings, they get merged, and the report
    counts severity buckets correctly."""

    responses = {
        "diff_reviewer_correctness": (
            '{"findings": [{"severity": "high", "file": "a.py", "line": 12,'
            ' "title": "Off-by-one", "detail": "loop boundary"}]}'
        ),
        "diff_reviewer_security": (
            '{"findings": [{"severity": "high", "file": "a.py", "line": 12,'
            ' "title": "Off-by-one", "detail": "could be exploited"}]}'
        ),
        "diff_reviewer_style": (
            '{"findings": [{"severity": "low", "file": "a.py", "line": 1,'
            ' "title": "Inconsistent import order", "detail": "minor"}]}'
        ),
    }

    seen_actors: list[str] = []

    def _fake(**kwargs: Any) -> AgentResult:
        actor = str(kwargs.get("actor"))
        seen_actors.append(actor)
        return _mk(responses[actor])

    monkeypatch.setattr("lab.bodies.diff_reviewer.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.diff_reviewer.body.run_agent", _fake)

    out = review_diff(diff="--- a/a.py\n+++ b/a.py\n@@ ... @@")
    assert isinstance(out, DiffReview)
    assert set(seen_actors) == {
        "diff_reviewer_correctness",
        "diff_reviewer_security",
        "diff_reviewer_style",
    }
    # Off-by-one is reported by 2 lenses → merged into 1 finding, consensus 2.
    titles = [f.title for f in out.findings]
    assert "Off-by-one" in titles
    off_by_one = next(f for f in out.findings if f.title == "Off-by-one")
    assert off_by_one.consensus_count == 2
    # Severity counts include style finding.
    assert out.n_high == 1
    assert out.n_low == 1
    assert out.lens_results["correctness"] == 1
    assert out.lens_parse_failures == []


def test_review_diff_per_lens_model_override(monkeypatch: pytest.MonkeyPatch) -> None:
    """`lens_models` should change which model id is passed to that lens
    without affecting the others."""
    captured_models: dict[str, str] = {}

    def _fake(**kwargs: Any) -> AgentResult:
        actor = str(kwargs.get("actor"))
        captured_models[actor] = str(kwargs.get("model"))
        return _mk('{"findings": []}')

    monkeypatch.setattr("lab.bodies.diff_reviewer.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.diff_reviewer.body.run_agent", _fake)

    review_diff(
        diff="(empty)",
        model="local-default",
        lens_models={"security": "glm-5.1-cloud"},
    )
    assert captured_models["diff_reviewer_security"] == "glm-5.1-cloud"
    assert captured_models["diff_reviewer_correctness"] == "local-default"
    assert captured_models["diff_reviewer_style"] == "local-default"


def test_review_diff_parse_failure_per_lens_captured(monkeypatch: pytest.MonkeyPatch) -> None:
    """If one lens emits garbage, the OTHER lenses still run and the parse
    failure is surfaced in lens_parse_failures (not the whole review)."""

    def _fake(**kwargs: Any) -> AgentResult:
        if kwargs.get("actor") == "diff_reviewer_style":
            return _mk("LGTM")  # garbage
        return _mk('{"findings": []}')

    monkeypatch.setattr("lab.bodies.diff_reviewer.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.diff_reviewer.body.run_agent", _fake)

    out = review_diff(diff="x")
    assert out.lens_parse_failures == ["style"]
    assert out.findings == []
