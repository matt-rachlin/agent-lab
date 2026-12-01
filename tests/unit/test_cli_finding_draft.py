"""Tests for `lab finding draft <slug>` — the containerized drafter verb.

Container dispatch is mocked (``run_body_in_container``); under test are the
fence-strip, the frontmatter check, the file write, and error handling. Also
covers the standalone frontmatter helper. No container / GPU / LLM is touched.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

from lab._container_invoke import ContainerInvokeError
from lab._finding_frontmatter import check_frontmatter, strip_code_fences
from lab.cli import finding_app

_VALID_DRAFT = """---
doc_id: F-999
title: A finding
kind: finding
status: draft
---

# F-999 — A finding

TL;DR: it works.
"""


def test_finding_draft_writes_and_reports_ok(tmp_path: Path) -> None:
    dest = tmp_path / "F-999-draft.md"
    runner = CliRunner()
    with patch("lab._container_invoke.run_body_in_container", return_value=_VALID_DRAFT) as m:
        result = runner.invoke(finding_app, ["draft", "EXP-041", "--out", str(dest)])
    assert result.exit_code == 0, result.stdout
    assert dest.exists()
    assert dest.read_text(encoding="utf-8").startswith("---\ndoc_id: F-999")
    assert "frontmatter ok" in result.stdout
    kwargs = m.call_args.kwargs
    assert kwargs["runner"] == "scripts/run_finding_drafter.py"
    assert kwargs["spec"] == "conf/agents/text-only-litellm-with-lab.yaml"
    assert kwargs["args"] == ["--slug", "EXP-041", "--model", "gemma4-12b"]


def test_finding_draft_strips_leading_fence(tmp_path: Path) -> None:
    fenced = "```markdown\n" + _VALID_DRAFT + "```\n"
    dest = tmp_path / "out.md"
    runner = CliRunner()
    with patch("lab._container_invoke.run_body_in_container", return_value=fenced):
        result = runner.invoke(finding_app, ["draft", "EXP-041", "--out", str(dest)])
    assert result.exit_code == 0, result.stdout
    # The written file has the fence removed -> starts at byte 0 with '---'.
    assert dest.read_text(encoding="utf-8").startswith("---")
    assert "frontmatter ok" in result.stdout


def test_finding_draft_reports_invalid_frontmatter(tmp_path: Path) -> None:
    bad = "# F-999 — no frontmatter here\n\nbody\n"
    dest = tmp_path / "out.md"
    runner = CliRunner()
    with patch("lab._container_invoke.run_body_in_container", return_value=bad):
        result = runner.invoke(finding_app, ["draft", "EXP-041", "--out", str(dest)])
    # Still exit 0 (draft written for review) but check FAILED is surfaced.
    assert result.exit_code == 0, result.stdout
    assert dest.exists()
    assert "frontmatter check FAILED" in result.stdout
    assert "m docs lint" in result.stdout


def test_finding_draft_empty_exits_1(tmp_path: Path) -> None:
    dest = tmp_path / "out.md"
    runner = CliRunner()
    with patch("lab._container_invoke.run_body_in_container", return_value="   \n  "):
        result = runner.invoke(finding_app, ["draft", "EXP-041", "--out", str(dest)])
    assert result.exit_code == 1
    assert "empty draft" in result.stdout
    assert not dest.exists()


def test_finding_draft_container_failure_exits_1(tmp_path: Path) -> None:
    dest = tmp_path / "out.md"
    runner = CliRunner()
    with patch(
        "lab._container_invoke.run_body_in_container",
        side_effect=ContainerInvokeError("boom"),
    ):
        result = runner.invoke(finding_app, ["draft", "EXP-041", "--out", str(dest)])
    assert result.exit_code == 1
    assert "drafter failed" in result.stdout


# --- standalone frontmatter helper (parity with EXP-025 driver) ---


def test_strip_code_fences_only_when_leading() -> None:
    # Leading fence stripped.
    assert strip_code_fences("```markdown\n---\nx: 1\n---\n```").startswith("---")
    # No leading fence -> untouched (inner fenced block preserved).
    doc = "---\nx: 1\n---\n\n```py\nprint(1)\n```"
    assert strip_code_fences(doc) == doc


def test_check_frontmatter_ok_and_missing() -> None:
    ok = check_frontmatter(_VALID_DRAFT)
    assert ok["ok"] is True
    assert ok["missing"] == []
    assert ok["kind_finding"] is True

    none = check_frontmatter("# no frontmatter\n")
    assert none["ok"] is False
    assert none["reason"] == "no frontmatter block"

    wrong_kind = check_frontmatter("---\ndoc_id: F-1\ntitle: t\nkind: adr\nstatus: draft\n---\n\nx")
    assert wrong_kind["ok"] is False
    assert wrong_kind["kind_finding"] is False
