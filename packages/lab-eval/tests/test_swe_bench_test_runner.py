"""Tests for the ``grade_patch`` -> bodies-``TestRunner`` adapter (DEP-06).

:func:`lab.eval.external.swe_bench.make_swe_bench_test_runner` is the seam that
plugs the proven SWE-bench grader behind the software bodies' ``test_runner=``
injection point WITHOUT a forbidden ``lab.bodies -> lab.eval`` edge. Three
concerns are pinned here:

  (a) the adapter maps :attr:`PatchResult.success` True/False -> ``(True/False,
      "...f2p...")`` and preserves the ``sandbox_unavailable`` marker verbatim in
      the summary (an un-run grader is NOT a test failure);
  (c) a REAL apply -> pytest -> pass/fail loop WITHOUT podman, proving the
      ``TestRunner`` protocol shape end-to-end against genuine pytest (local
      subprocess runner, ``PYTEST_DISABLE_PLUGIN_AUTOLOAD=1``), git-guarded.

The heavy Docker e2e (gold=pass / broken=fail via the real ``grade_patch``
podman harness) is HOST-ONLY; a marked stub lives at the bottom of this file.
"""

from __future__ import annotations

import difflib
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from types import ModuleType

import pytest

from lab.eval.external import swe_bench
from lab.eval.external.swe_bench import PatchResult, SWEBenchTask, make_swe_bench_test_runner


def _load_exp067() -> ModuleType:
    """Import the exp067 harness script for unit access to ``_grade_signal``.

    The script prepends the MAIN-checkout package srcs to ``sys.path`` at import
    (a host convenience), which would shadow this worktree's edited modules. We
    (1) rely on the already-imported worktree ``lab.eval.external.swe_bench``
    being cached in ``sys.modules`` so the script's ``make_swe_bench_test_runner``
    import resolves to the worktree copy, and (2) restore ``sys.path`` afterward
    so the host-src injection can't leak into sibling tests.
    """
    root = Path(__file__).resolve().parents[3]  # packages/lab-eval/tests -> repo root
    script = root / "scripts" / "exp067_official_harness.py"
    saved = sys.path[:]
    try:
        spec = importlib.util.spec_from_file_location("exp067_official_harness_test", script)
        assert spec is not None
        assert spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path[:] = saved


_TASK = SWEBenchTask(
    slug="demo-1",
    problem_statement="fix f() to return 2",
    repo="owner/name",
    base_commit="deadbeef",
    fail_to_pass=["tests/test_f.py::test_f"],
    pass_to_pass=[],
)


def _result(**over: object) -> PatchResult:
    base: dict[str, object] = {
        "slug": _TASK.slug,
        "applied": True,
        "fail_to_pass_total": 1,
        "fail_to_pass_passed": 1,
        "pass_to_pass_total": 0,
        "pass_to_pass_passed": 0,
        "success": True,
        "error": None,
    }
    base.update(over)
    return PatchResult(**base)  # pyright: ignore[reportArgumentType]


# ---------------------------------------------------------------------------
# (a) success/failure/sandbox_unavailable mapping (grade_patch mocked)
# ---------------------------------------------------------------------------


