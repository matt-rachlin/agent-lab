"""Unit tests for `lab.bodies.test_writer` — Cover-Agent style scaffold."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from lab.bodies._archive.test_writer.body import (
    GeneratedTest,
    TestWriterConfig,
    TestWriterResult,
    _build_user_prompt,
    _has_test_fn,
    _strip_code_fence,
    test_writer,
)
from lab.platform.agent_runtime import AgentResult


class _FakeSettings:
    litellm_key = "k"


@pytest.fixture
def src_file(tmp_path: Path) -> Path:
    """Synthetic source file under test."""
    f = tmp_path / "module.py"
    f.write_text(
        "def add(a, b):\n    return a + b\n\ndef sub(a, b):\n    return a - b\n",
        encoding="utf-8",
    )
    return f


def _agent_result(text: str) -> AgentResult:
    return AgentResult(
        messages=[{"role": "assistant", "content": text}],
        tool_calls=0,
        tool_results=[],
        stop_reason="stop",
    )


def test_strip_code_fence_python_block() -> None:
    raw = "```python\ndef test_add():\n    assert 1 == 1\n```"
    out = _strip_code_fence(raw)
    assert out.startswith("def test_add()")
    assert "assert 1 == 1" in out


def test_strip_code_fence_unfenced() -> None:
    raw = "def test_x():\n    assert True"
    out = _strip_code_fence(raw)
    assert out.endswith("\n")
    assert "def test_x" in out


def test_has_test_fn_finds_top_level() -> None:
    assert _has_test_fn("def test_foo():\n    pass\n")
    assert _has_test_fn("import x\n\ndef test_bar(): pass\n")


def test_has_test_fn_misses_non_test() -> None:
    assert not _has_test_fn("def helper():\n    pass\n")
    assert not _has_test_fn("# comment only\n")


def test_build_user_prompt_includes_source_and_coverage(src_file: Path) -> None:
    user = _build_user_prompt(
        source_text=src_file.read_text(),
        source_path=str(src_file),
        existing_tests="",
        baseline_coverage=0.5,
        current_coverage=0.6,
        kept_tests=["def test_kept(): pass"],
        target_coverage=0.8,
    )
    assert "def add" in user
    assert "Baseline line coverage: 50.00%" in user
    assert "Current line coverage: 60.00%" in user
    assert "Target line coverage: 80.00%" in user
    assert "test_kept" in user


def test_test_writer_rejects_missing_source(tmp_path: Path) -> None:
    bogus = tmp_path / "nope.py"
    with pytest.raises(ValueError, match="is not a file"):
        test_writer(source_path=str(bogus))


def test_test_writer_no_runner_yields_descriptive_reason(src_file: Path) -> None:
    out = test_writer(source_path=str(src_file))
    assert isinstance(out, TestWriterResult)
    assert out.attempts == 0
    assert out.generated == []
    assert "no test_runner" in out.reason


def test_test_writer_loop_terminates_at_target(
    src_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mock runner returns increasing coverage; loop stops at target."""
    # Schedule of (passed, coverage, summary) the runner returns per call.
    # Call 0 = baseline, then one per attempt.
    schedule = [
        (True, 0.40, "baseline"),
        (True, 0.60, "after attempt 1"),
        (True, 0.85, "after attempt 2"),  # crosses target
    ]
    call_idx = {"n": 0}

    def runner(
        *, source_path: str, existing_tests_path: str | None, candidate_test: str | None
    ) -> tuple[bool, float, str]:
        i = call_idx["n"]
        call_idx["n"] += 1
        return schedule[i]

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        return _agent_result("def test_extra():\n    assert True\n")

    monkeypatch.setattr("lab.bodies.test_writer.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.test_writer.body.run_agent", _fake_run_agent)

    cfg = TestWriterConfig(target_coverage=0.80, max_attempts=10)
    out = test_writer(source_path=str(src_file), config=cfg, test_runner=runner)

    assert out.baseline_coverage == pytest.approx(0.40)
    assert out.final_coverage == pytest.approx(0.85)
    assert out.attempts == 2
    assert len(out.generated) == 2
    assert all(g.kept for g in out.generated)
    assert "reached target coverage" in out.reason


