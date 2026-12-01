"""`lab diffusion` — the diffusion domain CLI.

The ``models`` verb lists the license-aware model registry (ADR-074). The
``generate`` verb runs a text-to-image request through the local diffusers
backend **in a subprocess** using ``.venv-diffusion`` (process-per-job, ADR-076):
the CLI lives in the torch-less gate venv and shells out to
``python -m lab.diffusion.worker`` rather than importing torch itself.
"""

from __future__ import annotations

import json as _json
import os as _os
import subprocess as _subprocess
from pathlib import Path as _Path
from typing import Any

import typer
from rich.table import Table

from lab.cli._common import console

diffusion_app = typer.Typer(help="Diffusion/flow-matching generation domain")

#: The torch-carrying runtime venv the worker runs in (ADR-073 §2). Overridable
#: via env so a relocated checkout / worktree still resolves it.
_DIFFUSION_VENV = _Path(_os.environ.get("LAB_DIFFUSION_VENV", "/data/lab/code/.venv-diffusion"))


def _worker_env() -> dict[str, str]:
    """Env for the worker subprocess: lab.* on PYTHONPATH from THIS checkout.

    Worktree-safe: builds PYTHONPATH from every ``packages/*/src`` dir relative to
    this file's location, so the torch venv resolves the worktree's lab.diffusion
    code (not a stale main-checkout copy).
    """
    env = dict(_os.environ)
    # .../packages/lab-cli/src/lab/cli/diffusion.py -> packages root is parents[4].
    packages_root = _Path(__file__).resolve().parents[4]
    src_dirs = [str(p) for p in sorted(packages_root.glob("*/src")) if p.is_dir()]
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        _os.pathsep.join([*src_dirs, existing]) if existing else _os.pathsep.join(src_dirs)
    )
    return env


@diffusion_app.command("models")
def diffusion_models(
    as_json: bool = typer.Option(False, "--json", help="Emit the registry as JSON."),
    sync: bool = typer.Option(False, "--sync", help="Sync registry YAMLs to gen_models."),
) -> None:
    """List the diffusion model registry with its license fields (ADR-074).

    Reads the append-only per-model YAML entries under
    ``lab.diffusion.registry.DEFAULT_MODELS_DIR`` and prints id, family, quant,
    license, commercial status, and intent gating. ``--json`` emits the full
    field set for machine consumers (the ADR-074 verification: license fields
    populated from a fresh shell).
    """
    from lab.diffusion.registry import DEFAULT_MODELS_DIR, RegistryError, load_registry

    if sync:
        from lab.diffusion.registry_sync import sync_registry

        from lab.core.settings import get_settings

        try:
            inserted, updated, deleted, unchanged = sync_registry(
                get_settings().pg_dsn, DEFAULT_MODELS_DIR
            )
        except (RegistryError, OSError, RuntimeError, ValueError) as exc:
            console.print(f"[red]registry sync failed:[/] {exc}")
            raise typer.Exit(code=2) from exc
        console.print(
            f"[green]registry synced[/] inserted={inserted} updated={updated} "
            f"deleted={deleted} unchanged={unchanged}"
        )
        return

    try:
        registry = load_registry()
    except RegistryError as exc:
        console.print(f"[red]registry load failed:[/] {exc}")
        raise typer.Exit(code=2) from exc

    entries = registry.all()

    if as_json:
        payload = [e.model_dump(mode="json") for e in entries]
        console.print_json(_json.dumps(payload))
        return

    table = Table("id", "family", "quant", "license", "commercial", "intent", "format")
    for e in entries:
        commercial = (
            "[green]yes[/]"
            if e.commercial_ok is True
            else ("[yellow]conditional[/]" if e.commercial_ok == "conditional" else "[red]no[/]")
        )
        intent = "[yellow]internal-only[/]" if e.internal_only else "any"
        table.add_row(e.id, e.family, e.quant, e.license_id, commercial, intent, e.format)
    console.print(table)
    console.print(f"[dim]{len(entries)} model(s)[/]")


