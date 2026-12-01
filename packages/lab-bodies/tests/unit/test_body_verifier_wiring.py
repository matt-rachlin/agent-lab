"""Injected test-runner verifier_stage wiring for the software bodies (DEP-06).

The ``agentless`` and ``coder`` bodies expose a ``verifier_stage`` seam that
consumes a caller-injected ``test_runner`` (shape ``(*, repo_root, patch) ->
(tests_passed, summary)``). DEP-06 plugs the real SWE-bench grader in behind that
seam via :func:`lab.eval.external.swe_bench.make_swe_bench_test_runner`; these
tests pin the truth table the injected runner drives WITHOUT a live model or
podman:

  (b) full ``agentless`` run (LLM monkeypatched) with a mock runner + a tmp git
      repo: passing patch -> ``verifier_verdict.valid is True`` + "tests passed"
      in the reason; failing patch -> ``valid is False`` + "tests failed";
  truth table (both bodies' verifier backends): pass -> valid; ``sandbox_unavailable``
      -> invalid WITH the marker preserved in the reason (an un-run grader is not
      a real test failure);
  disposition: each rationale keeps the ``verifier_stage`` substring.
"""

from __future__ import annotations

import difflib
import shutil
import subprocess
from pathlib import Path

import pytest

import lab.bodies.agentless.body as agentless_body
from lab.bodies._verification_registry import BODY_VERIFICATION
from lab.bodies._verifier_wiring import verify_emission
from lab.bodies.agentless.body import AgentlessConfig, _test_execution_backend, agentless
from lab.bodies.coder.body import _coder_verifier_backend

# A summary in the exact shape make_swe_bench_test_runner emits when the grader
# could not run — success=False but NOT a real test failure.
_SANDBOX_UNAVAIL_SUMMARY = "applied=False f2p=0/1 p2p=0/0 err=sandbox_unavailable: podman not found"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _pass_runner(*, repo_root: str, patch: str) -> tuple[bool, str]:
    return True, "applied=True f2p=1/1 p2p=0/0"


def _sandbox_unavail_runner(*, repo_root: str, patch: str) -> tuple[bool, str]:
    return False, _SANDBOX_UNAVAIL_SUMMARY


class _FakeAgentResult:
    """Minimal stand-in — ``_final_assistant`` only reads ``.messages``."""

    def __init__(self, text: str) -> None:
        self.messages = [{"role": "assistant", "content": text}]


@pytest.fixture
def agentless_repo(tmp_path: Path) -> Path:
    """Tmp git repo with a one-function module (agentless repair edits it)."""
    (tmp_path / "mod.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "-c", "user.email=t@t.t", "-c", "user.name=t", "commit", "-qm", "init"],
        cwd=tmp_path,
        check=True,
    )
    return tmp_path


def _run_agentless_with_mock(
    monkeypatch: pytest.MonkeyPatch,
    repo: Path,
    runner: agentless_body.TestRunner,
) -> agentless_body.AgentlessResult:
    """Drive the full three-phase body with a canned localize+repair LLM."""
    diff = "".join(
        difflib.unified_diff(
            "def f():\n    return 1\n".splitlines(keepends=True),
            "def f():\n    return 2\n".splitlines(keepends=True),
            fromfile="a/mod.py",
            tofile="b/mod.py",
        )
    )

    def fake_run_agent(*, actor: str, **_: object) -> _FakeAgentResult:
        if actor == "agentless_localize":
            return _FakeAgentResult('{"files": ["mod.py"], "functions": [], "reasoning": "fix"}')
        return _FakeAgentResult(diff)

    monkeypatch.setattr(agentless_body, "run_agent", fake_run_agent)
    cfg = AgentlessConfig(run_tests=True, use_pagerank=False, max_repair_attempts=1)
    return agentless(repo_root=str(repo), issue="fix f to return 2", config=cfg, test_runner=runner)


# ---------------------------------------------------------------------------
# (b) full-body agentless integration with an injected mock runner
# ---------------------------------------------------------------------------


@pytest.mark.skipif(shutil.which("git") is None, reason="git not on PATH")
def test_agentless_body_passing_runner_verdict_valid(
    monkeypatch: pytest.MonkeyPatch, agentless_repo: Path
) -> None:
    res = _run_agentless_with_mock(monkeypatch, agentless_repo, _pass_runner)
    assert res.chosen_patch is not None
    assert res.tests_passed is True
    assert res.verifier_verdict is not None
    assert res.verifier_verdict.valid is True
    assert "tests passed" in res.verifier_verdict.reason


@pytest.mark.skipif(shutil.which("git") is None, reason="git not on PATH")
def test_agentless_body_failing_runner_verdict_invalid(
    monkeypatch: pytest.MonkeyPatch, agentless_repo: Path
) -> None:
    def _fail_runner(*, repo_root: str, patch: str) -> tuple[bool, str]:
        return False, "applied=True f2p=0/1 p2p=0/0"

    res = _run_agentless_with_mock(monkeypatch, agentless_repo, _fail_runner)
    assert res.verifier_verdict is not None
    assert res.verifier_verdict.valid is False
    assert "tests failed" in res.verifier_verdict.reason


@pytest.mark.skipif(shutil.which("git") is None, reason="git not on PATH")
def test_agentless_body_sandbox_unavailable_preserved(
    monkeypatch: pytest.MonkeyPatch, agentless_repo: Path
) -> None:
    res = _run_agentless_with_mock(monkeypatch, agentless_repo, _sandbox_unavail_runner)
    assert res.verifier_verdict is not None
    # An un-run grader is NOT a pass — but the marker survives into the reason.
    assert res.verifier_verdict.valid is False
    assert "sandbox_unavailable" in res.verifier_verdict.reason


# ---------------------------------------------------------------------------
# injected-runner truth table (verifier backends, no LLM / no git needed)
# ---------------------------------------------------------------------------


def test_agentless_backend_truth_table(tmp_path: Path) -> None:
    passed = verify_emission(
        backend=_test_execution_backend(
            run_tests=True, chosen="diff", tests_passed=True, summary="applied=True f2p=1/1 p2p=0/0"
        ),
        claim="diff",
        context="",
    )
    assert passed.valid is True

    unavail = verify_emission(
        backend=_test_execution_backend(
            run_tests=True, chosen="diff", tests_passed=False, summary=_SANDBOX_UNAVAIL_SUMMARY
        ),
        claim="diff",
        context=_SANDBOX_UNAVAIL_SUMMARY,
    )
    assert unavail.valid is False
    assert "sandbox_unavailable" in unavail.reason


def test_coder_backend_truth_table(tmp_path: Path) -> None:
    passed = verify_emission(
        backend=_coder_verifier_backend(root=tmp_path, test_runner=_pass_runner),
        claim="some-diff",
        context="task",
    )
    assert passed.valid is True
    assert "tests passed" in passed.reason

    unavail = verify_emission(
        backend=_coder_verifier_backend(root=tmp_path, test_runner=_sandbox_unavail_runner),
        claim="some-diff",
        context="task",
    )
    assert unavail.valid is False
    assert "sandbox_unavailable" in unavail.reason


# ---------------------------------------------------------------------------
# disposition: the verifier_stage substring must survive rationale edits
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("body", ["agentless", "coder"])
def test_rationale_keeps_verifier_stage_substring(body: str) -> None:
    rationale = BODY_VERIFICATION[body].verification_rationale
    assert rationale is not None
    assert "verifier_stage" in rationale
    # DEP-06 named the concrete injected runner and dropped the stale TODO.
    assert "make_swe_bench_test_runner" in rationale
    assert "TODO EXP-067" not in rationale