def test_test_writer_discards_failing_test(src_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Mock runner reports the candidate fails; body discards with right reason."""
    schedule = [
        (True, 0.40, "baseline"),
        (False, 0.40, "AssertionError on line 2"),  # candidate failed
        (True, 0.85, "after kept attempt"),  # next attempt passes + crosses target
    ]
    call_idx = {"n": 0}

    def runner(
        *, source_path: str, existing_tests_path: str | None, candidate_test: str | None
    ) -> tuple[bool, float, str]:
        i = call_idx["n"]
        call_idx["n"] += 1
        return schedule[i]

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        return _agent_result("def test_thing():\n    assert True\n")

    monkeypatch.setattr("lab.bodies.test_writer.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.test_writer.body.run_agent", _fake_run_agent)

    cfg = TestWriterConfig(target_coverage=0.80, max_attempts=5)
    out = test_writer(source_path=str(src_file), config=cfg, test_runner=runner)

    assert len(out.generated) == 2
    failed = out.generated[0]
    assert failed.kept is False
    assert failed.passes is False
    assert failed.reason.startswith("failed_to_pass")
    kept = out.generated[1]
    assert kept.kept is True
    assert kept.passes is True


def test_test_writer_discards_no_coverage_gain(
    src_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mock runner reports coverage flat; body discards with no_coverage_gain reason."""
    schedule = [
        (True, 0.40, "baseline"),
        (True, 0.40, "passed but no new coverage"),  # flat
        (True, 0.40, "still flat"),  # flat again -> attempts cap
    ]
    call_idx = {"n": 0}

    def runner(
        *, source_path: str, existing_tests_path: str | None, candidate_test: str | None
    ) -> tuple[bool, float, str]:
        i = call_idx["n"]
        call_idx["n"] += 1
        return schedule[i]

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        return _agent_result("def test_redundant():\n    assert 1 == 1\n")

    monkeypatch.setattr("lab.bodies.test_writer.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.test_writer.body.run_agent", _fake_run_agent)

    cfg = TestWriterConfig(target_coverage=0.80, max_attempts=2)
    out = test_writer(source_path=str(src_file), config=cfg, test_runner=runner)

    assert out.attempts == 2
    assert len(out.generated) == 2
    assert all(g.kept is False for g in out.generated)
    assert all(g.reason == "no_coverage_gain" for g in out.generated)
    # Final coverage stays at baseline because nothing was kept.
    assert out.final_coverage == pytest.approx(0.40)


def test_test_writer_respects_max_attempts(src_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Loop bounded by max_attempts even when target never reached."""
    # Baseline + every candidate adds a tiny sliver of coverage; never crosses target.
    coverages = [0.10] + [0.10 + 0.05 * (i + 1) for i in range(20)]
    call_idx = {"n": 0}

    def runner(
        *, source_path: str, existing_tests_path: str | None, candidate_test: str | None
    ) -> tuple[bool, float, str]:
        i = call_idx["n"]
        call_idx["n"] += 1
        return True, coverages[i], "ok"

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        return _agent_result("def test_small_gain():\n    assert True\n")

    monkeypatch.setattr("lab.bodies.test_writer.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.test_writer.body.run_agent", _fake_run_agent)

    cfg = TestWriterConfig(target_coverage=0.99, max_attempts=3)
    out = test_writer(source_path=str(src_file), config=cfg, test_runner=runner)

    assert out.attempts == 3
    assert len(out.generated) == 3
    assert all(g.kept for g in out.generated)
    assert "exhausted max_attempts" in out.reason


def test_test_writer_baseline_already_at_target(
    src_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If baseline >= target, no attempts run."""

    def runner(
        *, source_path: str, existing_tests_path: str | None, candidate_test: str | None
    ) -> tuple[bool, float, str]:
        return True, 0.95, "already there"

    monkeypatch.setattr("lab.bodies.test_writer.body.get_settings", _FakeSettings)

    cfg = TestWriterConfig(target_coverage=0.80)
    out = test_writer(source_path=str(src_file), config=cfg, test_runner=runner)

    assert out.attempts == 0
    assert out.generated == []
    assert out.baseline_coverage == pytest.approx(0.95)
    assert out.final_coverage == pytest.approx(0.95)
    assert "already meets target" in out.reason


def test_test_writer_baseline_failure_aborts(
    src_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If the baseline suite doesn't pass, we abort with a descriptive reason."""

    def runner(
        *, source_path: str, existing_tests_path: str | None, candidate_test: str | None
    ) -> tuple[bool, float, str]:
        return False, 0.20, "existing test_broken failed"

    monkeypatch.setattr("lab.bodies.test_writer.body.get_settings", _FakeSettings)

    out = test_writer(source_path=str(src_file), test_runner=runner)
    assert out.attempts == 0
    assert "baseline test suite does not pass" in out.reason
    assert out.generated == []


def test_test_writer_no_test_fn_in_response_skips_runner(
    src_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """LLM returns garbage (no test_* function) → record discard, don't call runner."""
    runner_calls: list[str | None] = []

    def runner(
        *, source_path: str, existing_tests_path: str | None, candidate_test: str | None
    ) -> tuple[bool, float, str]:
        runner_calls.append(candidate_test)
        return True, 0.50, "baseline"

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        return _agent_result("def helper():\n    return 42\n")  # no test_*

    monkeypatch.setattr("lab.bodies.test_writer.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.test_writer.body.run_agent", _fake_run_agent)

    cfg = TestWriterConfig(target_coverage=0.99, max_attempts=2)
    out = test_writer(source_path=str(src_file), config=cfg, test_runner=runner)

    # Only the baseline call should have hit the runner.
    assert runner_calls == [None]
    assert len(out.generated) == 2
    assert all(g.reason == "no_test_fn_found" for g in out.generated)


def test_generated_test_model_round_trips() -> None:
    g = GeneratedTest(
        test_code="def test_x(): pass\n",
        passes=True,
        coverage_delta=0.1,
        kept=True,
        reason="kept",
    )
    assert g.kept
    assert g.test_code.startswith("def test_x")