@diffusion_app.command("generate")
def diffusion_generate(
    prompt: str = typer.Argument(..., help="Text prompt to render."),
    model: str | None = typer.Option(
        None, "--model", "-m", help="Registry model id (default: agent-selectable pool)."
    ),
    seed: list[int] = typer.Option(
        [], "--seed", "-s", help="Seed(s); repeat for multiple images. Default: one random."
    ),
    size: str = typer.Option("1024x1024", "--size", help="WxH, e.g. 1024x1024 or 512x512."),
    steps: int | None = typer.Option(
        None, "--steps", help="Inference steps (default: family policy)."
    ),
    negative: str | None = typer.Option(None, "--negative", help="Negative prompt."),
    intent: str = typer.Option(
        "internal", "--intent", help="internal | commercial (license gate)."
    ),
    out_path: _Path | None = typer.Option(
        None, "--out", "-o", help="Copy the first artifact to this path after generation."
    ),
    gpu_wait_sec: float = typer.Option(
        600.0, "--gpu-wait-sec", help="Max seconds to wait for the shared GPU (yielding tenant)."
    ),
) -> None:
    """Generate image(s) via the local diffusers backend (subprocess, .venv-diffusion).

    Runs the request through ``python -m lab.diffusion.worker`` in the torch-carrying
    runtime venv (process-per-job, ADR-076): the CLI never imports torch. Every
    artifact is content-addressed, safety-scanned, and C2PA-signed; a ``gen_jobs``
    row records the run. Prints the resulting artifact SHA-256(s) and store paths.
    """
    from lab.diffusion.request import GenerationRequest, Intent, Modality

    try:
        width_s, height_s = size.lower().split("x", 1)
        width, height = int(width_s), int(height_s)
    except ValueError as exc:
        console.print(f"[red]bad --size {size!r}[/] (expected WxH, e.g. 1024x1024)")
        raise typer.Exit(code=2) from exc

    try:
        request = GenerationRequest(
            modality=Modality.IMAGE,
            prompt=prompt,
            negative_prompt=negative,
            seeds=list(seed),
            steps=steps,
            width=width,
            height=height,
            model_id=model,
            intent=Intent(intent),
        )
    except Exception as exc:  # pydantic validation / bad intent
        console.print(f"[red]invalid request:[/] {exc}")
        raise typer.Exit(code=2) from exc

    worker_py = _DIFFUSION_VENV / "bin" / "python"
    if not worker_py.exists():
        console.print(
            f"[red].venv-diffusion not found at {worker_py}[/] — run "
            "scripts/diffusion_venv_bootstrap.sh first."
        )
        raise typer.Exit(code=3)

    cmd = [
        str(worker_py),
        "-m",
        "lab.diffusion.worker",
        "--request-json",
        request.model_dump_json(),
        "--gpu-wait-sec",
        str(gpu_wait_sec),
    ]
    console.print(f"[dim]dispatching worker ({_DIFFUSION_VENV.name}, process-per-job)…[/]")
    proc = _subprocess.run(cmd, capture_output=True, text=True, env=_worker_env(), check=False)

    result = _parse_result(proc.stdout)
    if result is None:
        console.print("[red]worker produced no result[/]")
        if proc.stderr:
            console.print(f"[dim]{proc.stderr.strip()[-1000:]}[/]")
        raise typer.Exit(code=1)

    status = result.get("status")
    if status != "succeeded":
        console.print(f"[red]generation failed:[/] {result.get('error')}")
        raise typer.Exit(code=1)

    shas = result.get("artifact_shas", [])
    console.print(f"[green]generated {len(shas)} image(s)[/] (model={result.get('model_id')})")
    from lab.diffusion.artifacts import ArtifactStore

    store = ArtifactStore()
    first_path: _Path | None = None
    for sha in shas:
        path = store.path_for(sha, "image", "png")
        if first_path is None:
            first_path = path
        console.print(f"  {sha[:16]}…  {path}")

    if out_path is not None and first_path is not None and first_path.exists():
        import shutil as _shutil

        _shutil.copyfile(first_path, out_path)
        console.print(f"[green]copied first artifact →[/] {out_path}")


def _parse_result(stdout: str) -> dict[str, Any] | None:
    """Parse the worker's ``RESULT:`` stdout line into the result dict."""
    for line in reversed(stdout.splitlines()):
        if line.startswith("RESULT:"):
            try:
                parsed: dict[str, Any] = _json.loads(line[len("RESULT:") :])
            except _json.JSONDecodeError:
                return None
            return parsed
    return None


