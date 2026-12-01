"""Unit tests for `lab.bodies.agentless` — three-phase SWE-bench baseline."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from lab.bodies.agentless.body import (
    AgentlessConfig,
    _anchor_paths_for_hints,
    _build_localize_user,
    _detect_test_cmd,
    _issue_path_hints,
    _parse_localize_json,
    _strip_diff_fence,
    agentless,
)
from lab.platform.agent_runtime import AgentResult


class _FakeSettings:
    litellm_key = "k"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Synthetic 3-file Python repo for localize+repair tests."""
    src = tmp_path / "src"
    src.mkdir()
    (src / "alpha.py").write_text(
        "def alpha(x):\n    # buggy: off by one\n    return x + 2\n",
        encoding="utf-8",
    )
    (src / "beta.py").write_text(
        "from .alpha import alpha\n\n\ndef beta(y):\n    return alpha(y) * 2\n",
        encoding="utf-8",
    )
    (src / "gamma.py").write_text(
        "def gamma():\n    return 'no relation'\n",
        encoding="utf-8",
    )
    return tmp_path


def _agent_result(text: str) -> AgentResult:
    return AgentResult(
        messages=[{"role": "assistant", "content": text}],
        tool_calls=0,
        tool_results=[],
        stop_reason="stop",
    )


def test_parse_localize_json_handles_fenced() -> None:
    raw = '```json\n{"files": ["a.py"], "functions": ["a.f"], "reasoning": "x"}\n```'
    files, functions, reasoning = _parse_localize_json(raw)
    assert files == ["a.py"]
    assert functions == ["a.f"]
    assert reasoning == "x"


def test_parse_localize_json_handles_garbage() -> None:
    files, functions, reasoning = _parse_localize_json("totally not json")
    assert files == []
    assert functions == []
    assert reasoning.startswith("totally")


def test_strip_diff_fence_handles_diff_block() -> None:
    raw = "```diff\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-old\n+new\n```"
    out = _strip_diff_fence(raw)
    assert out.startswith("--- a/x.py")
    assert "+new" in out


def test_strip_diff_fence_handles_unfenced() -> None:
    raw = "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-old\n+new"
    out = _strip_diff_fence(raw)
    assert out.endswith("\n")
    assert "+new" in out


def test_build_localize_user_includes_signatures(repo: Path) -> None:
    cfg = AgentlessConfig(use_pagerank=False)
    user = _build_localize_user(repo_root=repo, issue="alpha is buggy", config=cfg)
    assert "alpha is buggy" in user
    # All three files should surface in the top-files block.
    assert "src/alpha.py" in user
    assert "src/beta.py" in user
    assert "def alpha" in user


def test_detect_test_cmd_default(tmp_path: Path) -> None:
    assert _detect_test_cmd(tmp_path) == "pytest -x"


def test_detect_test_cmd_makefile(tmp_path: Path) -> None:
    (tmp_path / "Makefile").write_text("test:\n\techo hi\n", encoding="utf-8")
    assert _detect_test_cmd(tmp_path) == "make test"


