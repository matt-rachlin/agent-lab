"""CLI wiring tests for `lab data add-benchmark`.

The external loaders (`load_bfcl_tasks` etc.) are covered by `lab.eval.external`
tests; here we pin the command's branch selection, the per-category count table,
the ``--dry-run`` short-circuit (no DB write), and the exit-2 error paths
(unknown benchmark, unknown category). The loader + `register_tasks` are patched
at their resolution names so nothing is downloaded or persisted.
"""

from __future__ import annotations

from unittest.mock import patch

from typer.testing import CliRunner

from lab.cli import app
from lab.cli.data import data_app

runner = CliRunner()

# `data` has a single command (`add-benchmark`), so Typer collapses it when the
# sub-app is invoked directly. Real invocations go through the assembled root
# `app` (also exercising the `name="data"` mount); --help stays on the sub-app.


class _FakeTask:
    def __init__(self, category: str) -> None:
        self.category = category


def test_help_mentions_add_benchmark() -> None:
    result = runner.invoke(data_app, ["--help"])
    assert result.exit_code == 0, result.output
    assert "add-benchmark" in result.output


def test_add_bfcl_dry_run_loads_but_does_not_register() -> None:
    tasks = [_FakeTask("simple"), _FakeTask("simple"), _FakeTask("multiple")]
    with (
        patch("lab.eval.external.bfcl.load_bfcl_tasks", return_value=tasks) as loader,
        patch("lab.cli.data.register_tasks") as reg,
    ):
        result = runner.invoke(
            app,
            [
                "data",
                "add-benchmark",
                "bfcl-v3",
                "--category",
                "simple",
                "--category",
                "multiple",
                "--dry-run",
            ],
        )
    assert result.exit_code == 0, result.output
    loader.assert_called_once()
    reg.assert_not_called()
    assert "loaded" in result.output
    assert "dry-run" in result.output


def test_add_bfcl_registers_when_not_dry_run() -> None:
    tasks = [_FakeTask("simple"), _FakeTask("parallel")]
    with (
        patch("lab.eval.external.bfcl.load_bfcl_tasks", return_value=tasks),
        patch("lab.cli.data.register_tasks", return_value=2) as reg,
    ):
        result = runner.invoke(app, ["data", "add-benchmark", "bfcl-v3", "--category", "simple"])
    assert result.exit_code == 0, result.output
    reg.assert_called_once()
    assert "registered" in result.output
    assert "bfcl-v3-ast" in result.output


def test_add_unknown_benchmark_exits_2() -> None:
    result = runner.invoke(app, ["data", "add-benchmark", "not-a-bench"])
    assert result.exit_code == 2
    assert "unknown benchmark" in result.output


def test_add_bfcl_unknown_category_exits_2() -> None:
    result = runner.invoke(app, ["data", "add-benchmark", "bfcl-v3", "--category", "bogus"])
    assert result.exit_code == 2
    assert "unknown bfcl" in result.output.lower()