@diffusion_app.command("refine")
def diffusion_refine(
    prompt: str = typer.Argument(..., help="Target description to iterate toward."),
    model: str | None = typer.Option(
        None, "--model", "-m", help="Registry model id (default: agent-selectable pool)."
    ),
    budget: int = typer.Option(3, "--budget", help="Max generate→critique iterations (2-4)."),
    threshold: float = typer.Option(
        0.8, "--threshold", help="Stop once the gate (critic) score reaches this."
    ),
    intent: str = typer.Option(
        "internal", "--intent", help="internal | commercial (license gate)."
    ),
    gpu_wait_sec: float = typer.Option(
        600.0, "--gpu-wait-sec", help="Max seconds to wait for the shared GPU (yielding tenant)."
    ),
) -> None:
    """Run the generate→VLM-critique→regenerate loop (EXP-D2, plan §2.2).

    Drives ``lab.diffusion.refine.refine`` with a **worker-subprocess** generate
    fn (each iteration renders through ``python -m lab.diffusion.worker`` in
    ``.venv-diffusion``, process-per-job) and the default local Qwen2.5-VL critic
    over the lab LiteLLM proxy. Prints the per-iteration scores and the best
    artifact.
    """
    from lab.diffusion.artifacts import ArtifactStore
    from lab.diffusion.refine import GeneratedImage
    from lab.diffusion.refine import refine as run_refine
    from lab.diffusion.request import GenerationRequest, Intent, Modality

    worker_py = _DIFFUSION_VENV / "bin" / "python"
    if not worker_py.exists():
        console.print(
            f"[red].venv-diffusion not found at {worker_py}[/] — run "
            "scripts/diffusion_venv_bootstrap.sh first."
        )
        raise typer.Exit(code=3)

    store = ArtifactStore()
    env = _worker_env()

    def _generate(p: str, seed: int | None) -> GeneratedImage:
        request = GenerationRequest(
            modality=Modality.IMAGE,
            prompt=p,
            seeds=[seed] if seed is not None else [],
            model_id=model,
            intent=Intent(intent),
        )
        cmd = [
            str(worker_py),
            "-m",
            "lab.diffusion.worker",
            "--request-json",
            request.model_dump_json(),
            "--gpu-wait-sec",
            str(gpu_wait_sec),
        ]
        proc = _subprocess.run(cmd, capture_output=True, text=True, env=env, check=False)
        result = _parse_result(proc.stdout)
        if result is None or result.get("status") != "succeeded":
            err = (result or {}).get("error") or (proc.stderr or "").strip()[-500:]
            raise RuntimeError(f"refine generate failed: {err}")
        shas = result.get("artifact_shas") or []
        if not shas:
            raise RuntimeError("refine generate produced no artifact")
        sha = shas[0]
        return GeneratedImage(sha=sha, image_path=store.path_for(sha, "image", "png"), seed=seed)

    console.print(
        f"[dim]refining (budget={budget}, threshold={threshold}, {_DIFFUSION_VENV.name})…[/]"
    )
    try:
        result = run_refine(prompt, _generate, budget=budget, score_threshold=threshold)
    except Exception as exc:
        console.print(f"[red]refine failed:[/] {exc}")
        raise typer.Exit(code=1) from exc

    for step in result.steps:
        console.print(
            f"  iter {step.iteration}: score={step.gate_score:.3f}  sha={step.image.sha[:16]}…"
        )
    best = result.best
    console.print(
        f"[green]best[/] sha={best.image.sha[:16]}…  score={best.gate_score:.3f}  "
        f"stop={result.stop_reason.value}  ({result.iterations} iter)"
    )
    console.print(f"  {store.path_for(best.image.sha, 'image', 'png')}")


jobs_app = typer.Typer(help="Inspect + approve/deny generation jobs (incl. cloud broker).")
diffusion_app.add_typer(jobs_app, name="jobs")


@jobs_app.command("list")
def jobs_list(
    limit: int = typer.Option(50, "--limit", help="Max rows."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON."),
) -> None:
    """List recent cloud generation jobs with their approval state + cost (ADR-076)."""
    from lab.diffusion.backends.cloud import CloudBroker, CloudBrokerError

    try:
        handles = CloudBroker().list_pending(limit=limit)
    except CloudBrokerError as exc:
        console.print(f"[red]jobs list failed:[/] {exc}")
        raise typer.Exit(code=2) from exc

    if as_json:
        console.print_json(
            _json.dumps(
                [
                    {
                        "id": h.job_id,
                        "status": h.status,
                        "backend": h.backend,
                        "provider": h.provider,
                        "cost_usd": h.cost_usd,
                    }
                    for h in handles
                ]
            )
        )
        return
    table = Table("id", "status", "backend", "provider", "cost_usd")
    for h in handles:
        status = (
            "[yellow]pending_approval[/]"
            if h.status == "pending_approval"
            else ("[red]denied[/]" if h.status == "denied" else h.status)
        )
        table.add_row(str(h.job_id), status, h.backend, h.provider, f"${h.cost_usd:.2f}")
    console.print(table)
    console.print(f"[dim]{len(handles)} cloud job(s)[/]")


@jobs_app.command("approve")
def jobs_approve(job_id: int = typer.Argument(..., help="gen_jobs id to approve.")) -> None:
    """Approve a pending cloud job (pending_approval → queued, cloud-manual)."""
    from lab.diffusion.backends.cloud import CloudBroker, CloudBrokerError

    try:
        handle = CloudBroker().approve(job_id)
    except CloudBrokerError as exc:
        console.print(f"[red]approve failed:[/] {exc}")
        raise typer.Exit(code=2) from exc
    console.print(f"[green]approved[/] job {handle.job_id} → {handle.status} ({handle.backend})")
    if handle.note:
        console.print(f"[dim]{handle.note}[/]")


@jobs_app.command("deny")
def jobs_deny(job_id: int = typer.Argument(..., help="gen_jobs id to deny.")) -> None:
    """Deny a pending cloud job (pending_approval → denied, no spend)."""
    from lab.diffusion.backends.cloud import CloudBroker, CloudBrokerError

    try:
        handle = CloudBroker().deny(job_id)
    except CloudBrokerError as exc:
        console.print(f"[red]deny failed:[/] {exc}")
        raise typer.Exit(code=2) from exc
    console.print(f"[yellow]denied[/] job {handle.job_id} → {handle.status}")


__all__ = ["diffusion_app"]
