"""CLI wiring tests for `lab docs` (recent / build / serve).

`recent` is read-only over the docs tree; `build`/`serve` shell out to mkdocs.
We patch ``lab.core.settings.get_settings`` to a tmp code_root and stub
``subprocess.call`` so no mkdocs process runs. Under test: the recent-files
table (ordering + exclusions) and that build/serve dispatch the right argv.
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from typer.testing import CliRunner

from lab.cli.docs import docs_app

runner = CliRunner()


def _settings(code_root: Path) -> SimpleNamespace:
    return SimpleNamespace(code_root=code_root)


def test_help_lists_subcommands() -> None:
    result = runner.invoke(docs_app, ["--help"])
    assert result.exit_code == 0, result.output
    for sub in ("recent", "build", "serve"):
        assert sub in result.output


def test_recent_lists_recent_md_excluding_templates_and_index(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    (docs / "_templates").mkdir(parents=True)
    (docs / "adr").mkdir(parents=True)
    real = docs / "adr" / "ADR-100-thing.md"
    real.write_text("# thing", encoding="utf-8")
    (docs / "index.md").write_text("# index", encoding="utf-8")  # excluded (index.md)
    (docs / "_templates" / "tpl.md").write_text("# tpl", encoding="utf-8")  # excluded (_templates)
    # Make the real doc newest so it sorts first.
    os.utime(real, (2_000_000_000, 2_000_000_000))

    with patch("lab.core.settings.get_settings", return_value=_settings(tmp_path)):
        result = runner.invoke(docs_app, ["recent", "-n", "5"])
    assert result.exit_code == 0, result.output
    assert "ADR-100-thing.md" in result.output
    assert "tpl.md" not in result.output
    assert "index.md" not in result.output


def test_build_invokes_mkdocs_build(tmp_path: Path) -> None:
    with (
        patch("lab.core.settings.get_settings", return_value=_settings(tmp_path)),
        patch("lab.cli.docs.subprocess.call", return_value=0) as call,
    ):
        result = runner.invoke(docs_app, ["build"])
    assert result.exit_code == 0, result.output
    argv = call.call_args.args[0]
    assert argv[:4] == ["uv", "run", "mkdocs", "build"]
    assert "built" in result.output


def test_serve_invokes_mkdocs_serve_with_port() -> None:
    with patch("lab.cli.docs.subprocess.call", return_value=0) as call:
        result = runner.invoke(docs_app, ["serve", "--port", "9123"])
    assert result.exit_code == 0, result.output
    argv = call.call_args.args[0]
    assert argv[:4] == ["uv", "run", "mkdocs", "serve"]
    assert "127.0.0.1:9123" in argv
    assert "9123" in result.output
