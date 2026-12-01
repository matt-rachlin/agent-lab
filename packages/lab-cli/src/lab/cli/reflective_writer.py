"""`lab reflective-writer` — write->critique->revise loop (ADR-014)."""

from __future__ import annotations

from pathlib import Path

import typer

from lab.cli._common import console

# ---------------------------------------------------------------------------
# reflective-writer — write→critique→revise loop (ADR-014 §4 cyclical)
# ---------------------------------------------------------------------------

reflective_writer_app = typer.Typer(
    help="Reflective writer: drafter + critic loop until satisfied or budget hit"
)


@reflective_writer_app.command("write")
def reflective_writer_write_cmd(
    task: str = typer.Argument(..., help="What to write (one line or quoted prose)"),
    writer_model: str = typer.Option("qwen3-4b-ft-toolcall-q4-latest", "--writer-model"),
    critic_model: str = typer.Option("qwen3-4b-ft-toolcall-q4-latest", "--critic-model"),
    max_revisions: int = typer.Option(3, "--max-revisions"),
    show_rounds: bool = typer.Option(
        False, "--show-rounds", help="Print every intermediate draft + critique"
    ),
    out: Path | None = typer.Option(None, "--out", help="Write final draft to a file"),
) -> None:
    """Draft `task`; critic gates each revision; loop until satisfied.

    The natural cheap-bulk + strong-judge wiring is to pass
    `--critic-model glm-5.1-cloud` (or a similar tier-1 cloud model) while
    keeping `--writer-model` on the local tier-0 default. Per ADR-026 the
    runtime spend-checks each tier-1 call independently.
    """
    from lab.bodies.reflective_writer import reflective_write

    res = reflective_write(
        task=task,
        writer_model=writer_model,
        critic_model=critic_model,
        max_revisions=max_revisions,
    )
    if show_rounds:
        for r in res.rounds:
            console.print(
                f"\n[bold cyan]── round {r.iteration} "
                f"(satisfied={r.satisfied}, parse_ok={r.parse_ok}) ──[/]"
            )
            console.print(f"[dim]draft:[/]\n{r.draft}")
            console.print(f"[dim]critique:[/] {r.critique_raw}")
        console.print("\n[bold]── final draft ──[/]")
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(res.final_draft, encoding="utf-8")
        console.print(f"wrote {len(res.final_draft):,} bytes to [bold]{out}[/]")
    else:
        console.print(res.final_draft)
    console.print(
        f"\n[dim]iterations={res.iterations} satisfied={res.satisfied} "
        f"writer_calls={res.writer_tool_calls} critic_calls={res.critic_tool_calls}[/]"
    )
