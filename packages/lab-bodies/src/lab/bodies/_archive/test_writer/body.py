"""Test-writer body — Cover-Agent style coverage-gated test generation.

One LLM call per attempt. Each candidate test must (a) pass when run
alongside the existing suite, and (b) raise line coverage of the file
under test. Failing either bar, it is discarded with a recorded reason.

The :class:`TestRunner` Protocol mirrors the shape of the runner used by
:mod:`lab.bodies.agentless` — the body never invokes pytest directly.
Production callers wire the lab's podman sandbox; unit tests substitute
an in-process mock so the body's own tests never spawn subprocesses.

The body does not write to disk. Each kept test is returned in the
:class:`TestWriterResult.generated` list as a string; the caller chooses
whether to append, commit, or discard.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import ClassVar, Protocol

from pydantic import BaseModel, ConfigDict, Field

from lab.core.settings import Settings, get_settings
from lab.eval.framework import Judge
from lab.platform.agent_runtime import AgentResult, run_agent

_DEFAULT_MODEL = "qwen3-4b-ft-toolcall-q4-latest"

_SYSTEM = """You are the TEST-WRITER phase of a coverage-gated test \
generation pipeline (Cover-Agent style). You see one source file under \
test plus the current test suite. Produce ONE new pytest test function \
that exercises an uncovered branch, edge case, or error path.

