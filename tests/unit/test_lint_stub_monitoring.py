from __future__ import annotations

from pathlib import Path

import pytest
from scripts import lint_stub_monitoring as lint


def _lint(source: str) -> list[lint.Violation]:
    return lint.lint_source(source, Path("scripts/exp_test.py"))


@pytest.mark.parametrize("prefix", ["STUB", "stub", "StUb"])
def test_stub_literal_fails_in_any_case(prefix: str) -> None:
    violations = _lint(f'def abort_check():\n    print("{prefix}: not implemented")\n')

    assert [violation.reason for violation in violations] == ["string literal starts with STUB"]


def test_empty_method_fails() -> None:
    violations = _lint("class Monitor:\n    def daily_monitor(self):\n        pass\n")

    assert len(violations) == 1
    assert violations[0].function == "daily_monitor"
    assert "empty body" in violations[0].reason


@pytest.mark.parametrize(
    "body",
    ["pass", "...", '"""Documentation only."""', '"""Documentation."""\n    pass'],
)
def test_pass_ellipsis_or_docstring_only_is_empty(body: str) -> None:
    assert "empty body" in _lint(f"def result_check():\n    {body}\n")[0].reason


def test_real_monitoring_call_passes() -> None:
    source = "def abort_check():\n    return evaluate_kill_criteria(state)\n"

    assert _lint(source) == []


def test_todo_comment_without_call_fails() -> None:
    source = "def foo_check():\n    # TODO implement\n    x = 1\n"

    violations = _lint(source)

    assert [violation.reason for violation in violations] == [
        "TODO present but body contains no call expressions"
    ]


def test_todo_literal_without_call_fails() -> None:
    assert "TODO present" in _lint('def foo_monitor():\n    return "TODO: implement"\n')[0].reason


def test_todo_with_a_call_passes() -> None:
    source = "def foo_check():\n    # TODO refine thresholds\n    return evaluate(state)\n"

    assert _lint(source) == []


def test_exemption_marker_with_reason_suppresses_stub() -> None:
    source = """\
def abort_check():
    print("STUB: not implemented")
    # STUB_MONITOR_EXEMPT: wired in EXP-031
"""

    assert _lint(source) == []


def test_exemption_without_reason_does_not_suppress_stub() -> None:
    source = """\
def abort_check():
    # STUB_MONITOR_EXEMPT:
    print("STUB: not implemented")
"""

    assert len(_lint(source)) == 1


def test_prefix_check_name_is_not_a_target() -> None:
    assert _lint('def check_foo():\n    print("STUB: not implemented")\n') == []


def test_nested_scope_calls_do_not_make_outer_todo_compute() -> None:
    source = """\
def outer_check():
    # TODO wire this monitor
    def helper():
        evaluate(state)
    return helper
"""

    assert "no call expressions" in _lint(source)[0].reason


def test_cli_reports_required_format_and_exit_status(capsys: pytest.CaptureFixture[str]) -> None:
    status = lint.main(["tests/fixtures/does-not-exist.py"])

    output = capsys.readouterr().out.strip()
    assert status == 1
    assert output.startswith("tests/fixtures/does-not-exist.py:1: <parse>:")


def test_cli_returns_zero_when_clean(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "exp_clean.py"
    path.write_text("def abort_run():\n    stop_experiment()\n", encoding="utf-8")

    assert lint.main([str(path)]) == 0
    assert capsys.readouterr().out == ""


def test_no_args_scans_default_globs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    target = scripts / "build_trial.py"
    target.write_text("def daily_monitor():\n    pass\n", encoding="utf-8")
    (scripts / "ordinary.py").write_text("def daily_monitor():\n    pass\n", encoding="utf-8")
    monkeypatch.setattr(lint, "REPO_ROOT", tmp_path)

    assert lint.main([]) == 1
    output = capsys.readouterr().out
    assert str(target) in output
    assert "ordinary.py" not in output
