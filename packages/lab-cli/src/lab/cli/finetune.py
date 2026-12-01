"""`lab finetune` — LoRA-on-your-own-data pipeline (Wave-4, roadmap §64).

Config-driven "fine-tune your own assistant": a dataset of the user's own data →
a QLoRA adapter for a local base model → a registered, Bundle-usable model.

Subcommands:
  * ``validate-data`` — check a dataset (no GPU, no writes) and report row shapes.
  * ``run``           — the full pipeline (dataset → train → serve → register).
  * ``dry-run``       — everything except the GPU training step (validate the
                        serve/register wiring against already-exported artifacts,
                        or just the dataset+config when nothing is exported yet).

GPU discipline: ``run`` trains via Unsloth QLoRA — heavy on the 12 GB box. Use
``--max-steps 2`` for a smoke that exercises the whole path, and launch a full
run detached + memory-capped (see the pipeline docstring / ship notes).
"""

from __future__ import annotations

import json
from pathlib import Path

import typer

from lab.cli._common import console

finetune_app = typer.Typer(help="Fine-tune your own assistant (LoRA on your own data)")


@finetune_app.command("validate-data")
def finetune_validate_data(
    dataset: Path = typer.Argument(..., help="JSONL of your data (messages / prompt-completion)."),
    strict: bool = typer.Option(False, "--strict", help="Fail on any unusable row."),
) -> None:
    """Validate a dataset without training or writing anything."""
    from lab.finetune.dataset import DatasetError, validate_dataset

    try:
        stats = validate_dataset(dataset, strict=strict)
    except DatasetError as exc:
        console.print(f"[red]dataset invalid:[/] {exc}")
        raise typer.Exit(code=2) from exc
    console.print(
        f"[green]ok[/] {stats.n_rows} usable row(s), "
        f"{stats.n_with_tools} with tools, {stats.n_assistant_turns} assistant turn(s); "
        f"sha256={stats.sha256[:12]}…"
    )
    if stats.rejected:
        console.print(f"[yellow]{len(stats.rejected)} row(s) rejected:[/]")
        for idx, reason in stats.rejected[:20]:
            console.print(f"  [dim]row {idx}:[/] {reason}")


@finetune_app.command("run")
def finetune_run(
    config: Path = typer.Option(..., "--config", "-c", help="FinetuneConfig YAML."),
    max_steps: int = typer.Option(
        None, "--max-steps", help="Cap optimizer steps (smoke gate; omit for full epochs)."
    ),
    no_serve: bool = typer.Option(False, "--no-serve", help="Skip Ollama/LiteLLM serving."),
    no_register: bool = typer.Option(False, "--no-register", help="Skip the models-table write."),
    smoke: bool = typer.Option(False, "--smoke", help="Run the tool-call smoke after serving."),
) -> None:
    """Run the full pipeline from a config YAML."""
    from lab.finetune.config import FinetuneConfig
    from lab.finetune.pipeline import run_pipeline

    cfg = FinetuneConfig.from_yaml(config)
    if max_steps is not None:
        cfg = cfg.model_copy(update={"max_steps": max_steps})
    console.print(f"[bold]fine-tune[/] {cfg.name} → litellm_id [cyan]{cfg.litellm_id}[/]")
    receipt = run_pipeline(
        cfg,
        do_train=True,
        do_serve=not no_serve,
        do_register=not no_register,
        do_smoke=smoke,
    )
    console.print_json(json.dumps(receipt.as_dict()))
    console.print(
        f"[green]done[/] — a Bundle can now set model.default: [cyan]{receipt.litellm_id}[/]"
    )


@finetune_app.command("dry-run")
def finetune_dry_run(
    config: Path = typer.Option(..., "--config", "-c", help="FinetuneConfig YAML."),
    serve: bool = typer.Option(False, "--serve", help="Also run serve/register on exported GGUF."),
) -> None:
    """Validate the config + dataset (and optionally serve/register) WITHOUT training."""
    from lab.finetune.config import FinetuneConfig
    from lab.finetune.pipeline import run_pipeline

    cfg = FinetuneConfig.from_yaml(config)
    console.print(f"[bold]dry-run[/] {cfg.name} → litellm_id [cyan]{cfg.litellm_id}[/]")
    receipt = run_pipeline(
        cfg,
        do_train=False,
        do_serve=serve,
        do_register=serve,
        do_smoke=False,
    )
    console.print_json(json.dumps(receipt.as_dict()))