Hard rules:
- Output ONLY the Python source for the new test. No prose, no fences, \
no commentary.
- Define exactly one top-level `def test_*` function. Module-level \
imports are allowed and encouraged.
- The test MUST pass against the current source code. We will discard \
any test that fails to pass or that doesn't raise line coverage.
- Prefer narrow, deterministic assertions. No network, no sleep, no \
randomness without a fixed seed.
- Do not redefine fixtures or helpers that already exist in the suite."""

_TEST_FN_RE = re.compile(r"^\s*def\s+test_\w+", re.MULTILINE)
_CODE_FENCE_RE = re.compile(r"^```(?:python|py)?\s*\n([\s\S]*?)\n```\s*$", re.MULTILINE)


class TestRunner(Protocol):
    """Runs the test suite + candidate test and reports pass/coverage.

    Compatible-shape with :class:`lab.bodies.agentless.TestRunner` but
    extended with coverage reporting. The body invokes the runner twice
    per attempt-cycle: once with ``candidate_test=None`` for the
    baseline, and once with the candidate appended.

    Implementations are responsible for writing the candidate test to a
    scratch location, running ``pytest --cov`` (or equivalent), and
    parsing both pass/fail and the line-coverage percentage for
    ``source_path``. ``coverage`` is on the 0.0-1.0 scale.
    """

    __test__: bool = False  # the "Test" prefix is the body API, not a pytest class.

    def __call__(
        self,
        *,
        source_path: str,
        existing_tests_path: str | None,
        candidate_test: str | None,
    ) -> tuple[bool, float | None, str]:
        """Return ``(tests_passed, coverage, summary)``.

        ``tests_passed`` is ``False`` for any runner-level error (import
        failure, syntax error in the candidate, pytest exit code != 0).
        ``coverage`` is ``None`` when coverage could not be measured.
        ``summary`` is one short line of pytest/coverage output.
        """
        ...


class TestWriterConfig(BaseModel):
    """Configuration for a :func:`test_writer` run."""

    __test__: ClassVar[bool] = False  # not a pytest collection target.
    model_config = ConfigDict(frozen=True)

    target_coverage: float = Field(default=0.80, ge=0.0, le=1.0)
    max_attempts: int = Field(default=10, ge=1, le=100)
    discard_on_no_coverage_gain: bool = True
    discard_on_failing: bool = True
    model: str = _DEFAULT_MODEL
    timeout: int = Field(default=120, ge=10)


class GeneratedTest(BaseModel):
    """One LLM-proposed test plus its kept/discarded verdict."""

    model_config = ConfigDict(frozen=True)

    test_code: str
    passes: bool | None = None
    coverage_delta: float | None = None
    kept: bool = False
    reason: str = ""


class TestWriterResult(BaseModel):
    """Output of :func:`test_writer`."""

    __test__: ClassVar[bool] = False  # not a pytest collection target.
    model_config = ConfigDict(frozen=True)

    baseline_coverage: float | None = None
    final_coverage: float | None = None
    generated: list[GeneratedTest] = Field(default_factory=list)
    attempts: int = 0
    reason: str = ""


def _final_assistant(res: AgentResult) -> str:
    for msg in reversed(res.messages):
        if msg.get("role") != "assistant":
            continue
        content = msg.get("content")
        if isinstance(content, str) and content.strip() and not msg.get("tool_calls"):
            return content.strip()
    for msg in reversed(res.messages):
        if msg.get("role") == "assistant":
            content = msg.get("content")
            if isinstance(content, str) and content.strip():
                return content.strip()
    return ""


def _strip_code_fence(raw: str) -> str:
    """Pull Python source out of a possibly-fenced LLM response."""
    text = raw.strip()
    fence_match = _CODE_FENCE_RE.search(text)
    if fence_match:
        return fence_match.group(1).strip() + "\n"
    if text.startswith("```"):
        text = re.sub(r"^```(?:python|py)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip() + "\n" if text.strip() else ""


def _has_test_fn(code: str) -> bool:
    """Crude guard — does the candidate define at least one ``test_*``?"""
    return bool(_TEST_FN_RE.search(code))


def _build_user_prompt(
    *,
    source_text: str,
    source_path: str,
    existing_tests: str,
    baseline_coverage: float | None,
    current_coverage: float | None,
    kept_tests: list[str],
    target_coverage: float,
) -> str:
    """Build the per-attempt user prompt.

    Includes the source under test, the current test suite (existing +
    every kept candidate), and a coverage delta hint so the model can
    target uncovered regions.
    """
    parts: list[str] = [
        f"Source file under test: {source_path}",
        "```python",
        source_text.rstrip(),
        "```",
        "",
    ]
    if existing_tests.strip():
        parts.append("Existing test suite:")
        parts.append("```python")
        parts.append(existing_tests.rstrip())
        parts.append("```")
        parts.append("")
    if kept_tests:
        parts.append("Previously-kept generated tests (already in the suite):")
        parts.append("```python")
        parts.append("\n\n".join(t.rstrip() for t in kept_tests))
        parts.append("```")
        parts.append("")
    if baseline_coverage is not None:
        parts.append(f"Baseline line coverage: {baseline_coverage:.2%}")
    if current_coverage is not None:
        parts.append(f"Current line coverage: {current_coverage:.2%}")
    parts.append(f"Target line coverage: {target_coverage:.2%}")
    parts.append("")
    parts.append(
        "Produce ONE new pytest test function that increases coverage. "
        "Output only the Python source."
    )
    return "\n".join(parts)


def _llm_call(
    *,
    settings: Settings,
    litellm_key: str,
    system: str,
    user: str,
    actor: str,
    model: str,
    timeout: int,
) -> AgentResult:
    """Toolless single-turn LLM call via :func:`run_agent`.

    Mirrors the pattern used by :mod:`lab.bodies.agentless`: each attempt
    is a fresh isolated completion. ``actor`` keeps audit logging
    consistent (ADR-013).
    """
    return run_agent(
        settings=settings,
        litellm_key=litellm_key,
        model=model,
        system=system,
        user=user,
        tools=[],
        actor=actor,
        max_turns=1,
        max_tool_calls=1,
        timeout=timeout,
    )


# ruff: noqa: PT028
# PT028 fires because ruff sees `test_writer` and assumes pytest test function;
# this is the body's public entry-point, not a pytest test.
def test_writer(
    *,
    source_path: str,
    existing_tests_path: str | None = None,
    config: TestWriterConfig | None = None,
    test_runner: TestRunner | None = None,
    judge: Judge | None = None,
    litellm_key: str | None = None,
) -> TestWriterResult:
    """Run the Cover-Agent loop against ``source_path``.

    Args:
        source_path: file under test. Must exist; the body reads it once
            and includes it in every prompt.
        existing_tests_path: optional path to the current test suite.
            When provided, its contents are shown to the model and the
            runner is called with it on the baseline + every attempt.
        config: :class:`TestWriterConfig`. Defaults applied when ``None``.
        test_runner: required for any non-trivial run; if ``None`` and
            no default sandbox runner is available, we return a
            descriptive ``reason`` rather than guess. (No default runner
            is wired in this scaffold — production callers pass one.)
        judge: reserved hook for future scoring; not consulted today.
        litellm_key: override the configured LiteLLM key.

    Returns:
        :class:`TestWriterResult` with baseline + final coverage, every
        generated candidate (kept and discarded), and the attempt count.

    Notes:
        - The body does NOT write to disk. Each kept test is returned as
          a string in ``generated[i].test_code``; the caller decides
          whether to append it to the test file, stage it for review, or
          discard it.
        - Coverage measurement happens at the :class:`TestRunner`
          protocol level — the runner is responsible for invoking
          ``pytest --cov`` (or equivalent) and reporting a float. This
          keeps the body free of any coverage-tool dependency and makes
          mock-substitution trivial.
    """
    cfg = config or TestWriterConfig()
    settings = get_settings()
    key = litellm_key or settings.litellm_key
    src = Path(source_path).expanduser().resolve()
    if not src.is_file():
        raise ValueError(f"source_path {src} is not a file")
    _ = judge  # currently unused; reserved hook

    try:
        source_text = src.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise ValueError(f"could not read source_path {src}: {exc}") from exc

    existing_tests = ""
    if existing_tests_path is not None:
        et_path = Path(existing_tests_path).expanduser().resolve()
        if et_path.is_file():
            try:
                existing_tests = et_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                existing_tests = ""

    if test_runner is None:
        return TestWriterResult(
            baseline_coverage=None,
            final_coverage=None,
            generated=[],
            attempts=0,
            reason="no test_runner provided; cannot measure coverage",
        )

    # ------------------------------------------------------------------
    # Baseline coverage
    # ------------------------------------------------------------------
    baseline_passed, baseline_cov, baseline_summary = test_runner(
        source_path=str(src),
        existing_tests_path=existing_tests_path,
        candidate_test=None,
    )
    if not baseline_passed:
        return TestWriterResult(
            baseline_coverage=baseline_cov,
            final_coverage=baseline_cov,
            generated=[],
            attempts=0,
            reason=f"baseline test suite does not pass: {baseline_summary}",
        )

    current_cov = baseline_cov if baseline_cov is not None else 0.0
    generated: list[GeneratedTest] = []
    kept_tests: list[str] = []
    attempts = 0
    stop_reason = ""

    if baseline_cov is not None and baseline_cov >= cfg.target_coverage:
        return TestWriterResult(
            baseline_coverage=baseline_cov,
            final_coverage=baseline_cov,
            generated=[],
            attempts=0,
            reason=f"baseline coverage {baseline_cov:.2%} already meets target",
        )

    # ------------------------------------------------------------------
    # Iterate
    # ------------------------------------------------------------------
    for attempt in range(cfg.max_attempts):
        attempts = attempt + 1
        user_prompt = _build_user_prompt(
            source_text=source_text,
            source_path=str(src),
            existing_tests=existing_tests,
            baseline_coverage=baseline_cov,
            current_coverage=current_cov,
            kept_tests=kept_tests,
            target_coverage=cfg.target_coverage,
        )
        llm_res = _llm_call(
            settings=settings,
            litellm_key=key,
            system=_SYSTEM,
            user=user_prompt,
            actor="test_writer",
            model=cfg.model,
            timeout=cfg.timeout,
        )
        raw = _final_assistant(llm_res)
        candidate = _strip_code_fence(raw)
        if not candidate or not _has_test_fn(candidate):
            generated.append(
                GeneratedTest(
                    test_code=candidate,
                    passes=None,
                    coverage_delta=None,
                    kept=False,
                    reason="no_test_fn_found",
                )
            )
            continue

        passed, cov, summary = test_runner(
            source_path=str(src),
            existing_tests_path=existing_tests_path,
            candidate_test=candidate,
        )
        delta = cov - current_cov if cov is not None and current_cov is not None else None

        if cfg.discard_on_failing and not passed:
            generated.append(
                GeneratedTest(
                    test_code=candidate,
                    passes=False,
                    coverage_delta=delta,
                    kept=False,
                    reason=f"failed_to_pass: {summary}"[:300],
                )
            )
            continue

        if cfg.discard_on_no_coverage_gain and (delta is None or delta <= 0.0):
            generated.append(
                GeneratedTest(
                    test_code=candidate,
                    passes=passed,
                    coverage_delta=delta,
                    kept=False,
                    reason="no_coverage_gain",
                )
            )
            continue

        # Kept.
        generated.append(
            GeneratedTest(
                test_code=candidate,
                passes=passed,
                coverage_delta=delta,
                kept=True,
                reason="kept",
            )
        )
        kept_tests.append(candidate)
        if cov is not None:
            current_cov = cov

        if current_cov >= cfg.target_coverage:
            stop_reason = f"reached target coverage {current_cov:.2%} >= {cfg.target_coverage:.2%}"
            break

    if not stop_reason:
        stop_reason = f"exhausted max_attempts={cfg.max_attempts}, final coverage {current_cov:.2%}"

    final_cov: float | None = current_cov if any(g.kept for g in generated) else baseline_cov

    return TestWriterResult(
        baseline_coverage=baseline_cov,
        final_coverage=final_cov,
        generated=generated,
        attempts=attempts,
        reason=stop_reason,
    )


# Tell pytest not to collect the body's public entry point as a test.
test_writer.__test__ = False  # type: ignore[attr-defined]


__all__ = [
    "GeneratedTest",
    "TestRunner",
    "TestWriterConfig",
    "TestWriterResult",
    "test_writer",
]
