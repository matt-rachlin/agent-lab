"""Unit tests for `lab.bodies.release_notes`."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from lab.bodies._archive.release_notes.body import (
    ReleaseNotes,
    _build_user_message,
    _changelog_unreleased,
    _commits_since,
    _last_tag,
    generate_release_notes,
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
def tagged_repo(tmp_path: Path) -> Path:
    """Repo with a v0.1 tag + 3 commits past it + CHANGELOG."""
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.email", "t@x"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.name", "T"], check=True)
    (tmp_path / "a.py").write_text("# a\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "a.py"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-q", "-m", "initial commit"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "tag", "v0.1"], check=True)
    # Two commits past the tag
    for msg in ("feat: add b", "fix: handle null in c"):
        (tmp_path / "b.py").write_text(f"# {msg}\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(tmp_path), "add", "b.py"], check=True)
        subprocess.run(["git", "-C", str(tmp_path), "commit", "-q", "-m", msg], check=True)
    (tmp_path / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [Unreleased]\n\n- Added: feature B\n- Fixed: null bug\n\n"
        "## [0.1]\n\n- initial\n",
        encoding="utf-8",
    )
    return tmp_path


def test_last_tag_returns_v01(tagged_repo: Path) -> None:
    assert _last_tag(repo_root=tagged_repo) == "v0.1"


def test_last_tag_empty_when_no_tags(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    assert _last_tag(repo_root=tmp_path) == ""


def test_commits_since_returns_only_post_tag(tagged_repo: Path) -> None:
    commits = _commits_since(repo_root=tagged_repo, ref="v0.1")
    assert len(commits) == 2
    assert any("add b" in c for c in commits)
    assert any("null in c" in c for c in commits)
    # The pre-tag "initial commit" must NOT be in the post-tag list.
    assert not any("initial commit" in c for c in commits)


def test_commits_since_with_empty_ref_returns_all(tagged_repo: Path) -> None:
    commits = _commits_since(repo_root=tagged_repo, ref="")
    assert len(commits) == 3


def test_changelog_unreleased_extracted(tagged_repo: Path) -> None:
    block = _changelog_unreleased(repo_root=tagged_repo)
    assert "feature B" in block
    assert "null bug" in block
    assert "initial" not in block  # next section, must stop


def test_build_user_message_includes_all_sections() -> None:
    msg = _build_user_message(
        last_tag="v0.1",
        commits=["abc msg1", "def msg2"],
        unreleased_block="- added X",
    )
    assert "v0.1" in msg
    assert "abc msg1" in msg
    assert "def msg2" in msg
    assert "added X" in msg


def test_build_user_message_handles_first_release() -> None:
    msg = _build_user_message(last_tag="", commits=["x msg"], unreleased_block="")
    assert "first release" in msg
    assert "(empty)" in msg


def test_generate_release_notes_wires_inputs(
    tagged_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: list[str] = []

    def _fake(**kwargs: Any) -> AgentResult:
        captured.append(str(kwargs.get("user") or ""))
        return _mk("## v0.2\n\n### Added\n- feature B\n\n### Fixed\n- null bug\n")

    monkeypatch.setattr("lab.bodies.release_notes.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.release_notes.body.run_agent", _fake)

    out = generate_release_notes(repo_root=tagged_repo)
    assert isinstance(out, ReleaseNotes)
    assert out.last_tag == "v0.1"
    assert out.commit_count == 2
    assert "v0.2" in out.notes
    # LAR saw both signals
    assert "add b" in captured[0]
    assert "feature B" in captured[0]


def test_generate_release_notes_rejects_nonexistent_root(tmp_path: Path) -> None:
    bogus = tmp_path / "nope"
    with pytest.raises(ValueError, match="is not a directory"):
        generate_release_notes(repo_root=bogus)
