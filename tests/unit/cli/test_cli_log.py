"""CLI wiring tests for `lab log` (new / backfill daily-log scaffolds).

Both commands write under ``<code_root>/docs/log``; we patch
``lab.core.settings.get_settings`` to a tmp code_root so the scaffolds land in a
sandbox. Under test: file creation + DocMeta frontmatter, the no-overwrite exit,
invalid-date exit 2, and that backfill degrades to a "no commits" skeleton when
git yields nothing (tmp_path is not a repo).
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from typer.testing import CliRunner

from lab.cli.log import log_app

runner = CliRunner()


def _settings(code_root: Path) -> SimpleNamespace:
    return SimpleNamespace(code_root=code_root)


def test_help_lists_subcommands() -> None:
    result = runner.invoke(log_app, ["--help"])
    assert result.exit_code == 0, result.output
    assert "new" in result.output
    assert "backfill" in result.output


def test_new_creates_scaffold(tmp_path: Path) -> None:
    with patch("lab.core.settings.get_settings", return_value=_settings(tmp_path)):
        result = runner.invoke(log_app, ["new", "2026-07-20"])
    assert result.exit_code == 0, result.output
    assert "created" in result.output
    target = tmp_path / "docs" / "log" / "2026-07-20.md"
    body = target.read_text(encoding="utf-8")
    assert "doc_id: log-2026-07-20" in body
    assert "## Intent" in body


def test_new_refuses_overwrite(tmp_path: Path) -> None:
    with patch("lab.core.settings.get_settings", return_value=_settings(tmp_path)):
        first = runner.invoke(log_app, ["new", "2026-07-20"])
        assert first.exit_code == 0, first.output
        second = runner.invoke(log_app, ["new", "2026-07-20"])
    assert second.exit_code == 0, second.output
    assert "exists" in second.output


def test_new_invalid_date_exits_2(tmp_path: Path) -> None:
    with patch("lab.core.settings.get_settings", return_value=_settings(tmp_path)):
        result = runner.invoke(log_app, ["new", "not-a-date"])
    assert result.exit_code == 2
    assert "invalid date" in result.output


def test_backfill_no_commits_writes_skeleton(tmp_path: Path) -> None:
    # tmp_path is not a git repo → git log yields nothing → "no commits" skeleton.
    with patch("lab.core.settings.get_settings", return_value=_settings(tmp_path)):
        result = runner.invoke(log_app, ["backfill", "2026-06-29"])
    assert result.exit_code == 0, result.output
    assert "backfilled" in result.output
    body = (tmp_path / "docs" / "log" / "2026-06-29.md").read_text(encoding="utf-8")
    assert "no commits recorded this day" in body
    assert "backfilled" in body  # tag in frontmatter


def test_backfill_invalid_date_exits_2(tmp_path: Path) -> None:
    with patch("lab.core.settings.get_settings", return_value=_settings(tmp_path)):
        result = runner.invoke(log_app, ["backfill", "13-13-13"])
    assert result.exit_code == 2
    assert "invalid date" in result.output
