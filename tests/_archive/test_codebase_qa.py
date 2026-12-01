"""Unit tests for `lab.bodies.codebase_qa`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from lab.bodies._archive.codebase_qa.body import (
    CodebaseAnswer,
    _fs_grep_impl,
    _fs_list_impl,
    _fs_read_impl,
    _resolve_in_root,
    answer_codebase_question,
)
from lab.platform.agent_runtime import AgentResult


class _FakeSettings:
    litellm_key = "k"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "foo.py").write_text(
        "def alpha():\n    return 1\n\ndef beta():\n    return 2\n", encoding="utf-8"
    )
    (tmp_path / "src" / "bar.py").write_text(
        "from .foo import alpha\nprint(alpha())\n", encoding="utf-8"
    )
    (tmp_path / "README.md").write_text("# Project\nAlpha is a function.\n", encoding="utf-8")
    return tmp_path


def test_resolve_in_root_accepts_inside(project: Path) -> None:
    p = _resolve_in_root(project, "src/foo.py")
    assert p == (project / "src" / "foo.py").resolve()


def test_resolve_in_root_rejects_parent_escape(project: Path) -> None:
    with pytest.raises(ValueError, match="outside root"):
        _resolve_in_root(project, "../etc/passwd")


def test_resolve_in_root_rejects_absolute_outside(project: Path) -> None:
    with pytest.raises(ValueError, match="outside root"):
        _resolve_in_root(project, "/etc/hostname")


def test_fs_grep_finds_symbol(project: Path) -> None:
    grep_log: list[str] = []
    impl = _fs_grep_impl(root=project, grep_log=grep_log)
    out = impl("alpha", max_results=10)
    assert "matches" in out
    found_files = {m["file"] for m in out["matches"]}
    # alpha appears in foo.py (def), bar.py (import + call), README.md (text)
    assert any(f.endswith("foo.py") for f in found_files)
    assert any(f.endswith("bar.py") for f in found_files)
    assert "alpha" in grep_log


def test_fs_grep_rejects_path_escape(project: Path) -> None:
    impl = _fs_grep_impl(root=project, grep_log=[])
    out = impl("anything", path_glob="../etc")
    assert "error" in out
    assert out["matches"] == []


def test_fs_read_returns_line_numbered_window(project: Path) -> None:
    files_read: list[str] = []
    impl = _fs_read_impl(root=project, files_read=files_read)
    out = impl("src/foo.py", start_line=1, end_line=3)
    assert "error" not in out
    assert out["path"] == "src/foo.py"
    assert out["start_line"] == 1
    assert "1:" in out["text"]
    assert "def alpha" in out["text"]
    assert "src/foo.py" in files_read


def test_fs_read_rejects_directory(project: Path) -> None:
    impl = _fs_read_impl(root=project, files_read=[])
    out = impl("src", start_line=1, end_line=10)
    assert "error" in out
    assert "not a file" in out["error"]


def test_fs_read_rejects_path_escape(project: Path) -> None:
    impl = _fs_read_impl(root=project, files_read=[])
    out = impl("../etc/hostname")
    assert "error" in out


def test_fs_list_returns_entries(project: Path) -> None:
    impl = _fs_list_impl(root=project)
    out = impl(".")
    names = {e["name"] for e in out["entries"]}
    assert "src" in names
    assert "README.md" in names


def test_fs_list_rejects_file(project: Path) -> None:
    impl = _fs_list_impl(root=project)
    out = impl("README.md")
    assert "error" in out
    assert "not a directory" in out["error"]


def test_answer_codebase_question_wires_tools(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The body should pass exactly fs_grep + fs_read + fs_list to run_agent,
    and the result should surface files_read + grep_queries."""
    captured_tools: list[str] = []
    captured_root_user: list[str] = []

    fake = AgentResult(
        messages=[
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{"id": "g1", "function": {"name": "fs_grep"}}],
            },
            {"role": "tool", "tool_call_id": "g1", "content": "{}"},
            {"role": "assistant", "content": "Defined in src/foo.py:1."},
        ],
        tool_calls=1,
        tool_results=[
            {"name": "fs_grep", "args": {"pattern": "alpha"}, "result": {"matches": []}},
        ],
        stop_reason="stop",
    )

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        captured_tools.extend(t.name for t in kwargs.get("tools") or [])
        captured_root_user.append(str(kwargs.get("user") or ""))
        return fake

    monkeypatch.setattr("lab.bodies.codebase_qa.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.codebase_qa.body.run_agent", _fake_run_agent)

    out = answer_codebase_question(
        question="Where is alpha defined?",
        root=project,
    )
    assert isinstance(out, CodebaseAnswer)
    assert set(captured_tools) == {"fs_grep", "fs_read", "fs_list"}
    # Root is surfaced in the user prompt so the model knows what it's looking at.
    assert str(project.resolve()) in captured_root_user[0]
    assert out.answer == "Defined in src/foo.py:1."


def test_answer_codebase_question_rejects_nonexistent_root(tmp_path: Path) -> None:
    bogus = tmp_path / "does-not-exist"
    with pytest.raises(ValueError, match="is not a directory"):
        answer_codebase_question(question="x", root=bogus)
