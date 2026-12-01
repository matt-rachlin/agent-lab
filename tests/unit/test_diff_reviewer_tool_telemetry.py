"""EXP-027 H4 mediator: the reviewer must record whether it called its tools.

H4 asks whether code-navigation tools recover the lifecycle/temporal bug classes
the 2026-07-08 run missed (0/8 each). A refutation is uninterpretable without
invocation data: "never called" and "called and didn't help" are opposite
findings. Before this, ``review_diff`` discarded ``AgentResult.tool_results``
entirely, so the re-run would have measured H4 with no way to tell which it was.

These tests pin that the telemetry actually records — the EXP-030b drive-1
failure mode was a monitoring tail that ran as ``STUB:`` prints for three weeks,
leaving 0/8 hypotheses measurable.
"""

from __future__ import annotations

from typing import Any

import pytest

from lab.bodies.diff_reviewer.body import DiffReview, ToolTelemetry, review_diff
from lab.platform.agent_runtime import AgentResult

_DIFF = "--- a/x.py\n+++ b/x.py\n@@ -1,2 +1,3 @@\n+def f():\n+    return ExpRun()\n"


class _FakeSettings:
    litellm_key = "k"


def _result(content: str, tool_results: list[dict[str, Any]] | None = None) -> AgentResult:
    return AgentResult(
        messages=[{"role": "assistant", "content": content}],
        tool_calls=len(tool_results or []),
        tool_results=tool_results or [],
        stop_reason="stop",
    )


def _install(monkeypatch: pytest.MonkeyPatch, fake: Any) -> None:
    monkeypatch.setattr("lab.bodies.diff_reviewer.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.diff_reviewer.body.run_agent", fake)
    monkeypatch.setattr("lab.bodies.diff_reviewer.body.assert_verifier_wired", lambda **_: None)


def test_telemetry_records_calls_per_tool_and_lens(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fake(**kwargs: Any) -> AgentResult:
        if kwargs["actor"] == "diff_reviewer_correctness":
            return _result(
                '{"findings": []}',
                [
                    {
                        "name": "find_definition",
                        "args": {"symbol": "ExpRun"},
                        "result": {"error": None, "definitions": [{"path": "x.py", "line": 1}]},
                    },
                    {
                        "name": "find_references",
                        "args": {"symbol": "ExpRun"},
                        "result": {"error": None, "references": [{"path": "x.py", "line": 2}]},
                    },
                ],
            )
        return _result('{"findings": []}')

    _install(monkeypatch, _fake)
    review = review_diff(diff=_DIFF, model="m")

    assert isinstance(review, DiffReview)
    tel = review.tool_telemetry
    assert tel.calls == {"find_definition": 1, "find_references": 1}
    assert tel.total == 2
    assert tel.by_lens["correctness"] == {"find_definition": 1, "find_references": 1}
    assert "security" not in tel.by_lens or tel.by_lens["security"] == {}
    assert tel.errors == {}
    assert tel.unresolved == {}
    assert tel.any_called("find_definition", "find_references") is True


def test_telemetry_records_zero_when_tools_go_uncalled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The expected-by-the-literature outcome must be distinguishable from a bug.

    Lin et al. (ISSTA 2026) dropped their MCP call-graph tool after observing
    the agent reach for grep instead. If that reproduces here, the cell must
    record it as a real zero, not as missing data.
    """
    _install(monkeypatch, lambda **_: _result('{"findings": []}'))
    review = review_diff(diff=_DIFF, model="m")

    tel = review.tool_telemetry
    assert tel.total == 0
    assert tel.calls == {}
    assert tel.any_called("find_definition", "find_references") is False


def test_telemetry_separates_unresolved_from_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """'Asked, nothing resolved' is not the same as 'the call failed'.

    A local variable resolves to an empty list with error=None; a denied or
    malformed call carries an error payload. Conflating them would hide whether
    the resolver or the model was at fault.
    """

    def _fake(**kwargs: Any) -> AgentResult:
        if kwargs["actor"] == "diff_reviewer_correctness":
            return _result(
                '{"findings": []}',
                [
                    # local variable -> resolves to nothing, no error
                    {
                        "name": "find_references",
                        "args": {"symbol": "path"},
                        "result": {"error": None, "references": [], "note": "did not resolve"},
                    },
                    # dispatch/authz refusal -> error payload
                    {
                        "name": "find_definition",
                        "args": {"symbol": "X"},
                        "result": {"error": "tool budget exceeded"},
                    },
                ],
            )
        return _result('{"findings": []}')

    _install(monkeypatch, _fake)
    tel = review_diff(diff=_DIFF, model="m").tool_telemetry

    assert tel.calls == {"find_references": 1, "find_definition": 1}
    assert tel.unresolved == {"find_references": 1}
    assert tel.errors == {"find_definition": 1}


def test_telemetry_sums_across_lenses(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fake(**kwargs: Any) -> AgentResult:
        return _result(
            '{"findings": []}',
            [
                {
                    "name": "find_definition",
                    "args": {"symbol": "ExpRun"},
                    "result": {"error": None, "definitions": [{"path": "x.py", "line": 1}]},
                }
            ],
        )

    _install(monkeypatch, _fake)
    tel = review_diff(diff=_DIFF, model="m").tool_telemetry

    # three lenses (correctness, security, style), one call each
    assert tel.calls == {"find_definition": 3}
    assert tel.total == 3
    assert sorted(tel.by_lens) == ["correctness", "security", "style"]


def test_telemetry_tolerates_malformed_entries(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fake(**kwargs: Any) -> AgentResult:
        return _result(
            '{"findings": []}',
            [
                {"args": {}, "result": {}},  # no name
                {"name": 7, "args": {}, "result": {}},  # non-str name
                {"name": "find_definition", "args": {}, "result": "not-a-dict"},
            ],
        )

    _install(monkeypatch, _fake)
    tel = review_diff(diff=_DIFF, model="m").tool_telemetry

    assert tel.calls == {"find_definition": 3}
    assert tel.errors == {}


def test_default_telemetry_is_empty_not_none() -> None:
    review = DiffReview()
    assert isinstance(review.tool_telemetry, ToolTelemetry)
    assert review.tool_telemetry.total == 0
