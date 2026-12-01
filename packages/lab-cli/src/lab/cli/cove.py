"""`lab cove` — Chain-of-Verification draft/verify/revise."""

from __future__ import annotations

import typer

from lab.cli._common import console

cove_app = typer.Typer(
    help="Chain-of-Verification: draft → plan-verify → independent verify → revise"
)


@cove_app.command("ask")
def cove_ask_cmd(
    question: str = typer.Argument(..., help="The question to answer"),
    writer_model: str = typer.Option("qwen3-4b-ft-toolcall-q4-latest", "--writer-model"),
    planner_model: str = typer.Option("qwen3-4b-ft-toolcall-q4-latest", "--planner-model"),
    verifier_model: str = typer.Option("qwen3-4b-ft-toolcall-q4-latest", "--verifier-model"),
    reviser_model: str = typer.Option("qwen3-4b-ft-toolcall-q4-latest", "--reviser-model"),
    timeout: int = typer.Option(90, "--timeout"),
    show_trace: bool = typer.Option(
        False, "--show-trace", help="Print draft + every verification Q/A pair"
    ),
) -> None:
    """Answer `question` via the Chain-of-Verification pattern.

    The model drafts an answer, plans verification questions, answers each
    one in isolation (no draft-bias), and revises using the verification
    answers as ground truth. Useful for high-stakes factual answers where
    a single-shot LAR would hallucinate specifics.

    Natural cloud wiring: keep writer + reviser on tier-0 local; route
    planner + verifier through tier-1 cloud where hallucination-detection
    matters most.
    """
    from lab.bodies.chain_of_verification import chain_of_verification

    out = chain_of_verification(
        question=question,
        writer_model=writer_model,
        planner_model=planner_model,
        verifier_model=verifier_model,
        reviser_model=reviser_model,
        timeout=timeout,
    )
    if show_trace:
        console.print("[bold]── initial draft ──[/]")
        console.print(out.initial_draft)
        console.print(f"\n[bold]── verifications ({len(out.verifications)}) ──[/]")
        for v in out.verifications:
            mark = "[green]ok[/]" if v.ok else "[red]error[/]"
            console.print(f"\n[cyan]Q ({mark}):[/] {v.question}\n[dim]A:[/] {v.answer}")
        console.print("\n[bold]── revised answer ──[/]")
    console.print(out.final_answer)
    console.print(
        f"\n[dim]planner_parse_ok={out.planner_parse_ok} verifications={len(out.verifications)}[/]"
    )
