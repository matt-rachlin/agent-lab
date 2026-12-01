"""`lab steward` — deployable lab-housekeeping body (EXP-024)."""

from __future__ import annotations

import subprocess
import sys

import typer

from lab.cli._common import console

# ---------------------------------------------------------------------------
# steward — deployable lab-housekeeping body (EXP-024)
# ---------------------------------------------------------------------------

steward_app = typer.Typer(
    help="Lab steward: read-only morning brief over queue / GPU / docs / MLflow / findings"
)


@steward_app.command("report")
def steward_report_cmd(
    model: str = typer.Option("gemma4-12b", "--model"),
    max_tool_calls: int = typer.Option(12, "--max-tool-calls"),
    timeout: int = typer.Option(90, "--timeout"),
    num_ctx: int | None = typer.Option(None, "--num-ctx"),
    push_sticky: bool = typer.Option(
        False, "--push-sticky", help="Pipe the brief into `sticky push` after producing it."
    ),
) -> None:
    """Produce a markdown morning brief via the read-only steward body (EXP-024).

    Read-only: H1 holds by construction (no write tool registered). Prints the
    brief to stdout; --push-sticky additionally calls `sticky push` so the note
    lands in the top-right glance window.
    """
    from lab.bodies.steward import report as steward_report

    out = steward_report(
        model=model,
        max_tool_calls=max_tool_calls,
        timeout=timeout,
        num_ctx=num_ctx,
    )
    sys.stdout.write(out["brief"] or "")
    sys.stdout.write("\n")
    sys.stdout.flush()
    if push_sticky and out.get("brief"):
        try:
            subprocess.run(
                ["sticky", "push", out["brief"]],
                check=False,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            console.print(f"[yellow]sticky push failed:[/] {exc}")
