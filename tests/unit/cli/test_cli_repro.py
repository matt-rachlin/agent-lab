"""CLI wiring tests for `lab repro` (reproduction recipe + verification).

`repro` is a single callback command. We drive it against a real ``result.json``
under tmp_path (passed as the target) so ``_find_result`` resolves without the
run-root scan, and patch ``_git`` for sha-reachability. Under test: the exit-code
contract — 0 = reproducible (sha reachable + clean tree), 1 = not fully
reproducible (dirty / no-provenance), 2 = target not found.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

from lab.cli.repro import repro_app

runner = CliRunner()


def _write_result(tmp_path: Path, *, dirty: bool, with_prov: bool = True) -> Path:
    doc: dict[str, object] = {"exp_slug": "EXP-054"}
    if with_prov:
        doc["provenance"] = {
            "git_sha": "abc123def456",
            "git_dirty": dirty,
            "env_lock_sha256": "0" * 64,
            "captured_at": "2026-07-20T00:00:00Z",
        }
    p = tmp_path / "result.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    return p


def test_help_shows_target_arg() -> None:
    result = runner.invoke(repro_app, ["--help"])
    assert result.exit_code == 0, result.output
    assert "target" in result.output.lower()


def test_reproducible_clean_tree_exits_0() -> None:
    with runner.isolated_filesystem():
        res = _write_result(Path("."), dirty=False)
        with patch("lab.cli.repro._git", return_value=(0, "")):
            result = runner.invoke(repro_app, [str(res)])
    assert result.exit_code == 0, result.output
    assert "REPRODUCIBLE" in result.output
    assert "reproduction recipe" in result.output


def test_dirty_tree_exits_1() -> None:
    with runner.isolated_filesystem():
        res = _write_result(Path("."), dirty=True)
        with patch("lab.cli.repro._git", return_value=(0, "")):
            result = runner.invoke(repro_app, [str(res)])
    assert result.exit_code == 1
    assert "DIRTY" in result.output


def test_missing_provenance_exits_1(tmp_path: Path) -> None:
    res = _write_result(tmp_path, dirty=False, with_prov=False)
    result = runner.invoke(repro_app, [str(res)])
    assert result.exit_code == 1
    # normalize whitespace: the CLI line-wraps at terminal width, which can split
    # a multi-word phrase across a newline ("has no\nprovenance").
    assert "no provenance" in " ".join(result.output.lower().split())


def test_target_not_found_exits_2() -> None:
    with patch("lab.cli.repro._find_result", return_value=None):
        result = runner.invoke(repro_app, ["EXP-999"])
    assert result.exit_code == 2
    assert "no result.json" in " ".join(result.output.lower().split())
