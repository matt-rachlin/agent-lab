"""SWE-bench patch-runner harness (lab-native — no ``swebench`` PyPI dep).

Required dispatch dependency for EXP-038 / EXP-041 / EXP-042. Given a
candidate unified-diff patch and a SWE-bench-style task, runs the whole
clone-apply-install-test pipeline inside the lab's podman sandbox and
returns a structured :class:`PatchResult`.

Pipeline (all inside ``Sandbox.exec``):

  1. Clone ``rubric.repo`` at ``rubric.base_commit`` into ``/workspace/repo``
     (re-used from a host-side cache at ``repo_cache_dir`` if available).
  2. ``git apply patch.diff`` — on failure short-circuit with
     ``applied=False``.
  3. Best-effort install (``pip install -e .`` if pyproject / setup.py,
     ``pip install -r requirements.txt`` if present). Failures are
     logged into ``stdout_tail`` but do not abort — many SWE-bench
     tasks ship requirements that podman's minimal image already has.
  4. Run the FAIL_TO_PASS tests via ``pytest <ids> -q --tb=no``; parse
     the summary line for ``passed=K``.
  5. Run the PASS_TO_PASS tests the same way.
  6. ``success`` iff every FAIL_TO_PASS passes AND every PASS_TO_PASS
     still passes (no regressions).

Soft-degrade contract: when podman is unreachable the grader returns
``PatchResult(applied=False, error="sandbox_unavailable", ...)`` rather
than raising — keeps the dispatch path the same shape as
``agentless._sandbox_test_runner`` and lets sweep retries treat the
cell as "skip" without crashing the whole batch.

Registration: ``@evaluator(name="swe_bench_patch", version="1.0",
category="external")``. The framework's ``category`` literal does not
admit ``"custom"``; ``"external"`` is the closest fit and matches the
peer SWE-bench-style benchmark vendoring under
``lab.eval.external.*``.
"""

from __future__ import annotations

import contextlib
import re
import shlex
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import yaml
from pydantic import BaseModel, ConfigDict, Field

from lab.eval.framework import EvalResult, RunRow, TaskRow, evaluator

if TYPE_CHECKING:  # pragma: no cover — typing-only import
    from lab.agent.sandbox import Sandbox

SUITE_VERIFIED = "swe-bench-verified-v1.0"
SUITE_MINI = "swe-bench-mini-v0.1"

#: Dedicated grader image (git + C/C++/Fortran toolchain + pytest). Distinct
#: from the minimal lab-agent-sandbox, which lacks git and a build toolchain
#: and so cannot clone/install real SWE-bench repos. Built from
#: containers/Containerfile.swe-bench-grader. (EXP-067: the default agent
#: sandbox silently failed every verified grade with "git: command not found".)
SWE_GRADER_IMAGE = "lab-swe-bench-grader:0.1"

#: Egress the grade needs: github to clone, PyPI to `pip install`.
_GRADER_NETWORK = [
    "github.com",
    "codeload.github.com",
    "pypi.org",
    "files.pythonhosted.org",
]

_DEFAULT_CACHE_DIR = Path("/tmp/swe-bench-cache")  # noqa: S108 — known/shared host cache
_STDOUT_TAIL_BYTES = 4096
_PYTEST_SUMMARY_RE = re.compile(
    r"=+\s*((?:\d+\s+(?:passed|failed|errors?|skipped|xfailed|xpassed|warnings?)(?:,\s*)?)+)",
)
_PYTEST_COUNT_RE = re.compile(r"(\d+)\s+(passed|failed|errors?|skipped|xfailed|xpassed)")


# ---------------------------------------------------------------------------
# Public data shapes
# ---------------------------------------------------------------------------


class SWEBenchTask(BaseModel):
    """Normalised view of one SWE-bench-style task row.

    Mirrors the lab YAML shape: ``input`` becomes ``problem_statement``,
    ``rubric.repo`` / ``rubric.base_commit`` carry GitHub coordinates,
    and the FAIL_TO_PASS / PASS_TO_PASS pytest selectors are flattened
    into plain lists.
    """

    model_config = ConfigDict(frozen=True)

    slug: str
    problem_statement: str
    repo: str
    base_commit: str
    fail_to_pass: list[str] = Field(default_factory=list)
    pass_to_pass: list[str] = Field(default_factory=list)


