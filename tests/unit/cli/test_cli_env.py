"""CLI wiring tests for `lab env doctor` (preflight env-var check).

The registry of required vars lives in `lab._env_registry`; here we pin the
doctor's exit contract — 0 iff every *required* var is present and non-empty,
1 otherwise, with optional-missing reported as INFO. We patch REQUIRED_ENV_VARS
with a tiny synthetic list and point ``--env-file`` at a nonexistent path so no
real .env is loaded and the settings root is never consulted.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from lab.cli import app
from lab.cli.env import env_app

runner = CliRunner()

# `env` has a single command (`doctor`), so Typer collapses it when the sub-app
# is invoked directly. Real invocations go through the assembled root `app`
# (also exercising the `name="env"` mount); --help stays on the sub-app.

_FAKE_VARS = [
    ("LAB_TEST_REQUIRED", True, "a required synthetic var"),
    ("LAB_TEST_OPTIONAL", False, "an optional synthetic var"),
]


def test_help_shows_env_file_option() -> None:
    from typer.main import get_command

    cmd = get_command(env_app)
    opts = {o for prm in cmd.params for o in prm.opts}
    for sub in getattr(cmd, "commands", {}).values():
        opts.update(o for prm in sub.params for o in prm.opts)
    assert "--env-file" in opts


def test_doctor_all_required_present_exits_0(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("lab._env_registry.REQUIRED_ENV_VARS", _FAKE_VARS)
    monkeypatch.setenv("LAB_TEST_REQUIRED", "set")
    monkeypatch.delenv("LAB_TEST_OPTIONAL", raising=False)
    result = runner.invoke(app, ["env", "doctor", "--env-file", str(tmp_path / "absent.env")])
    assert result.exit_code == 0, result.output
    assert "0 error(s)" in result.output
    assert "1 optional-missing" in result.output


def test_doctor_missing_required_exits_1(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("lab._env_registry.REQUIRED_ENV_VARS", _FAKE_VARS)
    monkeypatch.delenv("LAB_TEST_REQUIRED", raising=False)
    result = runner.invoke(app, ["env", "doctor", "--env-file", str(tmp_path / "absent.env")])
    assert result.exit_code == 1
    assert "1 error(s)" in result.output
    assert "ERROR" in result.output