def test_adapter_maps_success_true(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_grade(**kw: object) -> PatchResult:
        seen.update(kw)
        return _result(success=True)

    monkeypatch.setattr(swe_bench, "grade_patch", fake_grade)
    runner = make_swe_bench_test_runner(_TASK)
    passed, summary = runner(repo_root="/tmp/ignored", patch="diff")
    assert passed is True
    assert "f2p=1/1" in summary
    assert "applied=True" in summary
    # grade_patch is handed the task + patch; repo_root is NOT forwarded (it
    # re-clones task.repo@base_commit itself).
    assert seen["task"] is _TASK
    assert seen["patch"] == "diff"


def test_adapter_maps_success_false(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        swe_bench,
        "grade_patch",
        lambda **kw: _result(success=False, fail_to_pass_passed=0),
    )
    runner = make_swe_bench_test_runner(_TASK)
    passed, summary = runner(repo_root="/x", patch="diff")
    assert passed is False
    assert "f2p=0/1" in summary


def test_adapter_preserves_sandbox_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    # An un-run grader: success=False *because the harness could not run*, NOT
    # because the patch is wrong. The marker MUST survive into the summary so a
    # caller can tell it apart from a real red board.
    monkeypatch.setattr(
        swe_bench,
        "grade_patch",
        lambda **kw: _result(
            applied=False,
            fail_to_pass_passed=0,
            success=False,
            error="sandbox_unavailable: podman not found",
        ),
    )
    runner = make_swe_bench_test_runner(_TASK)
    passed, summary = runner(repo_root="/x", patch="diff")  # must NOT raise
    assert passed is False
    assert "sandbox_unavailable" in summary


def test_adapter_passes_through_cache_and_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_grade(**kw: object) -> PatchResult:
        seen.update(kw)
        return _result()

    monkeypatch.setattr(swe_bench, "grade_patch", fake_grade)
    runner = make_swe_bench_test_runner(_TASK, repo_cache_dir="/cache", timeout_sec=42)
    runner(repo_root="/x", patch="diff")
    assert seen["repo_cache_dir"] == "/cache"
    assert seen["timeout_sec"] == 42


def test_adapter_refuses_degenerate_task_without_calling_grader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A task with no FAIL_TO_PASS and no PASS_TO_PASS is un-gradeable: grade_patch
    # would vacuously report success=True (0==0 and 0==0). The adapter must refuse
    # up front and never even invoke the grader.
    def _boom(**kw: object) -> PatchResult:
        raise AssertionError("grade_patch must not run for a degenerate task")

    monkeypatch.setattr(swe_bench, "grade_patch", _boom)
    degenerate = SWEBenchTask(
        slug="degen",
        problem_statement="x",
        repo="o/n",
        base_commit="c",
        fail_to_pass=[],
        pass_to_pass=[],
    )
    passed, summary = make_swe_bench_test_runner(degenerate)(repo_root="/x", patch="diff")
    assert passed is False
    assert "no_fail_to_pass_selectors" in summary


# ---------------------------------------------------------------------------
# exp067 recorded grade signal: un-run grader != graded failure
# ---------------------------------------------------------------------------


def test_exp067_grade_signal_distinguishes_unrun_from_graded_fail() -> None:
    exp067 = _load_exp067()

    def _runner(*, repo_root: str, patch: str) -> tuple[bool, str]:
        return True, "x"

    # Container/generate path: no runner injected -> NOT graded -> None, so an
    # un-run grader can never read as a graded failure.
    graded, valid = exp067._grade_signal(test_runner=None, verdict_valid=False)
    assert graded is False
    assert valid is None

    # HOST/grade-capable path, runner graded a failing patch -> graded True,
    # valid False. Distinct from the un-run (False, None) above.
    graded_fail, valid_fail = exp067._grade_signal(test_runner=_runner, verdict_valid=False)
    assert graded_fail is True
    assert valid_fail is False

    # HOST path, passing patch.
    graded_pass, valid_pass = exp067._grade_signal(test_runner=_runner, verdict_valid=True)
    assert graded_pass is True
    assert valid_pass is True


# ---------------------------------------------------------------------------
# (c) REAL apply -> pytest -> pass/fail, WITHOUT podman (local subprocess)
# ---------------------------------------------------------------------------

_BUGGY = "def f():\n    return 1\n"
_FIXED = "def f():\n    return 2\n"
_TEST = "from mod import f\n\n\ndef test_f():\n    assert f() == 2\n"


def _local_pytest_test_runner(*, repo_root: str, patch: str) -> tuple[bool, str]:
    """A podman-free ``TestRunner``: apply ``patch`` to a copy of ``repo_root``
    and run pytest in a throwaway dir (inspect_bridge ``_eval_integration_pytest``
    pattern; ``PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`` for host-plugin isolation).

    Proves the protocol shape end-to-end against genuine pytest without the
    grader's podman dependency.
    """
    tmp = tempfile.mkdtemp(prefix="lab-swe-runner-")
    try:
        shutil.copytree(repo_root, tmp, dirs_exist_ok=True)
        apply = subprocess.run(
            ["git", "apply", "-"],
            input=patch.encode("utf-8"),
            cwd=tmp,
            capture_output=True,
            check=False,
        )
        if apply.returncode != 0:
            return False, "patch apply failed: " + apply.stderr.decode(errors="replace")[:200]
        inherited = os.environ.get("PYTHONPATH", "")
        pythonpath = tmp if not inherited else f"{tmp}{os.pathsep}{inherited}"
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
            cwd=tmp,
            capture_output=True,
            env={
                "PATH": os.environ.get("PATH", ""),
                "PYTHONPATH": pythonpath,
                "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            },
            check=False,
        )
        out = (proc.stdout + proc.stderr).decode(errors="replace")
        return proc.returncode == 0, out.strip().splitlines()[-1][:200] if out.strip() else ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@pytest.fixture
def buggy_repo(tmp_path: Path) -> Path:
    """A tmp git repo with a failing test (``f()`` returns 1, test wants 2)."""
    (tmp_path / "mod.py").write_text(_BUGGY, encoding="utf-8")
    (tmp_path / "test_f.py").write_text(_TEST, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "-c", "user.email=t@t.t", "-c", "user.name=t", "commit", "-qm", "init"],
        cwd=tmp_path,
        check=True,
    )
    return tmp_path


