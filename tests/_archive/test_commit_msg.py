"""Unit tests for `lab.bodies.commit_msg`."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from lab.bodies._archive.commit_msg.body import (
    CommitMessage,
    _staged_diff,
    _strip_fences,
    generate_commit_message,
)
from lab.platform.agent_runtime import AgentResult


class _FakeSettings:
    litellm_key = "k"
    code_root = Path("/tmp/never-used")


def _mk(text: str) -> AgentResult:
    return AgentResult(
        messages=[{"role": "assistant", "content": text}],
        tool_calls=0,
        tool_results=[],
        stop_reason="stop",
    )


@pytest.fixture
def staged_repo(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.email", "t@x"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.name", "T"], check=True)
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "a.py"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-q", "-m", "seed"], check=True)
    # Stage a real change
    (tmp_path / "a.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "a.py"], check=True)
    return tmp_path


def test_strip_fences_removes_diff_fence() -> None:
    raw = "```\nfeat: add y variable\n\nNeeded for downstream calc.\n```"
    assert "feat: add y variable" in _strip_fences(raw)
    assert "```" not in _strip_fences(raw)


def test_strip_fences_preserves_plain() -> None:
    assert _strip_fences("plain text\nmessage") == "plain text\nmessage"


def test_staged_diff_returns_diff_text(staged_repo: Path) -> None:
    diff = _staged_diff(repo_root=staged_repo)
    assert "+y = 2" in diff


def test_staged_diff_empty_when_clean(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.email", "t@x"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.name", "T"], check=True)
    assert _staged_diff(repo_root=tmp_path) == ""


def test_generate_commit_message_no_staged_changes_short_circuits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Empty staged diff → return canned 'no staged changes' WITHOUT calling
    the LAR (no point spending the token budget)."""
    called = {"n": 0}

    def _fake(**_: Any) -> AgentResult:
        called["n"] += 1
        return _mk("should not be called")

    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.email", "t@x"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.name", "T"], check=True)
    monkeypatch.setattr("lab.bodies.commit_msg.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.commit_msg.body.run_agent", _fake)

    out = generate_commit_message(repo_root=tmp_path)
    assert isinstance(out, CommitMessage)
    assert out.message == "(no staged changes)"
    assert out.diff_lines == 0
    assert out.stop == "empty_diff"
    assert called["n"] == 0


def test_generate_commit_message_happy_path(
    staged_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real staged change → diff passed to LAR; result stripped of fences."""
    captured_user: list[str] = []

    def _fake(**kwargs: Any) -> AgentResult:
        captured_user.append(str(kwargs.get("user") or ""))
        return _mk("```\nfeat(a): add y variable\n```")

    monkeypatch.setattr("lab.bodies.commit_msg.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.commit_msg.body.run_agent", _fake)

    out = generate_commit_message(repo_root=staged_repo)
    assert out.message == "feat(a): add y variable"
    assert out.diff_lines > 0
    assert "+y = 2" in captured_user[0]


def test_generate_commit_message_with_explicit_diff(monkeypatch: pytest.MonkeyPatch) -> None:
    """Passing `diff=` bypasses git invocation — useful for testing or
    when the caller already has the diff in hand."""

    def _fake(**kwargs: Any) -> AgentResult:
        user = str(kwargs.get("user") or "")
        assert "synthetic-diff" in user
        return _mk("fix: handle null case")

    monkeypatch.setattr("lab.bodies.commit_msg.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.commit_msg.body.run_agent", _fake)

    out = generate_commit_message(repo_root="/tmp", diff="--- synthetic-diff ---\n+x = 1")
    # /tmp exists but is not a git repo; the explicit-diff path skips _staged_diff
    # entirely, so no git invocation happens. The body uses /tmp only for the
    # repo_root sanity check (must be a directory, which /tmp is).
    assert out.message == "fix: handle null case"
    assert out.diff_lines > 0


def test_generate_commit_message_rejects_nonexistent_root(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="is not a directory"):
        generate_commit_message(repo_root=tmp_path / "nope")
