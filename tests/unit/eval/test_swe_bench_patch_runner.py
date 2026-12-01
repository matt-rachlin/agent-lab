"""Unit tests for the SWE-bench patch-runner harness.

Covers:
  * ``load_swe_bench_task_from_yaml`` reads the vendored verified suite
    shape (rubric.tests.FAIL_TO_PASS) and the flat-rubric shape.
  * ``grade_patch`` calls clone → write_patch → git_apply → install →
    fail_to_pass → pass_to_pass in order on the mock Sandbox.
  * ``git apply`` failure short-circuits with ``applied=False``.
  * All-tests-pass mock returns ``success=True``.
  * Partial pass returns ``success=False``.
  * Sandbox unreachability soft-degrades to ``error="sandbox_unavailable"``.
  * The framework registry exposes ``swe_bench_patch`` after
    ``register_all()``.
"""

from __future__ import annotations

import textwrap
import types
from dataclasses import dataclass
from pathlib import Path

import pytest

from lab.eval.external.swe_bench import (
    SUITE_VERIFIED,
    PatchResult,
    SWEBenchTask,
    _parse_pytest_passed,
    grade_patch,
    load_swe_bench_task_from_yaml,
)

# ---------------------------------------------------------------------------
# Mock sandbox
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _FakeExec:
    stdout: bytes = b""
    stderr: bytes = b""
    exit_code: int = 0
    duration_ms: int = 1
    timed_out: bool = False


class _MockSandbox:
    """Records every ``exec`` call + plays back scripted outputs.

    ``script`` is a list of ``_FakeExec`` results — one per call, in
    order. Extra calls fall back to a zero-exit empty result.
    """

    def __init__(self, script: list[_FakeExec] | None = None) -> None:
        self.script = list(script or [])
        self.calls: list[list[str]] = []

    def exec(self, cmd: list[str], timeout: int | None = None) -> _FakeExec:
        self.calls.append(cmd)
        if self.script:
            return self.script.pop(0)
        return _FakeExec()


# ---------------------------------------------------------------------------
# YAML loader
# ---------------------------------------------------------------------------


_FIXTURE_VERIFIED_SHAPE = textwrap.dedent(
    """\
    suite: swe-bench-verified-v1.0
    category: coding
    tasks:
    - slug: example-1
      input: |
        Fix the broken thing.
      rubric:
        type: llm_judge
        repo: example/repo
        base_commit: deadbeef1234
        tests:
          FAIL_TO_PASS:
          - tests/test_thing.py::test_bug
          - tests/test_thing.py::test_other
          PASS_TO_PASS:
          - tests/test_other.py::test_keep
    """
)

_FIXTURE_FLAT_SHAPE = textwrap.dedent(
    """\
    suite: swe-bench-mini-v0.1
    tasks:
    - slug: flat-example
      input: Do the work.
      rubric:
        repo: example/repo
        base_commit: cafebabe
        fail_to_pass:
        - tests/test_a.py::test_x
        pass_to_pass: []
    """
)


def test_load_yaml_verified_shape(tmp_path: Path) -> None:
    fp = tmp_path / "suite.yaml"
    fp.write_text(_FIXTURE_VERIFIED_SHAPE, encoding="utf-8")
    task = load_swe_bench_task_from_yaml("example-1", fp)
    assert isinstance(task, SWEBenchTask)
    assert task.slug == "example-1"
    assert task.repo == "example/repo"
    assert task.base_commit == "deadbeef1234"
    assert task.fail_to_pass == [
        "tests/test_thing.py::test_bug",
        "tests/test_thing.py::test_other",
    ]
    assert task.pass_to_pass == ["tests/test_other.py::test_keep"]
    assert task.problem_statement.startswith("Fix the broken")


def test_load_yaml_flat_shape(tmp_path: Path) -> None:
    fp = tmp_path / "suite.yaml"
    fp.write_text(_FIXTURE_FLAT_SHAPE, encoding="utf-8")
    task = load_swe_bench_task_from_yaml("flat-example", fp)
    assert task.fail_to_pass == ["tests/test_a.py::test_x"]
    assert task.pass_to_pass == []
    assert task.base_commit == "cafebabe"


