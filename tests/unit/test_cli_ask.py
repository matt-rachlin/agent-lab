"""Tests for `lab ask` — the containerized research_assistant verb (ADR-042).

The container dispatch is mocked (``run_body_in_container``); the wiring under
test is the render/plumbing: JSON -> ResearchAnswer -> draft + claim table +
counts + source paths, the ``--json`` passthrough, and error handling.
No container / GPU / KB is touched.
"""

from __future__ import annotations

import json
from unittest.mock import patch

from typer.testing import CliRunner

from lab._container_invoke import ContainerInvokeError
from lab.bodies.research_assistant import GroundedClaim, ResearchAnswer
from lab.cli import app


def _answer_json() -> str:
    ans = ResearchAnswer(
        question="does sympy simplify x - x to 0?",
        draft="Yes, x - x simplifies to 0.",
        claims=[
            GroundedClaim(
                text="x - x = 0",
                verifier="sympy_eval",
                verdict="verified",
                evidence={"result": "0"},
            ),
            GroundedClaim(
                text="this is prose commentary",
                verifier="none",
                verdict="unverified",
                evidence={"reason": "prose_not_verifiable"},
            ),
        ],
        retrieval_hits=[
            {"source_url": "kb/algebra.md", "text": "..."},
            {"section_path": "kb/notes.md", "text": "..."},
            {"source_url": "kb/algebra.md", "text": "dup path"},
        ],
    )
    return ans.model_dump_json()


def test_ask_renders_draft_claims_counts_sources() -> None:
    runner = CliRunner()
    with patch("lab._container_invoke.run_body_in_container", return_value=_answer_json()) as m:
        result = runner.invoke(app, ["ask", "does sympy simplify x - x to 0?"])
    assert result.exit_code == 0, result.stdout
    out = result.stdout
    assert "simplifies to 0" in out  # draft
    assert "sympy_eval" in out  # verifier column
    assert "verified" in out  # verdict cell + counts
    assert "unverified" in out
    assert "1 verified" in out  # counts line
    assert "1 unverified" in out
    assert "kb/algebra.md" in out  # source path
    # de-duped sources: the repeated path appears once in the sources block.
    assert out.count("- kb/algebra.md") == 1
    # The verb passed the right runner + spec through the dispatch machinery.
    kwargs = m.call_args.kwargs
    assert kwargs["runner"] == "scripts/run_research_assistant.py"
    assert kwargs["spec"] == "conf/agents/research-assistant.yaml"
    assert kwargs["args"] == [
        "--question",
        "does sympy simplify x - x to 0?",
        "--model",
        "deepseek-r1-7b",
        "--k",
        "8",
    ]


def test_ask_passes_model_and_k_overrides() -> None:
    runner = CliRunner()
    with patch("lab._container_invoke.run_body_in_container", return_value=_answer_json()) as m:
        result = runner.invoke(app, ["ask", "q?", "--model", "glm-5.1-cloud", "--k", "3"])
    assert result.exit_code == 0, result.stdout
    assert m.call_args.kwargs["args"] == [
        "--question",
        "q?",
        "--model",
        "glm-5.1-cloud",
        "--k",
        "3",
    ]


def test_ask_json_emits_raw_json_only() -> None:
    runner = CliRunner()
    raw = _answer_json()
    with patch("lab._container_invoke.run_body_in_container", return_value=raw):
        result = runner.invoke(app, ["ask", "q?", "--json"])
    assert result.exit_code == 0, result.stdout
    # stdout is parseable as the raw ResearchAnswer, not the rendered table.
    parsed = json.loads(result.stdout)
    assert parsed["question"] == "does sympy simplify x - x to 0?"
    assert "── draft ──" not in result.stdout


def test_ask_container_failure_exits_1() -> None:
    runner = CliRunner()
    with patch(
        "lab._container_invoke.run_body_in_container",
        side_effect=ContainerInvokeError("container exited 2"),
    ):
        result = runner.invoke(app, ["ask", "q?"])
    assert result.exit_code == 1
    assert "research-assistant failed" in result.stdout


def test_ask_bad_json_exits_1() -> None:
    runner = CliRunner()
    with patch("lab._container_invoke.run_body_in_container", return_value="not json{"):
        result = runner.invoke(app, ["ask", "q?"])
    assert result.exit_code == 1
    assert "could not parse" in result.stdout
