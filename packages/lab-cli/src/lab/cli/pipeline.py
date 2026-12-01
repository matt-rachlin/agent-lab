"""`lab pipeline` — researcher -> verifier composition deployable."""

from __future__ import annotations

import sys

import typer

from lab.cli._common import console

# ---------------------------------------------------------------------------
# pipeline — research-pipeline deployable (researcher → verifier composition)
# ---------------------------------------------------------------------------

pipeline_app = typer.Typer(
    help="Research pipeline: researcher → verifier composition as a single deployable"
)


@pipeline_app.command("answer")
def pipeline_answer_cmd(
    question: str = typer.Argument(..., help="The research question"),
    researcher_model: str = typer.Option(
        "qwen3-4b-ft-toolcall-q4-latest",
        "--researcher-model",
        help="Stage 1 model (default tier-0 local; pass a *-cloud id to route tier-1)",
    ),
    verifier_model: str = typer.Option(
        "qwen3-4b-ft-toolcall-q4-latest",
        "--verifier-model",
        help="Stage 2 model (default tier-0 local; pass a *-cloud id to route tier-1)",
    ),
    timeout: int = typer.Option(90, "--timeout"),
    show_trace: bool = typer.Option(
        False, "--show-trace", help="Include researcher + verifier raw outputs in stdout."
    ),
) -> None:
    """Answer `question` via the researcher → verifier composition (first
    production deployable multi-agent body).

    Tier per ADR-026 is per-stage: each --*-model classified independently
    by `lab.platform.model_tier.classify_tier`. The spend authority check
    fires before any tier-1 call.
    """
    from lab.bodies.research_pipeline import answer as pipeline_answer

    out = pipeline_answer(
        question=question,
        researcher_model=researcher_model,
        verifier_model=verifier_model,
        researcher_timeout=timeout,
        verifier_timeout=max(30, timeout // 2),
    )
    if not out.pipeline_ok:
        console.print(f"[red]pipeline failed at stage {out.error_stage!r}:[/] {out.error}")
        raise typer.Exit(code=1)
    sys.stdout.write(out.answer + "\n")
    if out.citations:
        sys.stdout.write("\nCitations:\n")
        for c in out.citations:
            sys.stdout.write(f"  {c}\n")
    if out.notes:
        sys.stdout.write("\nNotes:\n")
        for n in out.notes:
            sys.stdout.write(f"  - {n}\n")
    if show_trace:
        import json as _json

        sys.stdout.write("\n--- researcher_output ---\n")
        sys.stdout.write(_json.dumps(out.researcher_output, default=str, indent=2)[:4000])
        sys.stdout.write("\n--- verifier_output ---\n")
        sys.stdout.write(_json.dumps(out.verifier_output or {}, default=str, indent=2)[:4000])
        sys.stdout.write("\n")
    sys.stdout.flush()