def test_load_yaml_missing_slug_raises(tmp_path: Path) -> None:
    fp = tmp_path / "suite.yaml"
    fp.write_text(_FIXTURE_FLAT_SHAPE, encoding="utf-8")
    with pytest.raises(KeyError):
        load_swe_bench_task_from_yaml("does-not-exist", fp)


# ---------------------------------------------------------------------------
# Pytest output parsing
# ---------------------------------------------------------------------------


def test_parse_pytest_passed_simple() -> None:
    out = "==== 5 passed in 0.42s ===="
    assert _parse_pytest_passed(out) == 5


def test_parse_pytest_passed_with_failures() -> None:
    out = "===== 3 passed, 2 failed in 1.2s ====="
    assert _parse_pytest_passed(out) == 3


def test_parse_pytest_passed_no_match_returns_zero() -> None:
    assert _parse_pytest_passed("nothing to see here") == 0


# ---------------------------------------------------------------------------
# grade_patch — happy paths
# ---------------------------------------------------------------------------


_TASK = SWEBenchTask(
    slug="example-1",
    problem_statement="fix it",
    repo="example/repo",
    base_commit="deadbeef",
    fail_to_pass=["tests/test_bug.py::test_a", "tests/test_bug.py::test_b"],
    pass_to_pass=["tests/test_keep.py::test_x"],
)
_PATCH = "diff --git a/x b/x\n--- a/x\n+++ b/x\n@@\n-1\n+2\n"


def test_grade_patch_all_pass() -> None:
    """clone (ok) → write_patch (ok) → git_apply (ok) → install (ok) →
    f2p (2 passed) → p2p (1 passed) → success=True.
    """
    box = _MockSandbox(
        script=[
            _FakeExec(exit_code=0),  # clone
            _FakeExec(exit_code=0),  # write_patch
            _FakeExec(exit_code=0),  # git apply
            _FakeExec(exit_code=0),  # install
            _FakeExec(stdout=b"==== 2 passed in 0.1s ====", exit_code=0),  # f2p
            _FakeExec(stdout=b"==== 1 passed in 0.1s ====", exit_code=0),  # p2p
        ],
    )
    result = grade_patch(task=_TASK, patch=_PATCH, sandbox=box)
    assert isinstance(result, PatchResult)
    assert result.applied is True
    assert result.fail_to_pass_passed == 2
    assert result.fail_to_pass_total == 2
    assert result.pass_to_pass_passed == 1
    assert result.pass_to_pass_total == 1
    assert result.success is True
    assert result.error is None

    # Call ordering: clone, write_patch, git apply, install, f2p, p2p.
    cmd_texts = [c[-1] for c in box.calls]
    assert "git init" in cmd_texts[0]
    assert "patch.diff" in cmd_texts[1]
    assert "git apply" in cmd_texts[2]
    assert "pip install" in cmd_texts[3]
    assert "pytest" in cmd_texts[4]
    assert "pytest" in cmd_texts[5]


def test_grade_patch_partial_pass() -> None:
    """One FAIL_TO_PASS still fails → success=False."""
    box = _MockSandbox(
        script=[
            _FakeExec(exit_code=0),  # clone
            _FakeExec(exit_code=0),  # write_patch
            _FakeExec(exit_code=0),  # git apply
            _FakeExec(exit_code=0),  # install
            _FakeExec(stdout=b"==== 1 passed, 1 failed in 0.1s ====", exit_code=1),  # f2p
            _FakeExec(stdout=b"==== 1 passed in 0.1s ====", exit_code=0),  # p2p
        ],
    )
    result = grade_patch(task=_TASK, patch=_PATCH, sandbox=box)
    assert result.applied is True
    assert result.fail_to_pass_passed == 1  # only one of the two passed
    assert result.success is False
    assert result.error is None


def test_grade_patch_regression_in_pass_to_pass() -> None:
    """All FAIL_TO_PASS pass but a PASS_TO_PASS regresses → success=False."""
    box = _MockSandbox(
        script=[
            _FakeExec(exit_code=0),
            _FakeExec(exit_code=0),
            _FakeExec(exit_code=0),
            _FakeExec(exit_code=0),
            _FakeExec(stdout=b"==== 2 passed in 0.1s ====", exit_code=0),
            _FakeExec(stdout=b"==== 0 passed, 1 failed in 0.1s ====", exit_code=1),
        ],
    )
    result = grade_patch(task=_TASK, patch=_PATCH, sandbox=box)
    assert result.applied is True
    assert result.fail_to_pass_passed == 2
    assert result.pass_to_pass_passed == 0
    assert result.success is False