class PatchResult(BaseModel):
    """Outcome of grading one candidate patch against one task."""

    model_config = ConfigDict(frozen=True)

    slug: str
    applied: bool
    fail_to_pass_total: int
    fail_to_pass_passed: int
    pass_to_pass_total: int
    pass_to_pass_passed: int
    success: bool
    error: str | None = None
    runtime_sec: float = 0.0
    stdout_tail: str = ""  # last 4 KB of pytest output for debugging


# ---------------------------------------------------------------------------
# YAML loader
# ---------------------------------------------------------------------------


def load_swe_bench_task_from_yaml(
    slug: str,
    suite_yaml_path: str | Path,
) -> SWEBenchTask:
    """Parse one task out of a vendored suite YAML.

    Reads either ``swe-bench-verified-v1.0.yaml`` (rubric.tests.FAIL_TO_PASS
    / PASS_TO_PASS — the HF-derived shape) or any future SWE-bench file
    that puts the lists at ``rubric.fail_to_pass`` / ``rubric.pass_to_pass``
    directly. Raises :class:`KeyError` when the slug is absent.
    """
    path = Path(suite_yaml_path)
    with path.open("r", encoding="utf-8") as fh:
        suite = yaml.safe_load(fh) or {}
    for raw in suite.get("tasks", []) or []:
        if str(raw.get("slug")) != slug:
            continue
        rubric = raw.get("rubric") or {}
        tests = rubric.get("tests") or {}
        # Two layouts: nested under rubric.tests.FAIL_TO_PASS (vendored
        # verified suite) or flat fail_to_pass / pass_to_pass.
        fail_to_pass = (
            tests.get("FAIL_TO_PASS")
            or rubric.get("fail_to_pass")
            or rubric.get("FAIL_TO_PASS")
            or []
        )
        pass_to_pass = (
            tests.get("PASS_TO_PASS")
            or rubric.get("pass_to_pass")
            or rubric.get("PASS_TO_PASS")
            or []
        )
        return SWEBenchTask(
            slug=str(raw.get("slug")),
            problem_statement=str(raw.get("input") or ""),
            repo=str(rubric.get("repo") or ""),
            base_commit=str(rubric.get("base_commit") or ""),
            fail_to_pass=[str(t) for t in fail_to_pass],
            pass_to_pass=[str(t) for t in pass_to_pass],
        )
    raise KeyError(f"slug {slug!r} not found in {path}")


# ---------------------------------------------------------------------------
# Pytest output parsing
# ---------------------------------------------------------------------------


def _parse_pytest_passed(stdout: str) -> int:
    """Extract the number of passing tests from pytest's summary line.

    Pytest closes runs with a line like ``=== 5 passed, 1 failed in 2.3s ===``
    or ``=== 3 passed in 0.4s ===``. We grep the last match (pytest may
    emit the same shape in the test selection summary too). Returns 0
    when no summary line is recognised.
    """
    matches = list(_PYTEST_SUMMARY_RE.finditer(stdout))
    if not matches:
        return 0
    counts = matches[-1].group(1)
    for n, label in _PYTEST_COUNT_RE.findall(counts):
        if label == "passed":
            return int(n)
    return 0


def _tail(s: str, max_bytes: int = _STDOUT_TAIL_BYTES) -> str:
    encoded = s.encode("utf-8", errors="replace")
    if len(encoded) <= max_bytes:
        return s
    return encoded[-max_bytes:].decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# Grader
# ---------------------------------------------------------------------------


def _decode(b: bytes | str) -> str:
    if isinstance(b, str):
        return b
    return b.decode("utf-8", errors="replace")