@pytest.mark.skipif(shutil.which("git") is None, reason="git not on PATH")
def test_real_pytest_loop_pass_and_fail(buggy_repo: Path) -> None:
    fix = "".join(
        difflib.unified_diff(
            _BUGGY.splitlines(keepends=True),
            _FIXED.splitlines(keepends=True),
            fromfile="a/mod.py",
            tofile="b/mod.py",
        )
    )
    # One-line fix -> tests pass.
    passed, summary = _local_pytest_test_runner(repo_root=str(buggy_repo), patch=fix)
    assert passed is True, summary
    assert "passed" in summary

    # A no-op diff (touches an unrelated comment) leaves the bug -> tests fail.
    noop = "".join(
        difflib.unified_diff(
            _BUGGY.splitlines(keepends=True),
            (_BUGGY + "# unrelated\n").splitlines(keepends=True),
            fromfile="a/mod.py",
            tofile="b/mod.py",
        )
    )
    failed, fsummary = _local_pytest_test_runner(repo_root=str(buggy_repo), patch=noop)
    assert failed is False, fsummary


# ---------------------------------------------------------------------------
# HOST-ONLY heavy e2e — NOT run in this build (needs podman + github/PyPI egress)
# ---------------------------------------------------------------------------


@pytest.mark.skip(reason="host-only SWE-bench Docker harness")
def test_swe_bench_docker_e2e_gold_vs_broken() -> None:
    """HOST-ONLY: exercise the REAL ``grade_patch`` podman harness end to end.

    Two-patch assertion (run manually on a podman-capable host):

    - the GOLD patch for a known-resolvable SWE-bench Verified instance ->
      ``make_swe_bench_test_runner(task)(repo_root=..., patch=gold)`` returns
      ``(True, "applied=True f2p=N/N p2p=M/M")`` (every FAIL_TO_PASS flips, no
      PASS_TO_PASS regression);
    - a deliberately BROKEN patch (or the empty patch) -> ``(False, ...)`` with
      ``f2p`` short of total, and — when podman itself is unavailable — the
      summary carries ``sandbox_unavailable`` rather than a false red.

    Left as a marked stub: the grader spins its own podman sandbox needing host
    docker/podman + egress, which the DEP-06 build environment intentionally
    lacks (ADR-039).
    """
