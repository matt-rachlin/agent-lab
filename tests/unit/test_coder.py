"""Unit tests for `lab.bodies.coder`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from lab.bodies.coder.body import (
    _fs_grep_impl,
    _fs_read_impl,
    _git_diff_impl,
    _propose_patch_impl,
    _repo_map_query_impl,
    _resolve_in_root,
    code,
)
from lab.platform.agent_runtime import AgentResult


class _FakeSettings:
    litellm_key = "k"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "alpha.py").write_text("def alpha():\n    return 1\n", encoding="utf-8")
    (tmp_path / "src" / "beta.py").write_text("def beta():\n    return 2\n", encoding="utf-8")
    return tmp_path


def test_resolve_in_root_rejects_escape(repo: Path) -> None:
    with pytest.raises(ValueError, match="outside root"):
        _resolve_in_root(repo, "../etc/passwd")


def test_fs_grep_finds_symbol(repo: Path) -> None:
    impl = _fs_grep_impl(root=repo)
    out = impl("alpha", max_results=10)
    assert "matches" in out
    assert any(m["file"].endswith("alpha.py") for m in out["matches"])


def test_fs_read_returns_window(repo: Path) -> None:
    impl = _fs_read_impl(root=repo)
    out = impl("src/alpha.py", start_line=1, end_line=2)
    assert "error" not in out
    assert "def alpha" in out["text"]


def test_repo_map_query_finds_symbol(repo: Path) -> None:
    impl = _repo_map_query_impl(root=repo)
    out = impl("alpha")
    assert any(h["name"] == "alpha" for h in out["hits"])


def test_propose_patch_creates_diff(repo: Path) -> None:
    touched: list[str] = []
    patches: list[str] = []
    impl = _propose_patch_impl(root=repo, files_touched=touched, patches=patches)
    out = impl(
        file="src/alpha.py",
        old_text="def alpha():\n    return 1\n",
        new_text="def alpha():\n    return 42\n",
    )
    assert "error" not in out
    assert out["file"] == "src/alpha.py"
    assert "-    return 1" in out["diff"]
    assert "+    return 42" in out["diff"]
    assert "src/alpha.py" in touched
    assert patches == [out["diff"]]


def test_propose_patch_rejects_missing_old_text(repo: Path) -> None:
    impl = _propose_patch_impl(root=repo, files_touched=[], patches=[])
    out = impl(file="src/alpha.py", old_text="not in file", new_text="anything")
    assert "error" in out


def test_propose_patch_rejects_path_escape(repo: Path) -> None:
    impl = _propose_patch_impl(root=repo, files_touched=[], patches=[])
    out = impl(file="../etc/passwd", old_text="root", new_text="evil")
    assert "error" in out


def test_propose_patch_does_not_write_to_disk(repo: Path) -> None:
    """Cardinal rule: propose_patch is read-only. The file on disk MUST NOT
    change after the call."""
    target = repo / "src" / "alpha.py"
    before = target.read_text(encoding="utf-8")
    impl = _propose_patch_impl(root=repo, files_touched=[], patches=[])
    impl(
        file="src/alpha.py",
        old_text="def alpha():\n    return 1\n",
        new_text="def alpha():\n    return 999\n",
    )
    after = target.read_text(encoding="utf-8")
    assert before == after


def test_git_diff_handles_missing_git(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Force the "no git" path.
    monkeypatch.setattr("lab.bodies.coder.body.shutil.which", lambda _x: None)
    impl = _git_diff_impl(root=repo)
    out = impl()
    assert "error" in out


def test_git_diff_rejects_dangerous_ref(repo: Path) -> None:
    impl = _git_diff_impl(root=repo)
    out = impl(base_ref="--evil")
    assert "error" in out


def test_code_wires_tools_and_auth(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The body should pass the five expected tools and use
    allow_side_effects={"read"} (no external_read, no writes)."""
    captured: dict[str, Any] = {}

    fake = AgentResult(
        messages=[
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{"id": "g1", "function": {"name": "fs_grep"}}],
            },
            {"role": "tool", "tool_call_id": "g1", "content": "{}"},
            {"role": "assistant", "content": "Added a docstring."},
        ],
        tool_calls=1,
        tool_results=[
            {"name": "fs_grep", "args": {"pattern": "alpha"}, "result": {"matches": []}},
        ],
        stop_reason="stop",
    )

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        captured["tools"] = [t.name for t in kwargs.get("tools") or []]
        captured["allow_side_effects"] = kwargs.get("allow_side_effects")
        captured["actor"] = kwargs.get("actor")
        captured["user"] = kwargs.get("user")
        return fake

    monkeypatch.setattr("lab.bodies.coder.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.coder.body.run_agent", _fake_run_agent)

    out = code(task="Add a docstring", repo_root=str(repo))

    assert set(captured["tools"]) == {
        "fs_grep",
        "fs_read",
        "git_diff",
        "repo_map_query",
        "propose_patch",
    }
    # Auth posture: read-only — propose_patch never writes.
    assert captured["allow_side_effects"] == frozenset({"read"})
    assert captured["actor"] == "coder"
    assert str(repo.resolve()) in captured["user"]
    assert isinstance(out, dict)
    assert out["explanation"] == "Added a docstring."
    assert out["patch"] == ""  # no propose_patch fired in this mock
    assert out["files_touched"] == []
    assert out["stop"] == "stop"


def test_code_rejects_bad_repo_root(tmp_path: Path) -> None:
    bogus = tmp_path / "no-such-dir"
    with pytest.raises(ValueError, match="is not a directory"):
        code(task="x", repo_root=str(bogus))


def test_code_collects_patches_from_propose_patch_calls(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the model calls propose_patch, the returned patches accumulate
    into result.patch and result.files_touched."""

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        # Find propose_patch in tools and call it twice to simulate the model.
        tools = {t.name: t for t in kwargs["tools"]}
        propose = tools["propose_patch"].impl
        propose(
            file="src/alpha.py",
            old_text="def alpha():\n    return 1\n",
            new_text="def alpha():\n    return 9\n",
        )
        propose(
            file="src/beta.py",
            old_text="def beta():\n    return 2\n",
            new_text="def beta():\n    return 10\n",
        )
        return AgentResult(
            messages=[{"role": "assistant", "content": "Changed both."}],
            tool_calls=2,
            tool_results=[],
            stop_reason="stop",
        )

    monkeypatch.setattr("lab.bodies.coder.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.coder.body.run_agent", _fake_run_agent)

    out = code(task="bump returns", repo_root=str(repo))
    assert "src/alpha.py" in out["patch"]
    assert "src/beta.py" in out["patch"]
    assert out["files_touched"] == ["src/alpha.py", "src/beta.py"]
    assert out["explanation"] == "Changed both."
