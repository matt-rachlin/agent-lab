"""`lab docs` — documentation helpers."""

from __future__ import annotations

import subprocess
from datetime import datetime as _datetime
from pathlib import Path

import typer
from rich.table import Table

from lab.cli._common import console

docs_app = typer.Typer(help="Documentation helpers")


@docs_app.command("recent")
def docs_recent(
    n: int = typer.Option(10, "--n", "-n", help="Number of recent files to list"),
    root: Path = typer.Option(None, "--root", help="Docs root (defaults to <code_root>/docs)"),
) -> None:
    """List the N most recently modified docs (excluding _templates/)."""
    from lab.core.settings import get_settings

    code_root = get_settings().code_root
    if root is None:
        root = code_root / "docs"
    files: list[tuple[float, Path]] = []
    for p in root.rglob("*.md"):
        if "_templates" in p.parts:
            continue
        if p.name.startswith("_") or p.name == "index.md":
            continue
        files.append((p.stat().st_mtime, p))
    files.sort(reverse=True)
    table = Table("Modified", "Path")
    for mtime, p in files[:n]:
        when = _datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
        rel = str(p).replace(str(code_root) + "/", "")
        table.add_row(when, rel)
    console.print(table)


@docs_app.command("serve")
def docs_serve(
    port: int = typer.Option(8001, "--port", help="Local port for `mkdocs serve`"),
) -> None:
    """Local-only MkDocs Material dev server (no publishing target — by design)."""

    console.print(f"[green]serving docs at[/] http://localhost:{port}")
    subprocess.call(["uv", "run", "mkdocs", "serve", "--dev-addr", f"127.0.0.1:{port}"])


@docs_app.command("build")
def docs_build() -> None:
    """Build the docs site to ./site (local-only, not published)."""

    from lab.core.settings import get_settings

    subprocess.call(["uv", "run", "mkdocs", "build", "--strict"])
    console.print(f"[green]built[/] {get_settings().code_root}/site")
