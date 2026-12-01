"""`lab supervisor` — hierarchical decompose/dispatch/aggregate."""

from __future__ import annotations

import typer

from lab.cli._common import console

# ---------------------------------------------------------------------------
# supervisor — hierarchical decompose / dispatch / aggregate (ADR-014 §3)
# ---------------------------------------------------------------------------

supervisor_app = typer.Typer(
    help="Supervisor: decompose task, dispatch to specialist bodies, aggregate"
)


@supervisor_app.command("run")
def supervisor_run_cmd(
    task: str = typer.Argument(..., help="The compound task to decompose and dispatch"),
    decomposer_model: str = typer.Option("qwen3-4b-ft-toolcall-q4-latest", "--decomposer-model"),
    aggregator_model: str = typer.Option("qwen3-4b-ft-toolcall-q4-latest", "--aggregator-model"),
    show_plan: bool = typer.Option(False, "--show-plan", help="Print the decomposer's plan"),
    show_sub_results: bool = typer.Option(
        False, "--show-sub-results", help="Print every specialist's raw output"
    ),
) -> None:
    """Run the hierarchical supervisor on `task` with a default specialist set.

    Default specialists wired:
    - ``research`` → :mod:`lab.bodies.research_pipeline` (researcher + verifier)
    - ``write`` → :mod:`lab.bodies.reflective_writer`
    - ``debug`` → :mod:`lab.bodies.debugger`

    For a custom specialist set, call :func:`lab.bodies.supervisor.supervise`
    directly from Python.
    """
    from lab.bodies.debugger import diagnose_run
    from lab.bodies.reflective_writer import reflective_write
    from lab.bodies.research_pipeline import answer as research_answer
    from lab.bodies.supervisor import supervise

    def _research(sub_task: str) -> str:
        return research_answer(question=sub_task).answer

    def _write(sub_task: str) -> str:
        return reflective_write(task=sub_task, max_revisions=2).final_draft

    def _debug(sub_task: str) -> str:
        d = diagnose_run(error=sub_task)
        fix = "\n".join(f"- {step}" for step in d.proposed_fix)
        return f"failure_class: {d.failure_class}\nproposed fix:\n{fix}"

    out = supervise(
        task=task,
        specialists={"research": _research, "write": _write, "debug": _debug},
        decomposer_model=decomposer_model,
        aggregator_model=aggregator_model,
    )
    if show_plan:
        console.print("[bold]── plan ──[/]")
        for idx, entry in enumerate(out.plan.sub_tasks, start=1):
            console.print(f"  [{idx}] [cyan]{entry['specialist']}[/]: {entry['sub_task']}")
    if show_sub_results:
        for idx, sr in enumerate(out.sub_results, start=1):
            mark = "[green]ok[/]" if sr.ok else f"[red]error: {sr.error}[/]"
            console.print(
                f"\n[bold]── sub-result #{idx} ({sr.specialist}, {mark}) ──[/]\n{sr.output}"
            )
    console.print("\n[bold]── final answer ──[/]")
    console.print(out.final_answer)