def _build_clone_cmd(repo: str, base_commit: str, cache_dir: Path) -> str:
    """Compose the clone+checkout shell line.

    ``repo`` is ``"owner/name"`` from the HF dataset. We clone shallow,
    fetch the specific commit, then ``git reset --hard`` to it. The
    sandbox cache lives at ``/cache`` (bind-mounted from ``cache_dir``
    on the host); if the cached copy already pins the right commit we
    skip the fetch.
    """
    url = f"https://github.com/{repo}.git"
    quoted_url = shlex.quote(url)
    quoted_commit = shlex.quote(base_commit)
    return (
        "set -e; "
        "mkdir -p /workspace/repo && cd /workspace/repo && "
        f"if [ ! -d .git ]; then git init -q && git remote add origin {quoted_url}; fi && "
        f"git fetch --depth 1 origin {quoted_commit} && "
        f"git reset --hard {quoted_commit}"
    )


def _build_install_cmd() -> str:
    return (
        "set +e; cd /workspace/repo && "
        "if [ -f pyproject.toml ] || [ -f setup.py ]; then "
        "  python3 -m pip install -e . 2>&1 | tail -n 40 || true; "
        "fi; "
        "if [ -f requirements.txt ]; then "
        "  python3 -m pip install -r requirements.txt 2>&1 | tail -n 40 || true; "
        "fi; "
        "true"
    )


def _build_pytest_cmd(test_ids: list[str]) -> str:
    quoted = " ".join(shlex.quote(t) for t in test_ids)
    return f"cd /workspace/repo && python3 -m pytest {quoted} -q --tb=no -p no:cacheprovider"


