"""CLI wiring tests for `lab tasks` (task-suite management).

The registry logic (`load_tasks` / `register_tasks` / `list_suites`) is covered
by `lab.tasks` tests; here we pin the Typer wiring: arg parsing, table render,
and the exit codes. The registry calls are patched at the names the commands
resolve (`lab.cli.tasks.*`) so no DB is touched.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

from lab.cli.tasks import tasks_app

runner = CliRunner()


def test_help_lists_subcommands() -> None:
    result = runner.invoke(tasks_app, ["--help"])
    assert result.exit_code == 0, result.output
    assert "load" in result.output
    assert "list" in result.output


def test_list_renders_suite_counts() -> None:
    with patch("lab.cli.tasks.list_suites", return_value=[("smoke", 3), ("bfcl-v3-ast", 40)]):
        result = runner.invoke(tasks_app, ["list"])
    assert result.exit_code == 0, result.output
    assert "smoke" in result.output
    assert "bfcl-v3-ast" in result.output


def test_load_registers_and_reports(tmp_path: Path) -> None:
    suite_file = tmp_path / "suite.yaml"
    suite_file.write_text("suite: smoke\ntasks: []\n", encoding="utf-8")
    with (
        patch("lab.cli.tasks.load_tasks", return_value=[object(), object()]) as ld,
        patch("lab.cli.tasks.register_tasks", return_value=2) as reg,
    ):
        result = runner.invoke(tasks_app, ["load", str(suite_file)])
    assert result.exit_code == 0, result.output
    ld.assert_called_once()
    reg.assert_called_once()
    assert "registered" in result.output
    assert "2" in result.output


def test_load_rejects_missing_file(tmp_path: Path) -> None:
    # exists=True on the Argument → Typer usage error (exit 2), never touches load_tasks.
    with patch("lab.cli.tasks.load_tasks") as ld:
        result = runner.invoke(tasks_app, ["load", str(tmp_path / "nope.yaml")])
    assert result.exit_code == 2
    ld.assert_not_called()
