"""`lab drafter` — deployable F-NNN finding-drafter body (EXP-025)."""

from __future__ import annotations

import sys
from pathlib import Path

import typer

from lab.cli._common import console

# ---------------------------------------------------------------------------
# drafter — deployable F-NNN finding-drafter body (EXP-025)
# ---------------------------------------------------------------------------

drafter_app = typer.Typer(help="Finding drafter: given a sweep slug, draft an F-NNN markdown")


@drafter_app.command("draft")
def drafter_draft_cmd(
    slug: str = typer.Argument(..., help="Completed sweep slug (e.g. FT-EVAL-BFCL-001-N8)"),
    model: str = typer.Option("gemma4-12b", "--model"),
    max_tool_calls: int = typer.Option(10, "--max-tool-calls"),
    timeout: int = typer.Option(120, "--timeout"),
    out: Path | None = typer.Option(
        None, "--out", help="Write the draft to a file instead of stdout"
    ),
) -> None:
    """Draft an F-NNN finding markdown for completed sweep `slug` (EXP-025).

    Read-only: no write tool registered. Prints to stdout by default. With
    --out, writes to the file. The user reviews-and-merges; this command does
    NOT commit the draft anywhere.
    """
    from lab.bodies.drafter import draft as drafter_draft

    res = drafter_draft(slug=slug, model=model, max_tool_calls=max_tool_calls, timeout=timeout)
    draft_md = res.get("draft") or ""
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(draft_md, encoding="utf-8")
        console.print(f"wrote {len(draft_md):,} bytes to [bold]{out}[/]")
    else:
        sys.stdout.write(draft_md)
        sys.stdout.write("\n")
        sys.stdout.flush()
