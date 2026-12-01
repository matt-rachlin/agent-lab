"""`lab` bare top-level commands: manifest, notify, today, version."""

from __future__ import annotations

import typer

from lab.cli._common import console
from lab.core.daily_log import ensure_today, open_in_editor
from lab.core.manifest import capture as capture_manifest
from lab.core.notify import get_ntfy_url, notify

# ---------------------------------------------------------------------------
# manifest / models — wrappers for parity with `uv run python -m lab.manifest`
# ---------------------------------------------------------------------------


def manifest_capture(
    extra: str = typer.Option("", "--extra", help="JSON string to merge into manifest.extra"),
) -> None:
    """Capture an environment manifest and persist to lab DB + MinIO."""
    import json

    extra_dict = json.loads(extra) if extra else None
    m = capture_manifest(extra=extra_dict)
    console.print(f"[green]manifest[/] sha={m.sha}")


def notify_command(
    message: str = typer.Argument(..., help="Notification body"),
    title: str = typer.Option("lab", "--title", "-T", help="Notification title"),
    priority: str = typer.Option("default", "--priority", "-p", help="min|low|default|high|max"),
    tags: list[str] = typer.Option([], "--tag", help="ntfy tag (repeatable)"),
) -> None:
    """Send a notification (ntfy.sh + best-effort notify-send)."""
    url = get_ntfy_url()
    if url:
        console.print(f"[dim]ntfy → {url}[/]")
    ok = notify(
        message,
        title=title,
        priority=priority,  # type: ignore[arg-type]
        tags=tags or None,
    )
    if not ok:
        console.print("[yellow]no notification channel reachable[/]")
        raise typer.Exit(code=1)


def today_command(
    no_editor: bool = typer.Option(
        False, "--no-editor", help="Don't spawn $EDITOR; just print the path"
    ),
) -> None:
    """Open (or create) today's daily log; pre-fills from yesterday's `## Tomorrow` section."""
    path, created = ensure_today()
    console.print(
        f"[{'green' if created else 'yellow'}]{'created' if created else 'opened'}[/] {path}"
    )
    if no_editor:
        return
    rc = open_in_editor(path)
    if rc != 0:
        raise typer.Exit(code=rc)


def version() -> None:
    """Print the lab version."""
    from importlib.metadata import PackageNotFoundError
    from importlib.metadata import version as pkg_version

    try:
        console.print(pkg_version("lab"))
    except PackageNotFoundError:
        console.print("0.0.1+local")
