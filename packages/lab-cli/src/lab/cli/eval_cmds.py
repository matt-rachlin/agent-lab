"""`lab eval` — evaluator framework."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.table import Table

from lab.cli._common import console
from lab.eval import ApplyReport, apply_to_experiment, get_registry, load_evaluators_from
from lab.eval.builtin import register_all as register_builtin_evaluators

# ---------------------------------------------------------------------------
# eval
# ---------------------------------------------------------------------------

eval_app = typer.Typer(help="Evaluator framework")

# Phase 16.4 follow-up: prompts subgroup wires the lab.eval.prompts +
# lab.eval.prompt_tests modules into the CLI. Lives in eval_cli.py to
# keep this module from growing past its current ~1.2k lines.
from lab.eval_cli import prompts_app as _prompts_app  # noqa: E402
from lab.eval_cli import register_contam_command as _register_contam_command  # noqa: E402

eval_app.add_typer(_prompts_app, name="prompts")
_register_contam_command(eval_app)


@eval_app.command("list")
def eval_list(
    extra: Path | None = typer.Option(None, "--from", help="Also load user evaluators from PATH"),
) -> None:
    """List registered evaluators (built-ins + optional user dir)."""
    register_builtin_evaluators()
    if extra:
        new = load_evaluators_from(extra)
        console.print(f"loaded {len(new)} user evaluator(s) from {extra}")
    table = Table("Name", "Version", "Category", "Threshold", "Description")
    for entry in sorted(get_registry().values(), key=lambda e: e.name):
        table.add_row(
            entry.name, entry.version, entry.category, str(entry.threshold), entry.description
        )
    console.print(table)


@eval_app.command("apply")
def eval_apply(
    experiment: str = typer.Argument(..., help="Experiment slug"),
    only: list[str] = typer.Option([], "--only", help="Restrict to named evaluators (repeatable)"),
    extra: Path | None = typer.Option(None, "--from", help="Also load user evaluators from PATH"),
    judge_model: str = typer.Option(
        "gpt-oss-20b-cloud", "--judge", help="LiteLLM model_name for LLM-judge evaluators"
    ),
    no_judge: bool = typer.Option(False, "--no-judge", help="Disable judge (llm_judge evals skip)"),
    workers: int = typer.Option(
        4,
        "--workers",
        help=(
            "Parallel workers for MinIO trace fetch + LLM-judge calls. "
            "Default 4 (Ollama Cloud Pro tier per-loaded-model ceiling). "
            "Set to 1 for fully-serial."
        ),
    ),
    sample_pct: float = typer.Option(
        100.0,
        "--sample-pct",
        help=(
            "Continuous-eval sampling mode (Wave 1 master plan §7). "
            "Score only this percentage of done runs, subsampled "
            "deterministically by hashing (sample_seed, run_id). "
            "Default 100.0 = all runs (preserves existing behavior). "
            "Set to 1.0 for production shadow-eval; auditable: same "
            "--sample-seed re-scores the same cohort."
        ),
    ),
    sample_seed: int = typer.Option(
        0,
        "--sample-seed",
        help=(
            "Seed for deterministic subsampling. Two runs of "
            "`eval apply` with the same --sample-pct and --sample-seed "
            "score bit-for-bit the same subset of runs."
        ),
    ),
) -> None:
    """Apply registered evaluators to every done run in an experiment."""
    from lab.core._jobs_shim import (
        Job,  # pyright: ignore[reportAttributeAccessIssue]  # Job is bound via optional jobs_status import; unresolvable in lean/CI venv
    )
    from lab.eval.judge import make_judge

    register_builtin_evaluators()
    if extra:
        loaded = load_evaluators_from(extra)
        console.print(f"loaded {len(loaded)} user evaluator(s) from {extra}")
    names = list(only) if only else None
    judge = None if no_judge else make_judge(model=judge_model)
    label_extra = f" only={'+'.join(names)}" if names else ""
    sample_extra = f" sample={sample_pct:.1f}%@seed{sample_seed}" if sample_pct < 100.0 else ""
    label = f"lab eval apply {experiment}{label_extra}{sample_extra} (workers={workers})"
    reports: list[ApplyReport] = []
    with Job.submit(
        title=label,
        kind="experiment",
        description=(
            f"Score every done run of experiment {experiment} with the registered "
            f"evaluators{' (' + '+'.join(names) + ' only)' if names else ''}"
            f"{' plus the ' + judge_model + ' LLM judge' if judge is not None else ' (no judge)'}, "
            f"writing eval_results rows. {workers} worker(s)"
            f"{f'; deterministic {sample_pct:.1f}% subsample at seed {sample_seed}' if sample_pct < 100.0 else ''}. "
            "These scores are what the ADR-009 scoreboard reads."
        ),
        links={"exp": experiment},
    ) as job:
        reports = apply_to_experiment(
            experiment,
            evaluator_names=names,
            judge=judge,
            job=job,
            workers=workers,
            sample_pct=sample_pct,
            sample_seed=sample_seed,
        )
    table = Table("Evaluator", "Runs", "Scored", "Skipped", "Passed", "Failed")
    for r in reports:
        table.add_row(
            r.evaluator,
            str(r.n_runs),
            str(r.n_scored),
            str(r.n_skipped),
            f"[green]{r.n_passed}[/]",
            f"[red]{r.n_failed}[/]" if r.n_failed else "0",
        )
    console.print(table)


@eval_app.command("ingest-harbor")
def eval_ingest_harbor(
    results_path: Path = typer.Argument(..., help="Path to Harbor verifier output (JSON Lines)"),
    run_id: str = typer.Option(..., "--run-id", help="experiment_runs.run_id to attach results to"),
    suite: str = typer.Option("harbor", "--suite", help="Task suite name (default: harbor)"),
    trust: str = typer.Option(
        "unverified",
        "--trust",
        help="Trust level recorded in raw JSONB (e.g. unverified, verified)",
    ),
) -> None:
    """Read a Harbor verifier output file and write one row per task to eval_results.

    The input file must be JSON Lines with at least:
      {"task": "<slug>", "passed": <bool>, "score": <float>}

    The run_id must already exist in experiment_runs. Tasks not found in the
    tasks table are skipped (warning logged).
    """
    from lab.eval.external.harbor_ingest import ingest_harbor_run

    if not results_path.exists():
        console.print(f"[red]error[/] results file not found: {results_path}")
        raise typer.Exit(code=2)

    counts = ingest_harbor_run(results_path, run_id=run_id, suite=suite, trust_level=trust)
    console.print(
        f"[green]harbor ingest done[/] "
        f"rows_written={counts['rows_written']} "
        f"passed={counts['passed']} "
        f"failed={counts['failed']} "
        f"skipped_unknown_task={counts['skipped_unknown_task']}"
    )
