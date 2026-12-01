"""Severity policy behavior and diff-reviewer emission wiring."""

from __future__ import annotations

from typing import Any

import pytest

from lab.bodies.diff_reviewer.body import review_diff
from lab.bodies.diff_reviewer.severity_gate import SeverityCap, gate_severity
from lab.platform.agent_runtime import AgentResult


class _FakeSettings:
    litellm_key = "k"


def _result(content: str) -> AgentResult:
    return AgentResult(
        messages=[{"role": "assistant", "content": content}],
        tool_calls=0,
        tool_results=[],
        stop_reason="stop",
    )


@pytest.mark.parametrize("path", ["docs/x.md", "docs/guides/x.txt", "README.md"])
def test_default_policy_caps_documentation(path: str) -> None:
    assert gate_severity(path, "high") == "low"


def test_markdown_cap_matches_nested_path() -> None:
    assert gate_severity("packages/x/README.md", "medium") == "low"


def test_source_path_is_uncapped() -> None:
    assert gate_severity("packages/x/service.py", "high") == "high"


def test_most_restrictive_matching_cap_wins() -> None:
    policy = (
        SeverityCap("packages/**", "medium"),
        SeverityCap("*.md", "low"),
    )
    assert gate_severity("packages/x/README.md", "high", policy) == "low"


def test_review_diff_caps_markdown_finding_before_emission(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _fake(**kwargs: Any) -> AgentResult:
        if kwargs["actor"] == "diff_reviewer_security":
            return _result(
                '{"findings": [{"severity": "high", "file": "docs/x.md", '
                '"line": 4, "title": "Sandbox isolation", "detail": "unsafe"}]}'
            )
        return _result('{"findings": []}')

    monkeypatch.setattr("lab.bodies.diff_reviewer.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.diff_reviewer.body.run_agent", _fake)

    review = review_diff(diff="--- a/docs/x.md\n+++ b/docs/x.md")

    assert [finding.severity for finding in review.findings] == ["low"]
    assert review.n_high == 0
    assert review.n_low == 1


def test_review_diff_exposes_read_only_navigation_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[list[Any]] = []

    def _fake(**kwargs: Any) -> AgentResult:
        seen.append(kwargs["tools"])
        return _result('{"findings": []}')

    monkeypatch.setattr("lab.bodies.diff_reviewer.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.diff_reviewer.body.run_agent", _fake)

    review_diff(diff="x")

    assert len(seen) == 3
    assert all(
        [tool.name for tool in tools] == ["find_definition", "find_references"] for tools in seen
    )
    assert all(tool.side_effect == "read" for tools in seen for tool in tools)