# ---------------------------------------------------------------------------
# grade_patch — failure modes
# ---------------------------------------------------------------------------


def test_grade_patch_apply_failure_short_circuits() -> None:
    """git apply non-zero → applied=False, no install/test calls."""
    box = _MockSandbox(
        script=[
            _FakeExec(exit_code=0),  # clone
            _FakeExec(exit_code=0),  # write_patch
            _FakeExec(exit_code=1, stderr=b"error: patch failed"),  # git apply
        ],
    )
    result = grade_patch(task=_TASK, patch=_PATCH, sandbox=box)
    assert result.applied is False
    assert result.success is False
    assert result.error is not None
    assert "patch_apply_failed" in result.error
    assert result.fail_to_pass_passed == 0
    # 3 exec calls only: clone, write_patch, git apply. No install / pytest.
    assert len(box.calls) == 3


def test_grade_patch_clone_failure() -> None:
    box = _MockSandbox(
        script=[_FakeExec(exit_code=128, stderr=b"fatal: not found")],
    )
    result = grade_patch(task=_TASK, patch=_PATCH, sandbox=box)
    assert result.applied is False
    assert result.success is False
    assert result.error is not None
    assert "clone_failed" in result.error


def test_grade_patch_sandbox_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the sandbox import works but instantiation raises
    SandboxError, soft-degrade rather than propagate.
    """
    # The grader only hits Sandbox(...) when sandbox=None. We patch the
    # lazily-imported module so Sandbox(...) raises.
    fake_mod = types.ModuleType("lab.agent.sandbox")

    class _Boom(RuntimeError):
        pass

    def _raise(*a: object, **kw: object) -> None:
        raise _Boom("podman not reachable")

    fake_mod.Sandbox = _raise  # type: ignore[attr-defined]
    fake_mod.SandboxError = _Boom  # type: ignore[attr-defined]
    monkeypatch.setitem(__import__("sys").modules, "lab.agent.sandbox", fake_mod)

    result = grade_patch(task=_TASK, patch=_PATCH, sandbox=None)
    assert result.applied is False
    assert result.error is not None
    assert "sandbox_unavailable" in result.error


# ---------------------------------------------------------------------------
# Framework registration
# ---------------------------------------------------------------------------


def test_swe_bench_patch_registered_via_register_all() -> None:
    from lab.eval.builtin import register_all
    from lab.eval.framework import get_registry

    register_all()
    reg = get_registry()
    assert "swe_bench_patch" in reg
    entry = reg["swe_bench_patch"]
    assert entry.version == "1.0"
    assert entry.category == "external"


def test_evaluator_skips_non_swe_bench_suite() -> None:
    from lab.eval.external.swe_bench import swe_bench_patch
    from lab.eval.framework import RunRow, TaskRow

    run = RunRow(
        run_id="r",
        experiment_id=1,
        model_id=1,
        model_litellm_id="x",
        task_id=1,
        seed=0,
        status="done",
        tokens_in=0,
        tokens_out=0,
        latency_ms=0,
        cost_usd=0.0,
        trace_path=None,
        response_text="diff --git a/x b/x\n--- a/x\n+++ b/x\n",
    )
    task = TaskRow(
        task_id=1,
        suite="some-other-suite",
        slug="x",
        category=None,
        difficulty=None,
        payload={},
    )
    result = swe_bench_patch(run, task)
    assert result.skipped is True


def test_evaluator_skips_empty_patch() -> None:
    from lab.eval.external.swe_bench import swe_bench_patch
    from lab.eval.framework import RunRow, TaskRow

    run = RunRow(
        run_id="r",
        experiment_id=1,
        model_id=1,
        model_litellm_id="x",
        task_id=1,
        seed=0,
        status="done",
        tokens_in=0,
        tokens_out=0,
        latency_ms=0,
        cost_usd=0.0,
        trace_path=None,
        response_text="",
    )
    task = TaskRow(
        task_id=1,
        suite=SUITE_VERIFIED,
        slug="x",
        category=None,
        difficulty=None,
        payload={"rubric": {"repo": "x/y", "base_commit": "abc"}},
    )
    result = swe_bench_patch(run, task)
    assert result.skipped is True
