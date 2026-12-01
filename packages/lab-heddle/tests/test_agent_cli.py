"""``heddle agent`` CLI: new / list / show / rm / set-default, offline via CliRunner.

Mirrors ``test_registry_plug.py``'s CLI-seam pattern: a fresh ``typer.Typer``
with ``agent_cli.register(app)`` mounted, ``HEDDLE_AGENTS_PATH`` pointed at
``tmp_path``, unique spec names + registry cleanup on teardown.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from pathlib import Path

import pytest
import typer
from lab.heddle.agent_cli import register
from lab.heddle.runs import registry, spec_store
from typer.testing import CliRunner


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> typer.Typer:
    d = tmp_path / "agents"
    d.mkdir()
    monkeypatch.setenv("HEDDLE_AGENTS_PATH", str(d))
    a = typer.Typer()
    register(a)
    return a


@pytest.fixture
def name() -> Iterator[str]:
    n = "cli-test-agent"
    yield n
    with contextlib.suppress(KeyError):
        registry.unregister(n)


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


def test_new_writes_a_file_and_list_shows_it(
    app: typer.Typer, runner: CliRunner, name: str
) -> None:
    res = runner.invoke(
        app,
        ["agent", "new", name, "--system-prompt", "be helpful", "--tool", "read_file"],
    )
    assert res.exit_code == 0, res.output
    assert f"{name}@1" in res.output

    loaded = spec_store.discover()
    assert [ls.spec.name for ls in loaded] == [name]
    assert loaded[0].spec.tools == ("read_file",)

    listed = runner.invoke(app, ["agent", "list"])
    assert listed.exit_code == 0
    assert f"{name}@1" in listed.output
    assert "[file" in listed.output
    # built-ins are merged into the same view
    assert "echo@1" in listed.output
    assert "built-in" in listed.output


def test_new_rejects_unknown_tool(app: typer.Typer, runner: CliRunner, name: str) -> None:
    res = runner.invoke(app, ["agent", "new", name, "--tool", "not_a_real_tool"])
    assert res.exit_code == 2
    assert "unknown tool" in res.output
    assert spec_store.discover() == []  # nothing written on failure


def test_new_from_clones_then_overrides(app: typer.Typer, runner: CliRunner, name: str) -> None:
    res = runner.invoke(
        app,
        ["agent", "new", name, "--from", "shell", "--system-prompt", "cloned prompt"],
    )
    assert res.exit_code == 0, res.output
    loaded = spec_store.discover()
    assert loaded[0].spec.tools == ("shell_exec",)  # inherited from `shell`
    assert loaded[0].spec.system_prompt == "cloned prompt"  # overridden


def test_show_reports_source_path_and_max_turns(
    app: typer.Typer, runner: CliRunner, name: str
) -> None:
    runner.invoke(app, ["agent", "new", name, "--max-turns", "7", "--system-prompt", "hi"])
    shown = runner.invoke(app, ["agent", "show", name])
    assert shown.exit_code == 0
    assert "version: 1 (default)" in shown.output
    assert "max_turns: 7" in shown.output
    assert f"{name}@1.json" in shown.output  # source path surfaced


def test_show_builtin_reports_in_code_source(app: typer.Typer, runner: CliRunner) -> None:
    shown = runner.invoke(app, ["agent", "show", "echo"])
    assert shown.exit_code == 0
    assert "built-in, in-code" in shown.output


def test_rm_deletes_file_backed_spec(app: typer.Typer, runner: CliRunner, name: str) -> None:
    runner.invoke(app, ["agent", "new", name, "--system-prompt", "hi"])
    res = runner.invoke(app, ["agent", "rm", name])
    assert res.exit_code == 0
    assert "removed" in res.output
    assert spec_store.discover() == []


def test_rm_refuses_builtin(app: typer.Typer, runner: CliRunner) -> None:
    res = runner.invoke(app, ["agent", "rm", "echo"])
    assert res.exit_code == 1
    assert "cannot be deleted" in res.output


def test_set_default_via_cli(app: typer.Typer, runner: CliRunner, name: str) -> None:
    runner.invoke(app, ["agent", "new", name, "--version", "1", "--system-prompt", "one"])
    runner.invoke(
        app, ["agent", "new", name, "--version", "2", "--no-default", "--system-prompt", "two"]
    )
    res = runner.invoke(app, ["agent", "set-default", name, "2"])
    assert res.exit_code == 0
    by_version = {ls.version: ls.default for ls in spec_store.discover()}
    assert by_version == {"1": False, "2": True}


def test_set_default_unknown_version_errors(app: typer.Typer, runner: CliRunner, name: str) -> None:
    runner.invoke(app, ["agent", "new", name, "--system-prompt", "one"])
    res = runner.invoke(app, ["agent", "set-default", name, "99"])
    assert res.exit_code == 1
    assert "no file-backed" in res.output
