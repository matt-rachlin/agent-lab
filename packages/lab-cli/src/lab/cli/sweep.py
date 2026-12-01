"""`lab sweep` — comparison sweeps."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import typer
from rich.table import Table

from lab.cli._common import console
from lab.core.experiment import (
    is_pre_registered,
)
from lab.sweep.config import load_sweep
from lab.sweep.runner import cancel_sweep, get_sweep_status, reconcile_sweep, run_sweep

# ---------------------------------------------------------------------------
# sweep
# ---------------------------------------------------------------------------

sweep_app = typer.Typer(help="Comparison sweeps")


@sweep_app.command("run")
def sweep_run(
    config: Path = typer.Argument(..., exists=True, readable=True),
    dry_run: bool = typer.Option(False, "--dry-run", help="Don't actually call models"),
    resume: bool = typer.Option(True, "--resume/--no-resume", help="Skip already-done runs"),
    enforce_pre_registration: bool = typer.Option(
        True,
        "--enforce-pre-registration/--no-enforce-pre-registration",
        help=(
            "Refuse to start if the experiment slug is not pre-registered (no "
            "plan_git_sha). Default ON (ADR-008: a result that is not "
            "pre_registered can reach at most validity_passed). Use --exploratory "
            "to run an unregistered sweep, which stamps its runs legacy."
        ),
    ),
    exploratory: bool = typer.Option(
        False,
        "--exploratory",
        help=(
            "Escape hatch: run an unregistered/hypothesis-generating sweep. "
            "Bypasses the pre-registration gate AND stamps every run legacy "
            "(ADR-008 caps legacy/exploratory runs at validity_passed — they "
            "can generate hypotheses, never confirm them)."
        ),
    ),
    allow_slow_models: bool = typer.Option(
        False,
        "--allow-slow-models",
        help=(
            "Phase 19e: opt into ceiling-class models tagged `slow_mode` in "
            "lab.models (e.g. llama-3.3-70b-q4 at 6-10 tok/s). Default off."
        ),
    ),
    key_file: Path = typer.Option(
        None,  # resolved below via get_settings().services_root
        "--key-file",
        help="Path to LiteLLM master key file (defaults to <services_root>/litellm-master-key)",
    ),
    queue: bool = typer.Option(
        False,
        "--queue",
        help=(
            "Enqueue into the pueue gpu group (labeled with the experiment slug) "
            "instead of running in-process. Serializes GPU work and surfaces the "
            "sweep in the Bridge Queue + Lab tabs with live console output."
        ),
    ),
) -> None:
    """Run a sweep from a YAML config."""
    import shutil

    from lab.core.settings import get_settings
    from lab.sweep.runner import SlowModelGateError

    if key_file is None:
        key_file = get_settings().services_root / "litellm-master-key"

    spec = load_sweep(config)

    if queue:
        # Re-invoke this same command (minus --queue) under pueue's gpu group so
        # it serializes against other GPU work and shows up in the Queue tab. The
        # slug label is what Bridge uses to link the pueue task <-> experiment.
        pueue = shutil.which("pueue") or "/home/user/.local/bin/pueue"
        lab_bin = str(Path(sys.executable).with_name("lab"))
        inner = [lab_bin, "sweep", "run", str(config.resolve())]
        if not resume:
            inner.append("--no-resume")
        if dry_run:
            inner.append("--dry-run")
        if not enforce_pre_registration:
            inner.append("--no-enforce-pre-registration")
        if exploratory:
            inner.append("--exploratory")
        if allow_slow_models:
            inner.append("--allow-slow-models")
        inner += ["--key-file", str(key_file)]
        result = subprocess.run(
            [
                pueue,
                "add",
                "-g",
                "gpu",
                "-w",
                str(get_settings().code_root),
                "--label",
                spec.experiment.slug,
                "--",
                *inner,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        out = (result.stdout + result.stderr).strip()
        console.print(out or f"enqueued {spec.experiment.slug}")
        raise typer.Exit(code=result.returncode)

    if exploratory:
        console.print(
            f"[yellow]exploratory[/]: {spec.experiment.slug!r} runs are stamped "
            f"legacy (ADR-008: capped at validity_passed — hypothesis-generating, "
            f"not confirmatory)."
        )
    elif enforce_pre_registration and not is_pre_registered(spec.experiment.slug):
        console.print(
            f"[red]ERROR[/]: experiment {spec.experiment.slug!r} is not pre-registered. "
            f"Run `lab exp register {spec.experiment.plan_path}` first, "
            f"pass --exploratory to run it as a legacy/exploratory sweep, "
            f"or --no-enforce-pre-registration to disable the gate."
        )
        raise typer.Exit(code=2)
    litellm_key = key_file.read_text().strip()
    # Lock memory + graphics clocks high for the duration of the sweep — suppresses
    # NVIDIA-Wayland display engine flashes from clock transitions. Best-effort; if
    # sudo / nvidia-smi unavailable, falls through silently. Disable with
    # GPU_CLOCK_LOCK=0. See ~/docs/decisions/2026-06-17-*-gpu-clock-lock-*.md.
    from lab.core.gpu_clock import locked_high

    try:
        with locked_high():
            summary = run_sweep(
                spec,
                litellm_key=litellm_key,
                resume=resume,
                dry_run=dry_run,
                allow_slow_models=allow_slow_models,
                exploratory=exploratory,
            )
    except SlowModelGateError as exc:
        console.print(f"[red]ERROR[/]: {exc}")
        raise typer.Exit(code=2) from exc
    console.print(f"[bold green]summary[/]: {summary}")
    if summary.get("errors", 0) > 0:
        raise typer.Exit(code=1)


@sweep_app.command("status")
def sweep_status() -> None:
    """Show in-flight sweeps: active experiment_runs, GPU lease, running PIDs."""
    s = get_sweep_status()
    if s.sweep_pids:
        pid_table = Table("Slug", "PID")
        for slug, pid in s.sweep_pids:
            pid_table.add_row(slug, str(pid))
        console.print(pid_table)
    else:
        console.print("[dim]no sweep pidfiles[/]")
    holder = s.gpu_lease_holder or "[dim](free)[/]"
    console.print(f"[bold]gpu lease[/]: {holder} (ttl {s.gpu_lease_ttl}s)")
    if s.in_progress:
        table = Table("Run", "Slug", "Model", "Seed", "Started")
        for row in s.in_progress:
            table.add_row(
                str(row["run_id"])[:12],
                str(row["experiment_slug"]),
                str(row["model"]),
                str(row["seed"]),
                str(row["started_at"]),
            )
        console.print(table)
    else:
        console.print("[dim]no runs in_progress[/]")


@sweep_app.command("cancel")
def sweep_cancel(
    slug: str = typer.Argument(..., help="Experiment slug whose sweep to cancel"),
    release_lease: bool = typer.Option(
        True, "--release-lease/--no-release-lease", help="Also force-release the GPU lease."
    ),
) -> None:
    """Signal the running sweep (SIGTERM) and release the GPU lease."""
    result = cancel_sweep(slug, release_lease=release_lease)
    if result["signaled"] is None:
        console.print(f"[yellow]no active sweep pid found for[/] {slug}")
    else:
        console.print(f"[green]signaled[/] pid {result['signaled']} for {slug}")
    if result["released_lease"]:
        console.print("[green]released[/] GPU lease")


def _print_reconciliation(rec) -> None:  # type: ignore[no-untyped-def]
    if not rec.experiment_found:
        console.print(
            f"[yellow]experiment {rec.slug!r} not found in the DB[/] "
            "(never dispatched, or wrong slug). Expected "
            f"{rec.expected} cells from the config."
        )
        return
    table = Table("Metric", "Cells")
    table.add_row("expected (matrix)", str(rec.expected))
    table.add_row("[green]done[/]", str(rec.done))
    table.add_row("[red]failed (error)[/]" if rec.failed else "failed (error)", str(rec.failed))
    table.add_row("[yellow]missing[/]" if rec.missing else "missing", str(rec.missing))
    table.add_row(
        "[yellow]trace drift[/]" if rec.trace_drift else "trace drift (done, no file)",
        str(rec.trace_drift),
    )
    console.print(table)


@sweep_app.command("recover")
def sweep_recover(
    config: Path = typer.Argument(..., exists=True, readable=True),
    show_cells: bool = typer.Option(False, "--show-cells", help="List each incomplete cell."),
) -> None:
    """Reconcile a sweep's expected matrix against DB rows + on-disk traces (read-only).

    Answers "what did not finish, and why?" after a crash / OOM / pueue kill by
    comparing the config's ``models x seeds x prompts`` matrix to the
    ``experiment_runs`` rows and each done row's trace file. Records nothing.
    """
    rec = reconcile_sweep(load_sweep(config))
    _print_reconciliation(rec)
    if rec.experiment_found and show_cells and rec.incomplete:
        itable = Table("model", "seed", "prompt", "status")
        for c in rec.incomplete:
            itable.add_row(c.model, str(c.seed), c.prompt, c.status)
        console.print(itable)
    if rec.experiment_found and rec.clean:
        console.print("[green]sweep is complete[/] — every matrix cell is done with a live trace.")


@sweep_app.command("retry-failed")
def sweep_retry_failed(
    config: Path = typer.Argument(..., exists=True, readable=True),
    run: bool = typer.Option(
        False, "--run", help="Actually re-dispatch (via `sweep run --resume`). Default: dry."
    ),
    queue: bool = typer.Option(
        False, "--queue", help="With --run, enqueue on the pueue gpu group."
    ),
) -> None:
    """Reconcile, then resume only the failed/missing cells.

    Recovery rides on ``sweep run --resume``, which idempotently skips rows already
    ``done`` (run_id is deterministic), so a completed cell is never re-run. Without
    ``--run`` this is a dry preview: it prints the reconciliation and the exact
    resume command.
    """
    rec = reconcile_sweep(load_sweep(config))
    _print_reconciliation(rec)
    if not rec.experiment_found:
        raise typer.Exit(0)
    n = len(rec.incomplete)
    if n == 0:
        console.print("[green]nothing to retry[/] — no failed or missing cells.")
        raise typer.Exit(0)
    console.print(f"[bold]{n} cell(s)[/] to (re)run: {rec.failed} failed + {rec.missing} missing.")
    resume_cmd = ["lab", "sweep", "run", str(config.resolve()), "--resume"]
    if queue:
        resume_cmd.append("--queue")
    if not run:
        console.print("[dim]dry run — re-dispatch with:[/]\n  " + " ".join(resume_cmd))
        raise typer.Exit(0)
    console.print("[bold]re-dispatching[/] via resume …")
    result = subprocess.run(resume_cmd, check=False)
    raise typer.Exit(code=result.returncode)
