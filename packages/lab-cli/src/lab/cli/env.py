"""`lab env` — preflight env-var doctor (audit P3.6)."""

from __future__ import annotations

import os
from pathlib import Path

import typer
from rich.table import Table

from lab.cli._common import console

# ---------------------------------------------------------------------------
# env — preflight env-var doctor (audit P3.6, 2026-06-15)
# ---------------------------------------------------------------------------

env_app = typer.Typer(help="Environment preflight helpers")


@env_app.command("doctor")
def env_doctor(
    env_file: Path = typer.Option(
        None,
        "--env-file",
        help="Project .env file to load (defaults to <code_root>/.env).",
    ),
) -> None:
    """Check that required env vars are set + non-empty.

    Loads the project .env via python-dotenv, then checks every entry in
    ``lab._env_registry.REQUIRED_ENV_VARS``. Exit 0 iff all required vars
    are present and non-empty; exit 1 otherwise. Optional missing vars are
    reported as INFO.
    """
    from dotenv import load_dotenv

    from lab._env_registry import REQUIRED_ENV_VARS
    from lab.core.settings import get_settings

    if env_file is None:
        env_file = get_settings().code_root / ".env"
    if env_file.exists():
        load_dotenv(env_file, override=False)

    table = Table("Status", "Var", "Required", "Hint")
    n_err = 0
    n_warn = 0
    for name, required, hint in REQUIRED_ENV_VARS:
        val = os.environ.get(name)
        missing_or_empty = val is None or val == ""
        if missing_or_empty:
            if required:
                status = "[red]ERROR[/]"
                n_err += 1
            else:
                status = "[yellow]INFO[/]"
                n_warn += 1
        else:
            status = "[green]OK[/]"
        table.add_row(status, name, "yes" if required else "no", hint)
    console.print(table)
    console.print(
        f"[bold]summary[/]: {n_err} error(s), {n_warn} optional-missing, "
        f"env_file={env_file} {'(loaded)' if env_file.exists() else '(missing)'}"
    )
    if n_err > 0:
        raise typer.Exit(code=1)
