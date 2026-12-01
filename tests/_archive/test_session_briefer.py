"""Unit tests for `lab.bodies.session_briefer`."""

from __future__ import annotations

import datetime as _dt
import subprocess
from pathlib import Path
from typing import Any

import pytest

from lab.bodies._archive.session_briefer.body import (
    SessionBrief,
    _build_user_message,
    _changelog_unreleased,
    _git_log_since,
    _todays_daily_log,
    brief_session,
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
def fake_repo(tmp_path: Path) -> Path:
    """Build a tiny repo with one commit + a daily log + CHANGELOG."""
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.email", "t@x"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.name", "T"], check=True)
    (tmp_path / "x.txt").write_text("seed\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "x.txt"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-q", "-m", "seed commit"], check=True)
    today = _dt.date.today().isoformat()
    log_dir = tmp_path / "docs" / "log"
    log_dir.mkdir(parents=True)
    (log_dir / f"{today}.md").write_text(
        "# today\n\n## Did\n- thing 1\n- thing 2\n", encoding="utf-8"
    )
    (tmp_path / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [Unreleased]\n\n- pending feature A\n- pending bug fix B\n\n"
        "## [1.0.0]\n\n- shipped X\n",
        encoding="utf-8",
    )
    return tmp_path


def test_git_log_since_returns_recent_commits(fake_repo: Path) -> None:
    commits = _git_log_since(repo_root=fake_repo, since="1 day ago")
    assert len(commits) == 1
    assert "seed commit" in commits[0]


def test_git_log_since_returns_empty_outside_window(fake_repo: Path) -> None:
    commits = _git_log_since(repo_root=fake_repo, since="100 years")
    # "100 years" is parsed as "100 years ago" → seed commit is within that window.
    # Use a future date to actually get 0.
    commits = _git_log_since(repo_root=fake_repo, since="2099-01-01")
    assert commits == []


def test_todays_daily_log_finds_today(fake_repo: Path) -> None:
    path, tail = _todays_daily_log(repo_root=fake_repo)
    assert path is not None
    assert path.name == f"{_dt.date.today().isoformat()}.md"
    assert "thing 1" in tail


def test_todays_daily_log_missing(tmp_path: Path) -> None:
    path, tail = _todays_daily_log(repo_root=tmp_path)
    assert path is None
    assert tail == ""


def test_changelog_unreleased_extracts_section(fake_repo: Path) -> None:
    block = _changelog_unreleased(repo_root=fake_repo)
    assert "pending feature A" in block
    assert "pending bug fix B" in block
    # MUST NOT include the next-section content.
    assert "shipped X" not in block


def test_changelog_unreleased_no_file(tmp_path: Path) -> None:
    assert _changelog_unreleased(repo_root=tmp_path) == ""


def test_build_user_message_contains_all_three_sections() -> None:
    msg = _build_user_message(
        commits=["abc def msg"],
        daily_log_path=Path("/tmp/2026-06-16.md"),
        daily_log_tail="log tail content",
        unreleased_block="unreleased content",
        since="8 hours ago",
    )
    assert "Recent commits" in msg
    assert "abc def msg" in msg
    assert "Today's daily log" in msg
    assert "log tail content" in msg
    assert "Unreleased" in msg
    assert "unreleased content" in msg
    assert "8 hours ago" in msg


def test_build_user_message_handles_empty_signals() -> None:
    msg = _build_user_message(
        commits=[],
        daily_log_path=None,
        daily_log_tail="",
        unreleased_block="",
        since="8 hours ago",
    )
    assert "(none in this window)" in msg
    assert "no daily log file" in msg
    assert "(empty)" in msg


def test_brief_session_wires_signals_into_prompt(
    fake_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The body must call run_agent ONCE, with all three signals visible in
    the user message, and return a SessionBrief carrying them."""
    captured_user: list[str] = []

    def _fake(**kwargs: Any) -> AgentResult:
        captured_user.append(str(kwargs.get("user") or ""))
        return _mk("Brief: shipped seed commit. No blockers. Look at next: ...")

    monkeypatch.setattr("lab.bodies.session_briefer.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.session_briefer.body.run_agent", _fake)

    out = brief_session(repo_root=fake_repo, since="1 day ago")
    assert isinstance(out, SessionBrief)
    assert out.commit_count == 1
    assert "seed commit" in out.commits[0]
    assert "pending feature A" in out.unreleased_block
    assert out.brief.startswith("Brief:")
    # The model saw all three sources.
    assert "seed commit" in captured_user[0]
    assert "thing 1" in captured_user[0]
    assert "pending feature A" in captured_user[0]


def test_brief_session_rejects_nonexistent_root(tmp_path: Path) -> None:
    bogus = tmp_path / "nope"
    with pytest.raises(ValueError, match="is not a directory"):
        brief_session(repo_root=bogus)
