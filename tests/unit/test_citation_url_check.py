"""Unit tests for `lab.eval.builtin.citation_url_check`."""

from __future__ import annotations

from lab.eval.builtin.citation_url_check import (
    _domain_match,
    _extract_hosts,
    citation_url_check,
)
from lab.eval.framework import RunRow, TaskRow


def _task(required: list[str] | None) -> TaskRow:
    payload = {"rubric": {"required_citation_domains": required}} if required is not None else {}
    return TaskRow(
        task_id=1,
        suite="x",
        slug="x",
        category=None,
        difficulty=None,
        payload=payload,
    )


def _run(text: str) -> RunRow:
    return RunRow(
        run_id="r",
        experiment_id=1,
        model_id=1,
        model_litellm_id="m",
        task_id=1,
        seed=1,
        status="done",
        tokens_in=0,
        tokens_out=0,
        latency_ms=0,
        cost_usd=0.0,
        trace_path="",
        response_text=text,
    )


def test_extract_hosts_finds_multiple() -> None:
    text = "see https://arxiv.org/abs/2310.06770 and http://gorilla.cs.berkeley.edu/x"
    hosts = _extract_hosts(text)
    assert "arxiv.org" in hosts
    assert "gorilla.cs.berkeley.edu" in hosts


def test_domain_match_exact() -> None:
    assert _domain_match("arxiv.org", "arxiv.org") is True


def test_domain_match_subdomain() -> None:
    assert _domain_match("export.arxiv.org", "arxiv.org") is True


def test_domain_match_no_match() -> None:
    assert _domain_match("evil.com", "arxiv.org") is False


def test_citation_url_check_full_match() -> None:
    task = _task(["arxiv.org", "gorilla.cs.berkeley.edu"])
    run = _run("cite https://arxiv.org/abs/X and https://gorilla.cs.berkeley.edu/y")
    out = citation_url_check(run, task)
    assert out.passed is True
    assert out.score == 1.0
    assert out.metadata["matched_domains"] == ["arxiv.org", "gorilla.cs.berkeley.edu"]


def test_citation_url_check_partial_match() -> None:
    task = _task(["arxiv.org", "gorilla.cs.berkeley.edu"])
    run = _run("only https://arxiv.org/abs/X here")
    out = citation_url_check(run, task)
    assert out.passed is False
    assert out.score == 0.5
    assert out.metadata["matched_domains"] == ["arxiv.org"]


def test_citation_url_check_no_match() -> None:
    task = _task(["arxiv.org"])
    run = _run("see https://example.com/x")
    out = citation_url_check(run, task)
    assert out.passed is False
    assert out.score == 0.0


def test_citation_url_check_no_required_skips() -> None:
    task = _task(None)
    run = _run("anything")
    out = citation_url_check(run, task)
    assert out.skipped is True


def test_citation_url_check_empty_response_fails() -> None:
    task = _task(["arxiv.org"])
    run = _run("")
    out = citation_url_check(run, task)
    assert out.passed is False
    assert out.skipped is False


def test_citation_url_check_subdomain_counts() -> None:
    task = _task(["arxiv.org"])
    run = _run("https://export.arxiv.org/abs/X")
    out = citation_url_check(run, task)
    assert out.passed is True
