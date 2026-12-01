"""`lab messaging` — typed message-bus helpers (ADR-033)."""

from __future__ import annotations

import typer
from rich.table import Table

from lab.cli._common import console

# ---------------------------------------------------------------------------
# messaging — preflight for the typed message-bus (ADR-033)
# ---------------------------------------------------------------------------

messaging_app = typer.Typer(help="Typed message-bus helpers (ADR-033)")


@messaging_app.command("doctor")
def messaging_doctor() -> None:
    """Check that the ``message_trace`` table is reachable + up to date.

    Bodies that wire ``MessageBus(persist=True)`` for replay-debug
    silently emit nothing when migration ``013_message_trace.sql`` is
    missing because :func:`lab.platform.messaging.persist_message`
    soft-degrades on ``OperationalError``. Run this before the first
    persisted composition run to catch the drift up-front.
    """
    from lab.platform.messaging import check_messaging_health

    health = check_messaging_health()
    table = Table("Status", "Detail")
    if health.ok:
        table.add_row("[green]OK[/]", "message_trace reachable, schema matches")
        console.print(table)
        return
    table.add_row("[red]ERROR[/]", health.reason)
    if health.missing_columns:
        table.add_row("missing columns", ", ".join(health.missing_columns))
    console.print(table)
    raise typer.Exit(code=1)
