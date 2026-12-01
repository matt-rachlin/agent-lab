"""`lab architect` — spec-writer meta-agent (EXP-028)."""

from __future__ import annotations

import sys
from pathlib import Path

import typer

from lab.cli._common import console

# ---------------------------------------------------------------------------
# architect — spec-writer meta-agent (EXP-028)
# ---------------------------------------------------------------------------

architect_app = typer.Typer(
    help="Spec-writer: given a one-line goal, draft an EXP-NNN pre-reg markdown"
)


@architect_app.command("spec")
def architect_spec_cmd(
    goal: str = typer.Argument(
        ..., help="One-line goal, e.g. 'build a deployable analyst that reads the lab DB'"
    ),
    model: str = typer.Option("gemma4-12b", "--model"),
    max_tool_calls: int = typer.Option(12, "--max-tool-calls"),
    timeout: int = typer.Option(180, "--timeout"),
    out: Path | None = typer.Option(
        None, "--out", help="Write the draft to a file instead of stdout"
    ),
) -> None:
    """Draft an EXP-NNN markdown pre-reg from a one-line goal (EXP-028).

    Read-only: no write tool registered. Prints to stdout by default. With
    --out, writes the markdown to the file. The user reviews-and-merges; this
    command does NOT commit the draft.
    """
    from lab.bodies.architect import spec as architect_spec

    res = architect_spec(
        goal=goal,
        model=model,
        max_tool_calls=max_tool_calls,
        timeout=timeout,
    )
    draft_md = res.get("draft") or ""
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(draft_md, encoding="utf-8")
        console.print(f"wrote {len(draft_md):,} bytes to [bold]{out}[/]")
    else:
        sys.stdout.write(draft_md)
        sys.stdout.write("\n")
        sys.stdout.flush()
