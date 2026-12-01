"""Tests for ``lab.platform.body_versioning.resolve_version_tag`` (ADR-056).

Uses a real tmp_path git repo (small, fast) rather than monkeypatching
subprocess, since the function's whole job is combining a path-derived
version folder name with a real ``git log`` call — a fake repo exercises
both without mocking away the thing under test.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from lab.platform.body_versioning import resolve_version_tag


def _init_repo(root: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "test"], cwd=root, check=True)


def _commit_all(root: Path, message: str) -> None:
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "commit", "-q", "-m", message], cwd=root, check=True)


def test_top_level_body_tags_default(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    body_dir = tmp_path / "coder"
    body_dir.mkdir()
    module = body_dir / "coder.py"
    module.write_text("def code(): ...\n", encoding="utf-8")
    _commit_all(tmp_path, "add coder v1")

    tag = resolve_version_tag(module)
    assert tag.startswith("default@")
    assert tag != "default@unknown"


def test_forked_body_tags_version_folder(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    body_dir = tmp_path / "coder"
    body_dir.mkdir()
    (body_dir / "coder.py").write_text("def code(): ...\n", encoding="utf-8")
    _commit_all(tmp_path, "add coder v1")

    v2_dir = body_dir / "v2"
    v2_dir.mkdir()
    v2_module = v2_dir / "coder.py"
    v2_module.write_text("def code(): ...  # improved\n", encoding="utf-8")
    _commit_all(tmp_path, "fork coder v2")

    tag = resolve_version_tag(v2_module)
    assert tag.startswith("v2@")
    assert tag != "v2@unknown"


def test_sha_is_repo_head_read_from_dot_git_without_the_git_binary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The sha is the repo HEAD, read from .git plain files — NOT via the
    git binary (which is absent in the sandbox images bodies run in). Prove
    it by wiping PATH so no `git` executable is reachable, then resolving:
    the sha must still match `git rev-parse --short HEAD` computed with git
    available."""
    _init_repo(tmp_path)
    body_dir = tmp_path / "coder"
    body_dir.mkdir()
    module = body_dir / "coder.py"
    module.write_text("def code(): ...\n", encoding="utf-8")
    _commit_all(tmp_path, "add coder")
    expected = subprocess.run(
        ["git", "rev-parse", "--short=7", "HEAD"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()

    monkeypatch.setenv("PATH", "")  # no git binary reachable
    tag = resolve_version_tag(module)

    assert tag == f"default@{expected}"


def test_sha_tracks_repo_head_changes(tmp_path: Path) -> None:
    """Since the tag records repo HEAD (a fully-reproducible checkout id),
    a new commit anywhere advances the sha — the folder part stays stable,
    which is what distinguishes v1 from v2."""
    _init_repo(tmp_path)
    body_dir = tmp_path / "coder"
    body_dir.mkdir()
    (body_dir / "coder.py").write_text("def code(): ...\n", encoding="utf-8")
    _commit_all(tmp_path, "add coder")
    tag_before = resolve_version_tag(body_dir / "coder.py")

    (tmp_path / "unrelated.py").write_text("x = 1\n", encoding="utf-8")
    _commit_all(tmp_path, "unrelated change")
    tag_after = resolve_version_tag(body_dir / "coder.py")

    assert tag_before.startswith("default@")
    assert tag_after.startswith("default@")
    assert tag_before != tag_after  # HEAD advanced


def test_sha_readable_via_packed_refs(tmp_path: Path) -> None:
    """After `git pack-refs`, the loose ref file is gone and HEAD's ref
    lives in packed-refs — the reader must fall through to it."""
    _init_repo(tmp_path)
    (tmp_path / "f.py").write_text("x = 1\n", encoding="utf-8")
    _commit_all(tmp_path, "c1")
    subprocess.run(["git", "pack-refs", "--all"], cwd=tmp_path, check=True)
    expected = subprocess.run(
        ["git", "rev-parse", "--short=7", "HEAD"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()

    tag = resolve_version_tag(tmp_path / "f.py")
    assert tag == f"default@{expected}"


def test_directory_path_resolves_same_as_its_module(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    body_dir = tmp_path / "coder"
    body_dir.mkdir()
    module = body_dir / "coder.py"
    module.write_text("def code(): ...\n", encoding="utf-8")
    _commit_all(tmp_path, "add coder")

    assert resolve_version_tag(module) == resolve_version_tag(body_dir)


def test_nonexistent_path_falls_back_to_unknown_sha_without_raising(tmp_path: Path) -> None:
    ghost = tmp_path / "no" / "such" / "coder.py"
    tag = resolve_version_tag(ghost)
    assert tag == "default@unknown"


def test_no_git_repo_falls_back_without_raising(tmp_path: Path) -> None:
    body_dir = tmp_path / "coder"
    body_dir.mkdir()
    module = body_dir / "coder.py"
    module.write_text("def code(): ...\n", encoding="utf-8")

    tag = resolve_version_tag(module)
    assert tag == "default@unknown"


@pytest.mark.parametrize(
    ("relative", "expected_prefix"),
    [("v2/coder.py", "v2@"), ("v10/coder.py", "v10@"), ("coder.py", "default@")],
)
def test_version_folder_pattern_matches_any_digit_count(
    tmp_path: Path, relative: str, expected_prefix: str
) -> None:
    _init_repo(tmp_path)
    body_dir = tmp_path / "coder"
    body_dir.mkdir()
    module = body_dir / relative
    module.parent.mkdir(parents=True, exist_ok=True)
    module.write_text("def code(): ...\n", encoding="utf-8")
    _commit_all(tmp_path, "add")

    assert resolve_version_tag(module).startswith(expected_prefix)
