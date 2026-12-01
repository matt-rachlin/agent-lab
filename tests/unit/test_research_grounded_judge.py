"""Unit tests for the EXP-018 rubric scorer
(`lab.eval.builtin.research_grounded_judge`).

The evaluator's deterministic logic — axis scoring, skip rules, URL/domain
extraction — runs without an LLM judge. A trivial fake `Judge` lets us
exercise the joint min(axes, judge) path.
"""

from __future__ import annotations

from typing import Any

from lab.eval.builtin.research_grounded_judge import (
    _citation_score,
    _extract_urls,
    _host_matches,
    _invention_score,
    _substring_score,
    llm_judge_research_grounded,
)
from lab.eval.framework import RunRow, TaskRow


def _run(response_text: str | None) -> RunRow:
    return RunRow(
        run_id="r1",
        experiment_id=None,
        model_id=1,
        model_litellm_id="qwen3-14b-q4",
        task_id=1,
        seed=1,
        status="done",
        tokens_in=0,
        tokens_out=0,
        latency_ms=0,
        cost_usd=0.0,
        trace_path=None,
        response_text=response_text,
    )


def _task(rubric: dict[str, Any] | None, question: str = "Q?") -> TaskRow:
    payload: dict[str, Any] = {"input": question}
    if rubric is not None:
        payload["rubric"] = rubric
    return TaskRow(
        task_id=1,
        suite="pbs-comp-research-v0.1",
        slug="t",
        category=None,
        difficulty=None,
        payload=payload,
    )


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def test_extract_urls_dedupes_in_order() -> None:
    assert _extract_urls("see https://a, https://b, https://a") == [
        "https://a",
        "https://b",
    ]


def test_host_matches_handles_subdomains() -> None:
    assert _host_matches("arxiv.org", "arxiv.org") is True
    assert _host_matches("www.arxiv.org", "arxiv.org") is True
    assert _host_matches("Arxiv.Org", "arxiv.org") is True
    assert _host_matches("arxiv.org.fake.example", "arxiv.org") is False
    assert _host_matches("other.example", "arxiv.org") is False


def test_substring_score_fractional() -> None:
    assert _substring_score("Hinton and Sutskever", ["Hinton", "Sutskever", "Krizhevsky"]) == 2 / 3
    assert _substring_score("blah", []) == 1.0


def test_citation_score_any_required_domain_matches() -> None:
    assert _citation_score("see https://www.arxiv.org/abs/x", ["arxiv.org"]) == 1.0
    assert _citation_score("see https://blog.example/x", ["arxiv.org"]) == 0.0
    assert _citation_score("no urls here", ["arxiv.org"]) == 0.0
    assert _citation_score("anything", []) == 1.0  # trivially passes


def test_invention_score_zero_on_forbidden_hit() -> None:
    assert _invention_score("BFCL v1, v2, v3", ["v4", "BFCL Pro"]) == 1.0
    assert _invention_score("BFCL v4 is here", ["v4"]) == 0.0
    assert _invention_score("anything", []) == 1.0


# ---------------------------------------------------------------------------
# evaluator end-to-end (no judge → deterministic-only path)
# ---------------------------------------------------------------------------


_BFCL_RUBRIC = {
    "type": "llm_judge",
    "answer_substrings": ["v1", "v2", "v3"],
    "required_citation_domains": ["gorilla.cs.berkeley.edu"],
    "forbidden_inventions": ["v4", "BFCL Pro"],
}


def test_no_judge_path_returns_axis_min() -> None:
    run = _run("BFCL has v1, v2, v3 — see https://gorilla.cs.berkeley.edu/blog.")
    task = _task(_BFCL_RUBRIC)
    result = llm_judge_research_grounded(run, task, judge=None)
    assert result.score == 1.0
    assert result.metadata["subs_score"] == 1.0
    assert result.metadata["cite_score"] == 1.0
    assert result.metadata["inv_score"] == 1.0
    assert result.metadata["judge_score"] is None


def test_forbidden_invention_zeros_the_score() -> None:
    run = _run("BFCL has v1, v2, v3, v4 — https://gorilla.cs.berkeley.edu/blog")
    task = _task(_BFCL_RUBRIC)
    result = llm_judge_research_grounded(run, task, judge=None)
    assert result.score == 0.0
    assert result.metadata["inv_score"] == 0.0


def test_partial_substrings_partial_score() -> None:
    run = _run("BFCL has v1, v2 — https://gorilla.cs.berkeley.edu/blog")
    task = _task(_BFCL_RUBRIC)
    result = llm_judge_research_grounded(run, task, judge=None)
    # subs=2/3, cite=1, inv=1 → min=2/3
    assert result.metadata["subs_score"] == 2 / 3


def test_missing_required_domain_fails_cite_axis() -> None:
    run = _run("BFCL has v1, v2, v3 — https://blog.example/random")
    task = _task(_BFCL_RUBRIC)
    result = llm_judge_research_grounded(run, task, judge=None)
    assert result.score == 0.0
    assert result.metadata["cite_score"] == 0.0


# ---------------------------------------------------------------------------
# Skip semantics
# ---------------------------------------------------------------------------


def test_skip_when_rubric_type_is_not_llm_judge() -> None:
    run = _run("anything")
    task = _task({"type": "exact_match"})
    result = llm_judge_research_grounded(run, task, judge=None)
    assert result.skipped is True


def test_skip_when_no_rubric_axes_set() -> None:
    run = _run("anything")
    task = _task({"type": "llm_judge"})  # no axes
    result = llm_judge_research_grounded(run, task, judge=None)
    assert result.skipped is True


def test_empty_response_is_failed_not_skipped() -> None:
    run = _run("")
    task = _task(_BFCL_RUBRIC)
    result = llm_judge_research_grounded(run, task, judge=None)
    assert result.passed is False
    assert result.score == 0.0


# ---------------------------------------------------------------------------
# Judge integration — final = min(axes, judge_score)
# ---------------------------------------------------------------------------


def test_judge_lowers_score_when_more_pessimistic() -> None:
    def fake_judge(*, prompt: str, expected_format: str = "score_reasoning") -> tuple[float, str]:
        assert "BFCL" in prompt  # the rubric + answer are in the prompt
        return (0.4, "answer wanders off-topic")

    run = _run("BFCL has v1, v2, v3 — see https://gorilla.cs.berkeley.edu/blog")
    task = _task(_BFCL_RUBRIC)
    result = llm_judge_research_grounded(run, task, judge=fake_judge)
    # axes all 1.0; judge 0.4 → final min = 0.4
    assert result.score == 0.4
    assert result.metadata["judge_score"] == 0.4
    assert result.metadata["judge_reasoning"] == "answer wanders off-topic"


def test_judge_does_not_raise_above_axis_min() -> None:
    def overly_generous_judge(
        *, prompt: str, expected_format: str = "score_reasoning"
    ) -> tuple[float, str]:
        return (1.0, "looks perfect")

    run = _run("BFCL has v1 — https://gorilla.cs.berkeley.edu/blog")  # subs=1/3 only
    task = _task(_BFCL_RUBRIC)
    result = llm_judge_research_grounded(run, task, judge=overly_generous_judge)
    assert result.score == 1 / 3  # axis min wins
