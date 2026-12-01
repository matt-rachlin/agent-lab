"""`lab scout` — research-scout recommendation queue (ADR-010)."""

from __future__ import annotations

import sys

import typer
from rich.table import Table

from lab.cli._common import console

# ---------------------------------------------------------------------------
# scout — research-scout recommendation queue (ADR-010)
# ---------------------------------------------------------------------------

scout_app = typer.Typer(help="Research scout: context + recommendation queue")


@scout_app.command("context")
def scout_context_cmd() -> None:
    """Emit the scout's grounding (charter + profile + doc titles + dedup list)."""
    from lab.bodies.scout import context_bundle

    sys.stdout.write(context_bundle())


@scout_app.command("add")
def scout_add_cmd(
    source_url: str = typer.Argument(..., help="Source URL (dedup key)"),
    title: str = typer.Option(..., "--title"),
    category: str = typer.Option(
        ..., "--category", help="model|architecture|software|paper|method|benchmark"
    ),
    why: str = typer.Option(..., "--why", help="why relevant to us"),
    confidence: str = typer.Option("medium", "--confidence", help="low|medium|high"),
) -> None:
    """Add a cited recommendation (deduped on source_url)."""
    from lab.bodies.scout import add_recommendation

    result = add_recommendation(
        source_url=source_url,
        title=title,
        category=category,
        why_relevant=why,
        confidence=confidence,
    )
    console.print(f"[{'green' if result == 'added' else 'yellow'}]{result}[/] {source_url}")


@scout_app.command("scan")
def scout_scan_cmd(
    focus: str = typer.Argument(..., help="What to scan for"),
    model: str = typer.Option("qwen3-4b-ft-toolcall-q4-latest", "--model"),
    max_recs: int = typer.Option(6, "--max-recs"),
    max_tool_calls: int = typer.Option(24, "--max-tool-calls"),
    num_ctx: int | None = typer.Option(
        None, "--num-ctx", help="Ollama context window; raise for reasoning drivers (gpt-oss)"
    ),
) -> None:
    """Autonomous scout scan (ADR-011): the model searches sources + logs cited recs."""
    from lab.bodies.scout import run_scan

    out = run_scan(
        focus=focus,
        model=model,
        max_recs=max_recs,
        max_tool_calls=max_tool_calls,
        num_ctx=num_ctx,
    )
    console.print(f"[green]scan done[/]: {out}")


@scout_app.command("list")
def scout_list_cmd(
    status: str = typer.Option(None, "--status", help="new|triaged|actioned|rejected"),
) -> None:
    """List the recommendation queue."""
    from lab.bodies.scout import list_recommendations

    rows = list_recommendations(status)
    if not rows:
        console.print("(no recommendations)")
        return
    table = Table("status", "conf", "category", "title", "source")
    for r in rows:
        table.add_row(
            str(r["status"]),
            str(r["confidence"]),
            str(r["category"]),
            str(r["title"])[:48],
            str(r["source_url"])[:48],
        )
    console.print(table)
