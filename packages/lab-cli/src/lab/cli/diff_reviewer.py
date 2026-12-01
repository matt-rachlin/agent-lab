"""`lab diff-reviewer` — three-lens code review of a git diff."""

from __future__ import annotations

import sys
from pathlib import Path

import typer

from lab.cli._common import console

# ---------------------------------------------------------------------------
# diff-reviewer — three-lens code review of a git diff
# ---------------------------------------------------------------------------

diff_reviewer_app = typer.Typer(
    help="Diff reviewer: correctness + security + style critics on a git diff"
)


@diff_reviewer_app.command("review")
def diff_reviewer_review_cmd(
    diff_file: Path | None = typer.Argument(
        None, help="Path to a diff file. Omit to read from stdin."
    ),
    model: str = typer.Option(
        "qwen3-4b-ft-toolcall-q4-latest",
        "--model",
        help="Default model for every lens",
    ),
    security_model: str | None = typer.Option(
        None,
        "--security-model",
        help="Override model for the security lens (e.g. glm-5.1-cloud)",
    ),
    correctness_model: str | None = typer.Option(None, "--correctness-model"),
    style_model: str | None = typer.Option(None, "--style-model"),
    timeout: int = typer.Option(90, "--timeout"),
) -> None:
    """Review a git diff under three independent lenses: correctness, security,
    style. Findings that appear under multiple lenses are merged and flagged
    with a consensus count.

    Read the diff from a file path or from stdin (`git diff main | lab
    diff-reviewer review`). Per-lens models can be tiered independently —
    common pattern is `--security-model glm-5.1-cloud` to put the
    high-cost-of-false-negative lens on a stronger model.
    """
    from lab.bodies.diff_reviewer import review_diff

    diff_text = sys.stdin.read() if diff_file is None else diff_file.read_text(encoding="utf-8")
    if not diff_text.strip():
        console.print("[red]empty diff[/]")
        raise typer.Exit(code=2)

    lens_models: dict[str, str] = {}
    if security_model:
        lens_models["security"] = security_model
    if correctness_model:
        lens_models["correctness"] = correctness_model
    if style_model:
        lens_models["style"] = style_model

    out = review_diff(diff=diff_text, model=model, lens_models=lens_models or None, timeout=timeout)
    if not out.findings:
        console.print("[green]No findings.[/]")
    for f in out.findings:
        color = {"high": "red", "medium": "yellow", "low": "dim"}.get(f.severity, "white")
        location = f"{f.file}:{f.line}" if f.line else (f.file or "<no file>")
        consensus = f" [bold]x{f.consensus_count}[/]" if f.consensus_count > 1 else ""
        console.print(
            f"[{color}]{f.severity.upper():6}[/] [{f.lens}] {location}{consensus}\n"
            f"  [bold]{f.title}[/]\n  {f.detail}"
        )
    console.print(
        f"\n[dim]high={out.n_high} medium={out.n_medium} low={out.n_low}; "
        f"per-lens={out.lens_results}"
        + (f"; parse_failures={out.lens_parse_failures}" if out.lens_parse_failures else "")
        + "[/]"
    )
