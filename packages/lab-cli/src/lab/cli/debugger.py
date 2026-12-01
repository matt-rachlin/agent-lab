"""`lab debugger` — pure-logic failure classifier + propose-fix."""

from __future__ import annotations

import typer

from lab.cli._common import console

# ---------------------------------------------------------------------------
# debugger — pure-logic failure classifier + propose-fix
# ---------------------------------------------------------------------------

debugger_app = typer.Typer(help="Diagnose a failing run: classify + propose-fix")


@debugger_app.command("diagnose")
def debugger_diagnose_cmd(
    run_id: str = typer.Argument(
        "", help="Run id (live mode). Pass --error instead for synthetic."
    ),
    error_text: str = typer.Option("", "--error", help="Synthetic error string"),
) -> None:
    """Classify a failure mode + emit a runbook-style proposed fix."""
    from lab.bodies.debugger import diagnose_run

    d = diagnose_run(
        run_id=run_id or None,
        error=error_text or None,
    )
    console.print(f"[bold]Failure class:[/] {d.failure_class}")
    if d.matched_signature:
        console.print(f"  matched: {d.matched_signature!r}")
    console.print(f"  error excerpt: {d.error_excerpt[:200]}")
    if d.notes:
        console.print("  notes:")
        for n in d.notes:
            console.print(f"    - {n}")
    console.print("[bold]Proposed fix:[/]")
    for i, step in enumerate(d.proposed_fix, start=1):
        console.print(f"  {i}. {step}")
    if d.related_paths:
        console.print("[bold]Related paths:[/]")
        for p in d.related_paths:
            console.print(f"  - {p}")
