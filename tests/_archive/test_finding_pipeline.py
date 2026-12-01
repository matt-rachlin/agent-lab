"""Unit tests for `lab.bodies.finding_pipeline` (drafter → critic body).

The drafter stage is monkeypatched at the body's import site. The critic
stage runs unmodified — it's pure-logic and the test exercises it
directly.
"""

from __future__ import annotations

from typing import Any

import pytest

from lab.bodies._archive.finding_pipeline.pipeline_body import (
    FindingReview,
    _critic_check,
    draft_and_review,
)


def _drafter_stub(draft: str, *, tool_results: list[Any] | None = None) -> Any:
    """Factory: drafter stub that returns the given draft + tool_results."""

    def _stub(**kwargs: Any) -> dict[str, Any]:
        return {
            "slug": "TEST",
            "draft": draft,
            "tool_results": tool_results or [],
            "tool_calls": 4,
            "stop": "stop",
        }

    return _stub


# ---------------------------------------------------------------------------
# Critic — empty draft is an error
# ---------------------------------------------------------------------------


def test_critic_flags_empty_draft() -> None:
    out = _critic_check({"draft": "", "tool_results": []})
    codes = {i["code"] for i in out["issues"]}
    assert codes == {"empty_draft"}
    assert all(i["severity"] == "error" for i in out["issues"])


# ---------------------------------------------------------------------------
# Critic — numeric grounding
# ---------------------------------------------------------------------------


_GOOD_TOOL_RESULTS = [
    {
        "name": "analyze_report",
        "args": {},
        "result": {
            "markdown": (
                "qwen3-4b pass_rate=0.348, qwen3-4b-ft pass_rate=0.457, delta=+10.9pp. n=256 cells."
            ),
        },
    }
]

_FULL_DRAFT = """---
doc_id: f-test
title: 'F-Test: test'
---

# F-Test

trust_level: raw

## TL;DR
qwen3-4b: 0.348. qwen3-4b-ft: 0.457. Delta: +10.9pp across 256 cells.

## Source artifacts

- MLflow experiment: TEST
"""


def test_critic_clean_draft_has_no_grounding_issues() -> None:
    out = _critic_check({"draft": _FULL_DRAFT, "tool_results": _GOOD_TOOL_RESULTS})
    codes = {i["code"] for i in out["issues"]}
    # No hallucinated metrics, trust_level present, source section present.
    assert "hallucinated_metric" not in codes
    assert "missing_trust_level" not in codes
    assert "missing_source_section" not in codes


def test_critic_flags_hallucinated_metric() -> None:
    bad = _FULL_DRAFT.replace("+10.9pp", "+99.9pp")
    out = _critic_check({"draft": bad, "tool_results": _GOOD_TOOL_RESULTS})
    halluc = [i for i in out["issues"] if i["code"] == "hallucinated_metric"]
    assert any("99.9" in i["detail"] for i in halluc)


def test_critic_skips_year_shaped_numbers() -> None:
    draft = _FULL_DRAFT.replace("256 cells", "256 cells (run 2026)")
    out = _critic_check({"draft": draft, "tool_results": _GOOD_TOOL_RESULTS})
    halluc = [i["detail"] for i in out["issues"] if i["code"] == "hallucinated_metric"]
    # 2026 is year-shaped, should not be flagged.
    assert not any("2026" in d for d in halluc)


# ---------------------------------------------------------------------------
# Critic — required sections
# ---------------------------------------------------------------------------


def test_critic_flags_missing_trust_level() -> None:
    draft = _FULL_DRAFT.replace("trust_level: raw", "")
    out = _critic_check({"draft": draft, "tool_results": _GOOD_TOOL_RESULTS})
    codes = {i["code"] for i in out["issues"]}
    assert "missing_trust_level" in codes


def test_critic_flags_missing_source_section() -> None:
    draft = _FULL_DRAFT.replace("## Source artifacts\n\n- MLflow experiment: TEST\n", "")
    out = _critic_check({"draft": draft, "tool_results": _GOOD_TOOL_RESULTS})
    codes = {i["code"] for i in out["issues"]}
    assert "missing_source_section" in codes


def test_critic_flags_template_placeholder() -> None:
    draft = _FULL_DRAFT.replace("# F-Test", "# F-NNN: <one-line claim>")
    out = _critic_check({"draft": draft, "tool_results": _GOOD_TOOL_RESULTS})
    survivors = [i for i in out["issues"] if i["code"] == "template_placeholder_survived"]
    assert len(survivors) >= 1
    assert all(i["severity"] == "error" for i in survivors)


# ---------------------------------------------------------------------------
# draft_and_review — full pipeline integration
# ---------------------------------------------------------------------------


def test_draft_and_review_happy_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "lab.bodies.finding_pipeline.pipeline_body.drafter_draft",
        _drafter_stub(_FULL_DRAFT, tool_results=_GOOD_TOOL_RESULTS),
    )
    out = draft_and_review(slug="TEST")
    assert isinstance(out, FindingReview)
    assert out.pipeline_ok is True
    assert out.draft == _FULL_DRAFT
    assert out.is_merge_ready() is True
    # drafter_output preserved for downstream audit
    assert out.drafter_output["tool_results"] == _GOOD_TOOL_RESULTS


def test_draft_and_review_records_issues(monkeypatch: pytest.MonkeyPatch) -> None:
    bad = _FULL_DRAFT.replace("+10.9pp", "+99.9pp").replace("trust_level: raw", "")
    monkeypatch.setattr(
        "lab.bodies.finding_pipeline.pipeline_body.drafter_draft",
        _drafter_stub(bad, tool_results=_GOOD_TOOL_RESULTS),
    )
    out = draft_and_review(slug="TEST")
    codes = {i["code"] for i in out.issues}
    assert "hallucinated_metric" in codes
    assert "missing_trust_level" in codes
    assert out.is_merge_ready(max_severity="info") is False


def test_draft_and_review_drafter_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(**kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("drafter failed: timeout")

    monkeypatch.setattr("lab.bodies.finding_pipeline.pipeline_body.drafter_draft", _boom)
    out = draft_and_review(slug="TEST")
    assert out.pipeline_ok is False
    assert out.error_stage == "drafter"
    assert "timeout" in (out.error or "")


def test_is_merge_ready_severity_threshold() -> None:
    fr = FindingReview(slug="X", draft="x")
    assert fr.is_merge_ready() is True
    fr.issues = [{"code": "x", "severity": "warn", "detail": ""}]
    assert fr.is_merge_ready() is True
    assert fr.is_merge_ready(max_severity="info") is False
    fr.issues = [{"code": "x", "severity": "error", "detail": ""}]
    assert fr.is_merge_ready() is False