def test_agentless_run_tests_false_returns_none(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """run_tests=False short-circuits validation and yields tests_passed=None."""
    calls: list[str] = []

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        calls.append(kwargs["actor"])
        if kwargs["actor"] == "agentless_localize":
            return _agent_result(
                '{"files": ["src/alpha.py"], "functions": ["alpha.alpha"], '
                '"reasoning": "buggy off-by-one"}'
            )
        return _agent_result(
            "--- a/src/alpha.py\n+++ b/src/alpha.py\n"
            "@@ -1,3 +1,3 @@\n def alpha(x):\n-    # buggy: off by one\n-    return x + 2\n"
            "+    # fixed\n+    return x + 1\n"
        )

    monkeypatch.setattr("lab.bodies.agentless.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.agentless.body.run_agent", _fake_run_agent)
    # Pretend every patch applies cleanly so the loop stops on attempt 1.
    monkeypatch.setattr(
        "lab.bodies.agentless.body._try_apply_patch",
        lambda *, repo_root, patch: (True, ""),
    )

    cfg = AgentlessConfig(run_tests=False, use_pagerank=False)
    out = agentless(repo_root=str(repo), issue="alpha is buggy", config=cfg)
    assert out.tests_passed is None
    assert out.localized_files == ["src/alpha.py"]
    assert out.localized_functions == ["alpha.alpha"]
    assert out.chosen_patch is not None
    assert "alpha" in out.chosen_patch
    assert "agentless_localize" in calls
    assert "agentless_repair" in calls


def test_agentless_end_to_end_with_mock_runner(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """All three phases run; mock test runner reports pass."""

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        if kwargs["actor"] == "agentless_localize":
            return _agent_result(
                '{"files": ["src/alpha.py"], "functions": ["alpha.alpha"], "reasoning": "r"}'
            )
        return _agent_result("--- a/src/alpha.py\n+++ b/src/alpha.py\n@@ -1 +1 @@\n-x\n+y\n")

    monkeypatch.setattr("lab.bodies.agentless.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.agentless.body.run_agent", _fake_run_agent)
    monkeypatch.setattr(
        "lab.bodies.agentless.body._try_apply_patch",
        lambda *, repo_root, patch: (True, ""),
    )

    runner_calls: list[str] = []

    def _mock_runner(*, repo_root: str, patch: str) -> tuple[bool, str]:
        runner_calls.append(patch)
        assert "+y" in patch
        return True, "1 passed in 0.05s"

    cfg = AgentlessConfig(use_pagerank=False)
    out = agentless(
        repo_root=str(repo),
        issue="alpha buggy",
        config=cfg,
        test_runner=_mock_runner,
    )
    assert out.tests_passed is True
    assert len(runner_calls) == 1
    assert "tests passed" in out.reason


def test_agentless_repair_retries_on_apply_failure(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Patch-apply failure → tries again up to max_repair_attempts → returns last attempt."""
    attempt_counter = {"n": 0}

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        if kwargs["actor"] == "agentless_localize":
            return _agent_result('{"files": ["src/alpha.py"], "functions": [], "reasoning": "r"}')
        attempt_counter["n"] += 1
        return _agent_result(
            f"--- a/src/alpha.py\n+++ b/src/alpha.py\n@@ -1 +1 @@\n-bad{attempt_counter['n']}\n+new\n"
        )

    apply_calls = {"n": 0}

    def _fake_apply(*, repo_root: str, patch: str) -> tuple[bool, str]:
        apply_calls["n"] += 1
        return False, f"hunk #{apply_calls['n']} failed"

    monkeypatch.setattr("lab.bodies.agentless.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.agentless.body.run_agent", _fake_run_agent)
    monkeypatch.setattr("lab.bodies.agentless.body._try_apply_patch", _fake_apply)

    runner_calls: list[str] = []

    def _mock_runner(*, repo_root: str, patch: str) -> tuple[bool, str]:
        runner_calls.append(patch)
        return True, "ignored"

    cfg = AgentlessConfig(max_repair_attempts=3, use_pagerank=False)
    out = agentless(
        repo_root=str(repo),
        issue="x",
        config=cfg,
        test_runner=_mock_runner,
    )
    assert len(out.patches_tried) == 3
    assert out.chosen_patch is None
    # Runner is NOT invoked when no patch applied — chosen_patch is None.
    assert runner_calls == []
    assert out.tests_passed is False
    assert "no applicable patch" in out.reason or "no patch" in out.reason


def test_agentless_no_localize_short_circuits(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Empty localize response → no repair, no validate, descriptive reason."""

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        return _agent_result('{"files": [], "functions": [], "reasoning": "too vague"}')

    monkeypatch.setattr("lab.bodies.agentless.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.agentless.body.run_agent", _fake_run_agent)

    cfg = AgentlessConfig(use_pagerank=False)
    out = agentless(repo_root=str(repo), issue="??", config=cfg)
    assert out.localized_files == []
    assert out.patches_tried == []
    assert out.chosen_patch is None
    assert "localize" in out.reason


def test_agentless_rejects_bad_repo_root(tmp_path: Path) -> None:
    bogus = tmp_path / "no-such-dir"
    with pytest.raises(ValueError, match="is not a directory"):
        agentless(repo_root=str(bogus), issue="x")


def test_issue_path_hints_extracts_dotted_module() -> None:
    """EXP-041 regression: model module name in issue body must be picked up."""
    issue = (
        "The function `lab.bodies.verifier.verifier.verify` is missing a docstring. Please add one."
    )
    dotted, slashes = _issue_path_hints(issue)
    assert "lab.bodies.verifier.verifier.verify" in dotted or any(
        "lab.bodies.verifier" in d for d in dotted
    )
    # No slash-paths in this issue.
    assert slashes == set()


def test_issue_path_hints_extracts_slash_path() -> None:
    """EXP-041 regression: ``packages/...`` directory references must be picked up."""
    issue = (
        "Every Python module under `packages/lab-bodies/src/lab/bodies/coder/` "
        "should start with `from __future__ import annotations`."
    )
    _dotted, slashes = _issue_path_hints(issue)
    assert any("packages/lab-bodies/src/lab/bodies/coder" in s for s in slashes)


def test_issue_path_hints_ignores_extensions() -> None:
    """Dotted-extension noise (`foo.py`, `bar.md`) shouldn't pose as a module."""
    dotted, _slashes = _issue_path_hints("see foo.py and README.md")
    assert "foo.py" not in dotted
    assert "README.md" not in dotted


def test_anchor_paths_for_hints_matches_dotted() -> None:
    """Dotted anchors resolve to substring matches on the file list."""
    files = [
        "packages/lab-rag/src/lab/rag/rerank.py",
        "packages/lab-rag/src/lab/rag/embedder.py",
        "packages/lab-core/src/lab/core/settings.py",
    ]
    matched = _anchor_paths_for_hints(
        all_files=files,
        dotted={"lab.rag.rerank"},
        slashes=set(),
    )
    assert "packages/lab-rag/src/lab/rag/rerank.py" in matched
    assert "packages/lab-core/src/lab/core/settings.py" not in matched


def test_anchor_paths_for_hints_matches_slashes() -> None:
    files = [
        "packages/lab-bodies/src/lab/bodies/coder/coder.py",
        "packages/lab-bodies/src/lab/bodies/coder/tools.py",
        "packages/lab-bodies/src/lab/bodies/verifier/verifier.py",
    ]
    matched = _anchor_paths_for_hints(
        all_files=files,
        dotted=set(),
        slashes={"packages/lab-bodies/src/lab/bodies/coder"},
    )
    assert "packages/lab-bodies/src/lab/bodies/coder/coder.py" in matched
    assert "packages/lab-bodies/src/lab/bodies/coder/tools.py" in matched
    assert "packages/lab-bodies/src/lab/bodies/verifier/verifier.py" not in matched


def test_anchor_paths_for_hints_ignores_single_segment() -> None:
    """Bare names (no dot) must not match — they collide too aggressively."""
    files = ["packages/lab-rag/src/lab/rag/rerank.py", "src/anything.py"]
    matched = _anchor_paths_for_hints(
        all_files=files,
        dotted={"rerank"},  # single segment, must be ignored
        slashes=set(),
    )
    assert matched == []


def test_build_localize_user_pins_anchored_module_over_top_files(tmp_path: Path) -> None:
    """EXP-041 regression: target named in issue surfaces even when low-rank.

    Before the fix, the top-files cap evicted the named file when the repo
    had more files than the cap. The fix force-includes anchored paths
    before the PageRank tail. This test creates a repo with N+5 files where
    only one matches the issue anchor and ranks LAST by insertion order;
    with use_pagerank=False insertion order is descending, so a low-rank
    name = late-created file. Without the fix it falls outside top_files;
    with the fix it appears at the top of the prompt.
    """
    src = tmp_path / "packages" / "lab-rag" / "src" / "lab" / "rag"
    src.mkdir(parents=True)
    # Build many noise files so the target file falls outside the top_files cap.
    for i in range(30):
        (src / f"noise_{i:02d}.py").write_text(f"def f{i}():\n    return {i}\n", encoding="utf-8")
    target = src / "rerank.py"
    target.write_text(
        "def rerank(items):\n    import os  # unused\n    return items\n",
        encoding="utf-8",
    )

    cfg = AgentlessConfig(use_pagerank=False, localize_top_files=10)
    issue = "Remove the unused import from `lab.rag.rerank`."
    user = _build_localize_user(repo_root=tmp_path, issue=issue, config=cfg)
    # The anchored file MUST appear in the prompt, even though by-insertion-
    # order alone it'd land outside the top-10.
    assert "packages/lab-rag/src/lab/rag/rerank.py" in user
    # And the "always shown first" header indicates the fix is wired.
    assert "anchors" in user.lower()


def test_build_localize_user_no_anchor_falls_back_to_top_files(tmp_path: Path) -> None:
    """When the issue has no module/path anchor, behavior matches the old top-N path."""
    src = tmp_path / "src"
    src.mkdir()
    for i in range(5):
        (src / f"file_{i}.py").write_text(f"def f{i}():\n    return {i}\n", encoding="utf-8")

    cfg = AgentlessConfig(use_pagerank=False, localize_top_files=5)
    user = _build_localize_user(
        repo_root=tmp_path,
        issue="something is broken somewhere",
        config=cfg,
    )
    # PageRank header should be primary when no anchors fire.
    assert "PageRank" in user
    assert "anchors" not in user.lower()