def grade_patch(
    *,
    task: SWEBenchTask,
    patch: str,
    sandbox: Sandbox | None = None,
    repo_cache_dir: str | Path | None = None,
    timeout_sec: int = 600,
) -> PatchResult:
    """Grade one candidate patch against ``task``.

    The whole pipeline runs inside ``sandbox``. When ``sandbox`` is
    ``None`` an ephemeral one is spun up for this call and torn down on
    exit. ``timeout_sec`` is the wall-clock cap on the full grade —
    individual ``exec`` calls get a derived per-step share so a hung
    pytest doesn't eat the entire budget.

    Returns :class:`PatchResult` always — the only raised exceptions are
    programmer errors (e.g. malformed ``task``). Sandbox unavailability
    soft-degrades to ``applied=False, error="sandbox_unavailable"``.
    """
    cache_dir = Path(repo_cache_dir) if repo_cache_dir is not None else _DEFAULT_CACHE_DIR
    start = time.monotonic()

    fail_total = len(task.fail_to_pass)
    pass_total = len(task.pass_to_pass)

    # Lazy import so test imports don't pull in podman.
    try:
        from lab.agent.sandbox import Sandbox, SandboxError
    except Exception as exc:  # pragma: no cover — defensive
        return PatchResult(
            slug=task.slug,
            applied=False,
            fail_to_pass_total=fail_total,
            fail_to_pass_passed=0,
            pass_to_pass_total=pass_total,
            pass_to_pass_passed=0,
            success=False,
            error=f"sandbox_import_failed: {exc}",
            runtime_sec=time.monotonic() - start,
            stdout_tail="",
        )

    # Per-step timeout: divide the budget across clone, install, fail-tests,
    # pass-tests. Keep a small floor so trivial cases still get to run.
    per_step = max(30, timeout_sec // 4)
    stdout_pieces: list[str] = []

    def _run(
        box: Any,
        cmd: str,
        *,
        step_timeout: int,
        label: str,
    ) -> tuple[int, str, str]:
        res = box.exec(["sh", "-c", cmd], timeout=step_timeout)
        out = _decode(getattr(res, "stdout", b""))
        err = _decode(getattr(res, "stderr", b""))
        stdout_pieces.append(f"### {label} (exit={res.exit_code})\n{out}\n{err}")
        return int(res.exit_code), out, err

    own_sandbox = sandbox is None
    box: Any
    try:
        if own_sandbox:
            box_cm = Sandbox(image=SWE_GRADER_IMAGE, network=_GRADER_NETWORK)
            box = box_cm.__enter__()
        else:
            box_cm = None
            box = sandbox
    except SandboxError as exc:
        return PatchResult(
            slug=task.slug,
            applied=False,
            fail_to_pass_total=fail_total,
            fail_to_pass_passed=0,
            pass_to_pass_total=pass_total,
            pass_to_pass_passed=0,
            success=False,
            error=f"sandbox_unavailable: {exc}",
            runtime_sec=time.monotonic() - start,
            stdout_tail="",
        )
    except Exception as exc:  # pragma: no cover — defensive
        return PatchResult(
            slug=task.slug,
            applied=False,
            fail_to_pass_total=fail_total,
            fail_to_pass_passed=0,
            pass_to_pass_total=pass_total,
            pass_to_pass_passed=0,
            success=False,
            error=f"sandbox_unavailable: {exc}",
            runtime_sec=time.monotonic() - start,
            stdout_tail="",
        )

    try:
        # 1. clone + checkout
        try:
            clone_exit, _, clone_err = _run(
                box,
                _build_clone_cmd(task.repo, task.base_commit, cache_dir),
                step_timeout=per_step,
                label="clone",
            )
        except SandboxError as exc:
            return PatchResult(
                slug=task.slug,
                applied=False,
                fail_to_pass_total=fail_total,
                fail_to_pass_passed=0,
                pass_to_pass_total=pass_total,
                pass_to_pass_passed=0,
                success=False,
                error=f"sandbox_unavailable: {exc}",
                runtime_sec=time.monotonic() - start,
                stdout_tail=_tail("\n".join(stdout_pieces)),
            )
        if clone_exit != 0:
            return PatchResult(
                slug=task.slug,
                applied=False,
                fail_to_pass_total=fail_total,
                fail_to_pass_passed=0,
                pass_to_pass_total=pass_total,
                pass_to_pass_passed=0,
                success=False,
                error=f"clone_failed: {clone_err.strip()[:200]}",
                runtime_sec=time.monotonic() - start,
                stdout_tail=_tail("\n".join(stdout_pieces)),
            )

        # 2. write patch file then `git apply`
        write_patch = (
            "cat > /workspace/repo/patch.diff <<'__LAB_SWE_BENCH_PATCH__'\n"
            f"{patch}\n"
            "__LAB_SWE_BENCH_PATCH__"
        )
        _run(box, write_patch, step_timeout=30, label="write_patch")
        apply_exit, _apply_out, apply_err = _run(
            box,
            "cd /workspace/repo && git apply --whitespace=nowarn patch.diff",
            step_timeout=30,
            label="git_apply",
        )
        if apply_exit != 0:
            return PatchResult(
                slug=task.slug,
                applied=False,
                fail_to_pass_total=fail_total,
                fail_to_pass_passed=0,
                pass_to_pass_total=pass_total,
                pass_to_pass_passed=0,
                success=False,
                error=f"patch_apply_failed: {apply_err.strip()[:200]}",
                runtime_sec=time.monotonic() - start,
                stdout_tail=_tail("\n".join(stdout_pieces)),
            )

        # 3. install (best-effort)
        _run(box, _build_install_cmd(), step_timeout=per_step, label="install")

        # 4. FAIL_TO_PASS
        f2p_passed = 0
        if task.fail_to_pass:
            _f2p_exit, f2p_out, _ = _run(
                box,
                _build_pytest_cmd(task.fail_to_pass),
                step_timeout=per_step,
                label="fail_to_pass",
            )
            f2p_passed = _parse_pytest_passed(f2p_out)

        # 5. PASS_TO_PASS
        p2p_passed = 0
        if task.pass_to_pass:
            _p2p_exit, p2p_out, _ = _run(
                box,
                _build_pytest_cmd(task.pass_to_pass),
                step_timeout=per_step,
                label="pass_to_pass",
            )
            p2p_passed = _parse_pytest_passed(p2p_out)

        success = (f2p_passed == fail_total) and (p2p_passed == pass_total)
        return PatchResult(
            slug=task.slug,
            applied=True,
            fail_to_pass_total=fail_total,
            fail_to_pass_passed=f2p_passed,
            pass_to_pass_total=pass_total,
            pass_to_pass_passed=p2p_passed,
            success=success,
            error=None,
            runtime_sec=time.monotonic() - start,
            stdout_tail=_tail("\n".join(stdout_pieces)),
        )
    finally:
        if own_sandbox and box_cm is not None:
            with contextlib.suppress(Exception):
                box_cm.__exit__(None, None, None)


# ---------------------------------------------------------------------------
# Body-side adapter: grade_patch -> lab.bodies TestRunner protocol
# ---------------------------------------------------------------------------


def make_swe_bench_test_runner(
    task: SWEBenchTask,
    *,
    repo_cache_dir: str | Path | None = None,
    timeout_sec: int = 600,
) -> Callable[..., tuple[bool, str]]:
    """Adapt :func:`grade_patch` to the bodies' ``TestRunner`` protocol.

    The software bodies (:mod:`lab.bodies.agentless`, :mod:`lab.bodies.coder`)
    expose a ``verifier_stage`` seam that accepts a ``test_runner`` with the
    shape ``(*, repo_root: str, patch: str) -> (tests_passed, summary)``. This
    factory plugs the proven SWE-bench grader in behind that seam WITHOUT the
    bodies importing ``lab.eval`` (ADR-017 DAG forbids ``lab.bodies -> lab.eval``);
    the caller (e.g. the EXP-067 harness) injects the returned closure via the
    body's ``test_runner=`` argument.

    Args:
        task: the SWE-bench task whose FAIL_TO_PASS / PASS_TO_PASS selectors +
            ``repo`` / ``base_commit`` the grader runs against.
        repo_cache_dir: optional host-side repo cache passed through to
            :func:`grade_patch`.
        timeout_sec: wall-clock cap on one grade, passed through to
            :func:`grade_patch`.

    Returns:
        A closure matching ``lab.bodies.*.TestRunner``. ``tests_passed`` mirrors
        :attr:`PatchResult.success` — True iff every FAIL_TO_PASS passes with no
        PASS_TO_PASS regression.

    Contract notes:

    - ``repo_root`` is accepted only for protocol shape and is UNUSED:
      :func:`grade_patch` re-clones ``task.repo`` at ``task.base_commit`` into
      its OWN podman grader sandbox, so the body's on-disk checkout is
      irrelevant to the grade.
    - ``sandbox_unavailable`` is NOT a test failure. When the grader could not
      run at all it returns ``success=False, error="sandbox_unavailable: ..."``;
      that string is preserved verbatim in the summary so a downstream reader
      can tell an un-run grader apart from a genuinely red board. Callers must
      NOT treat such a ``tests_passed=False`` as evidence the patch is wrong.
    - A DEGENERATE task with no FAIL_TO_PASS and no PASS_TO_PASS selectors is
      not gradeable: :func:`grade_patch`'s ``success`` would be a vacuous
      ``(0==0) and (0==0) -> True``, so a patch that merely applies would surface
      as tests-passed. This adapter refuses such a task up front with
      ``(False, "no_fail_to_pass_selectors: ...")`` — an un-gradeable task must
      never read as a green grade.
    - ADR-039: the grader spins up its own podman sandbox (needing host podman +
      github/PyPI egress), so this runner must be invoked from a grader-capable
      HOST phase, never inside an egress-less ``generate`` container.
    """

    def runner(*, repo_root: str, patch: str) -> tuple[bool, str]:
        _ = repo_root  # UNUSED — grade_patch re-clones task.repo@base_commit itself.
        if not task.fail_to_pass and not task.pass_to_pass:
            # No selectors -> grade_patch's success is a vacuous True. Refuse
            # rather than surface an un-gradeable task as tests-passed.
            return False, "no_fail_to_pass_selectors: degenerate task, not gradeable"
        result = grade_patch(
            task=task,
            patch=patch,
            repo_cache_dir=repo_cache_dir,
            timeout_sec=timeout_sec,
        )
        summary = (
            f"applied={result.applied} "
            f"f2p={result.fail_to_pass_passed}/{result.fail_to_pass_total} "
            f"p2p={result.pass_to_pass_passed}/{result.pass_to_pass_total}"
        )
        if result.error:
            # Keep the raw error (crucially ``sandbox_unavailable``) in the
            # summary so a green board can't be confused with an un-run grader.
            summary += f" err={result.error}"
        return result.success, summary

    return runner


# ---------------------------------------------------------------------------
# Evaluator framework registration
# ---------------------------------------------------------------------------


@evaluator(
    name="swe_bench_patch",
    version="1.0",
    description=(
        "SWE-bench patch-runner: clones rubric.repo at rubric.base_commit "
        "in a podman sandbox, applies the run's candidate patch (from "
        "run.response_text), runs FAIL_TO_PASS + PASS_TO_PASS, and grades "
        "the cell as passed iff every FAIL_TO_PASS passes and no "
        "PASS_TO_PASS regressions."
    ),
    threshold=1.0,
    category="external",
)
def swe_bench_patch(run: RunRow, task: TaskRow) -> EvalResult:
    """Grade one (run, task) cell.

    The patch is read from ``run.response_text`` — bodies emitting a
    unified diff stash the patch there (matches the Agentless flow).
    ``task.payload`` carries the YAML row; we feed it through the same
    normaliser the YAML loader uses so DB-loaded rows and YAML-loaded
    fixtures take the same path.
    """
    if task.suite not in {SUITE_VERIFIED, SUITE_MINI}:
        return EvalResult.skip(f"task suite {task.suite!r} is not a SWE-bench suite")
    patch = run.response_text
    if not patch or not patch.strip():
        return EvalResult.skip("run has empty response_text (no candidate patch)")

    payload = task.payload or {}
    rubric_payload = payload.get("rubric") or {}
    rubric = cast(dict[str, Any], rubric_payload if isinstance(rubric_payload, dict) else {})
    tests = rubric.get("tests") or {}
    fail_to_pass = (
        tests.get("FAIL_TO_PASS") or rubric.get("fail_to_pass") or rubric.get("FAIL_TO_PASS") or []
    )
    pass_to_pass = (
        tests.get("PASS_TO_PASS") or rubric.get("pass_to_pass") or rubric.get("PASS_TO_PASS") or []
    )
    parsed = SWEBenchTask(
        slug=task.slug,
        problem_statement=str(payload.get("input") or ""),
        repo=str(rubric.get("repo") or ""),
        base_commit=str(rubric.get("base_commit") or ""),
        fail_to_pass=[str(t) for t in fail_to_pass],
        pass_to_pass=[str(t) for t in pass_to_pass],
    )
    if not parsed.repo or not parsed.base_commit:
        return EvalResult.skip("task payload is missing rubric.repo / rubric.base_commit")

    result = grade_patch(task=parsed, patch=patch)
    score = 1.0 if result.success else 0.0
    return EvalResult.scored(
        score,
        passed=result.success,
        reasoning=(
            f"applied={result.applied} "
            f"f2p={result.fail_to_pass_passed}/{result.fail_to_pass_total} "
            f"p2p={result.pass_to_pass_passed}/{result.pass_to_pass_total} "
            f"err={result.error}"
        ),
        applied=result.applied,
        fail_to_pass_total=result.fail_to_pass_total,
        fail_to_pass_passed=result.fail_to_pass_passed,
        pass_to_pass_total=result.pass_to_pass_total,
        pass_to_pass_passed=result.pass_to_pass_passed,
        error=result.error,
        runtime_sec=result.runtime_sec,
        stdout_tail=result.stdout_tail,
    )


__all__ = [
    "SUITE_MINI",
    "SUITE_VERIFIED",
    "PatchResult",
    "SWEBenchTask",
    "grade_patch",
    "load_swe_bench_task_from_yaml",
    "make_swe_bench_test_runner",
    "swe_bench_patch",
]
