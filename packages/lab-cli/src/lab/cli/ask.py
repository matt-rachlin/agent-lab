"""`lab ask` — verifier-grounded research_assistant body (ADR-042 / EXP-053)."""

from __future__ import annotations

import sys

import typer
from rich.table import Table

from lab.cli._common import console


def ask_cmd(
    question: str = typer.Argument(..., help="The research question"),
    model: str = typer.Option("deepseek-r1-7b", "--model", help="Draft/extract driver model"),
    k: int = typer.Option(8, "--k", help="KB retrieval top-k"),
    json_out: bool = typer.Option(
        False, "--json", help="Emit the raw ResearchAnswer JSON to stdout and nothing else."
    ),
) -> None:
    """Answer `question` with the verifier-grounded research_assistant (ADR-042).

    Runs the ``lab.bodies.research_assistant`` body CONTAINERIZED (ADR-039)
    via the ``research-assistant`` spec, then renders the draft, a per-claim
    verdict table (claim / verifier / verdict), the verified/refuted/
    unverified counts, and the retrieved source paths. Each load-bearing
    claim whose shape is computable (arithmetic, algebra, SAT/UNSAT, Lean,
    code property) is graded by the matching verifier tool, NOT a judge.
    """
    from lab._container_invoke import ContainerInvokeError, run_body_in_container
    from lab.bodies.research_assistant import ResearchAnswer

    try:
        raw = run_body_in_container(
            runner="scripts/run_research_assistant.py",
            spec="conf/agents/research-assistant.yaml",
            args=["--question", question, "--model", model, "--k", str(k)],
            out_suffix=".json",
            label=f"lab ask: {question[:48]}",
        )
    except ContainerInvokeError as exc:
        console.print(f"[red]research-assistant failed:[/] {exc}")
        raise typer.Exit(code=1) from exc

    if json_out:
        sys.stdout.write(raw)
        if not raw.endswith("\n"):
            sys.stdout.write("\n")
        sys.stdout.flush()
        return

    try:
        answer = ResearchAnswer.model_validate_json(raw)
    except ValueError as exc:
        console.print(f"[red]could not parse ResearchAnswer JSON:[/] {exc}")
        raise typer.Exit(code=1) from exc

    console.print("[bold]── draft ──[/]")
    console.print(answer.draft or "[dim](empty draft)[/]")

    if answer.claims:
        table = Table("Claim", "Verifier", "Verdict")
        _verdict_color = {"verified": "green", "refuted": "red", "unverified": "yellow"}
        for c in answer.claims:
            color = _verdict_color.get(c.verdict, "white")
            table.add_row(c.text[:80], c.verifier, f"[{color}]{c.verdict}[/{color}]")
        console.print("\n[bold]── claims ──[/]")
        console.print(table)
    else:
        console.print("\n[dim](no load-bearing claims extracted)[/]")

    console.print(
        f"\n[bold]counts:[/] [green]{answer.verified_count} verified[/] / "
        f"[red]{answer.refuted_count} refuted[/] / "
        f"[yellow]{answer.unverified_count} unverified[/]"
    )

    if answer.retrieval_hits:
        console.print("\n[bold]── sources ──[/]")
        seen: set[str] = set()
        for hit in answer.retrieval_hits:
            path = str(hit.get("source_url") or hit.get("section_path") or "unknown-source")
            if path in seen:
                continue
            seen.add(path)
            console.print(f"  - {path}")
