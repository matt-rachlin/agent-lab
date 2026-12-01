"""`lab models` — model library management."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.table import Table

from lab.cli._common import console

# ---------------------------------------------------------------------------
# models
# ---------------------------------------------------------------------------

models_app = typer.Typer(help="Model library management")


@models_app.command("sync")
def models_sync(
    no_cloud: bool = typer.Option(
        False, "--no-cloud", help="Skip the curated cloud catalog; only sync local Ollama tags."
    ),
) -> None:
    """Refresh `lab.models` from `ollama list` (no pulls)."""
    from lab.models.register import sync_models

    summary = sync_models(include_cloud=not no_cloud)
    console.print(
        f"[green]synced[/] {summary['total']} model(s) "
        f"({summary['local']} local, {summary['cloud']} cloud)"
    )


@models_app.command("show")
def models_show(
    litellm_id: str = typer.Argument(..., help="The canonical litellm_id, e.g. qwen3-30b-a3b-moe"),
) -> None:
    """Show a single model registry row.

    Phase 19a: added so each new model is queryable via
    `lab models show <litellm_id>` per the phase plan.
    """
    import psycopg

    from lab.core.settings import get_settings

    sql = """
    SELECT model_id, publisher, name, variant, quant, backend, litellm_id,
           source_url, ollama_tag, vram_gb, context_max, output_max,
           license, capabilities, notes, pulled_at, retired_at,
           mlflow_model_uri
    FROM models
    WHERE litellm_id = %s
    """
    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(sql, (litellm_id,))
        row = cur.fetchone()
        if row is None:
            console.print(f"[red]no models row for litellm_id={litellm_id!r}[/]")
            raise typer.Exit(code=2)
        cols = [d[0] for d in (cur.description or [])]
    table = Table("Field", "Value", show_lines=False)
    for k, v in zip(cols, row, strict=True):
        if v is None:
            disp = "[dim]—[/]"
        elif isinstance(v, list):
            disp = ", ".join(map(str, v)) if v else "[dim](empty)[/]"
        else:
            disp = str(v)
        table.add_row(k, disp)
    console.print(table)


@models_app.command("check-revisions")
def models_check_revisions() -> None:
    """Audit conf/models/hf_revisions.yaml: TODO pins -> exit 1.

    P3.5 (2026-06-15 audit). Offline-safe: does NOT hit the HF API.
    Lists each entry's pinned revision (or TODO sentinel) and exits 1
    when any entry is still TODO so CI surfaces the backfill gap.
    """

    import yaml

    # packages/lab-cli/src/lab/cli.py -> parents[4] is the repo root.
    pins_path = Path(__file__).resolve().parents[4] / "conf" / "models" / "hf_revisions.yaml"
    if not pins_path.exists():
        console.print(f"[red]missing pin file: {pins_path}[/]")
        raise typer.Exit(code=2)
    data = yaml.safe_load(pins_path.read_text(encoding="utf-8")) or {}

    table = Table("kind", "repo_id", "revision", "status")
    todo_count = 0
    total = 0
    for kind in ("datasets", "models"):
        for repo_id, entry in sorted((data.get(kind) or {}).items()):
            total += 1
            rev = (entry or {}).get("revision") or ""
            if rev.startswith("TODO"):
                todo_count += 1
                table.add_row(kind, repo_id, rev, "[yellow]TODO (warn)[/]")
            else:
                short = rev[:8] + "..." if len(rev) > 8 else rev
                table.add_row(
                    kind,
                    repo_id,
                    short,
                    f"would call HfApi.repo_info({repo_id!r}, revision={rev!r})",
                )
    console.print(table)
    console.print(f"[bold]{total}[/] entries, [yellow]{todo_count}[/] TODO")
    if todo_count:
        raise typer.Exit(code=1)
