"""``council`` CLI (typer) — consult / models / log / outcome / db / tui (R7).

Output contract for ``consult`` (R9): the answer goes to **stdout**, the
consultation id to **stderr** (so a caller can capture the answer while a
human sees the id for later ``council outcome``). ``--json`` emits a
structured object on stdout instead, but the default path holds the
stdout/stderr split.
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import typer
import yaml
from rich.console import Console
from rich.table import Table

from lab.council import engine
from lab.council.ledger import queries
from lab.council.ledger.migrate import migrate as run_migrate
from lab.council.registry import (
    Mode,
    Registry,
    RegistryError,
    ResolveFilters,
    default_registry_path,
    load_registry,
)

app = typer.Typer(
    add_completion=False,
    help="council — route sub-tasks to the right model via LiteLLM, with a durable ledger.",
    no_args_is_help=True,
)
db_app = typer.Typer(add_completion=False, help="Ledger migrations.")
app.add_typer(db_app, name="db")

_err = Console(stderr=True)
_out = Console()


def _load_registry_or_die() -> Registry:
    try:
        return load_registry(default_registry_path())
    except RegistryError as exc:
        _err.print(f"[red]registry error:[/red] {exc}")
        raise typer.Exit(2) from exc


def _litellm_config_path() -> Path | None:
    """Locate ``conf/serving/litellm-config.yaml`` by walking up from here."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "conf" / "serving" / "litellm-config.yaml"
        if candidate.exists():
            return candidate
    return None


def _litellm_model_names() -> set[str]:
    path = _litellm_config_path()
    if path is None:
        return set()
    data = yaml.safe_load(path.read_text()) or {}
    names: set[str] = set()
    for row in data.get("model_list", []) or []:
        name = row.get("model_name")
        if name:
            names.add(str(name))
    return names


# --------------------------------------------------------------------------
# consult
# --------------------------------------------------------------------------


@app.command()
def consult(
    task: str | None = typer.Argument(None, help="The task/prompt (or use --file/--stdin)."),
    tag: str = typer.Option(..., "--tag", help="Routing domain (e.g. orchestration, bulk-code)."),
    mode: str = typer.Option("advise", "--mode", help="advise|critique|panel|delegate."),
    file: Path | None = typer.Option(None, "--file", "-f", help="Read the task from a file."),
    stdin: bool = typer.Option(False, "--stdin", help="Read the task from stdin."),
    model: str | None = typer.Option(None, "--model", help="Override the registry pick (card id)."),
    max_tokens: int = typer.Option(4096, "--max-tokens", help="Per-call max tokens."),
    panel_n: int = typer.Option(engine.DEFAULT_PANEL_N, "-n", help="Panel size (panel mode)."),
    synthesizer: str | None = typer.Option(
        None, "--synthesizer", help="Override the panel synthesizer card id."
    ),
    max_cost: float | None = typer.Option(None, "--max-cost", help="Max cost_per_mtok_out filter."),
    min_context: int | None = typer.Option(
        None, "--min-context", help="Min context_window filter."
    ),
    session_id: str | None = typer.Option(None, "--session-id", help="Correlation session id."),
    parent_id: str | None = typer.Option(None, "--parent-id", help="Spawning agent/consult id."),
    as_json: bool = typer.Option(False, "--json", help="Emit a structured JSON object on stdout."),
) -> None:
    """Route a consult to the right model(s) and return the answer (R8-R14)."""
    if mode not in ("advise", "critique", "panel", "delegate"):
        _err.print(f"[red]invalid --mode {mode!r}[/red] (advise|critique|panel|delegate)")
        raise typer.Exit(2)
    resolved_task = _resolve_task(task, file, stdin)
    reg = _load_registry_or_die()
    if synthesizer:
        if reg.by_id(synthesizer) is None:
            _err.print(f"[red]--synthesizer {synthesizer!r} is not a registered card[/red]")
            raise typer.Exit(2)
        reg = reg.model_copy(update={"panel_synthesizer": synthesizer})
    filters = ResolveFilters(max_cost_per_mtok_out=max_cost, min_context=min_context)
    try:
        result = engine.consult(
            mode=cast_mode(mode),
            task=resolved_task,
            tag=tag,
            model_override=model,
            max_tokens=max_tokens,
            panel_n=panel_n,
            filters=filters,
            session_id=session_id,
            parent_id=parent_id,
            registry=reg,
        )
    except RegistryError as exc:
        _err.print(f"[red]resolve error:[/red] {exc}")
        raise typer.Exit(2) from exc

    if as_json:
        typer.echo(result.model_dump_json(indent=2))
    else:
        # answer -> stdout, id + diagnostics -> stderr (R9)
        sys.stdout.write(result.answer.rstrip("\n") + "\n")
        sys.stdout.flush()
        _err.print(f"[dim]consultation[/dim] {result.consultation_id}")
        _surface_member_diagnostics(result)
    if not result.ok:
        raise typer.Exit(1)


def _surface_member_diagnostics(result: engine.ConsultResult) -> None:
    """Show per-member failures verbatim (R17) and empty-content warnings.

    A failed member's underlying error text (e.g. LiteLLM's budget-exceeded
    body) must reach stderr, one line per member, not just "failed". A member
    that succeeded but returned empty/whitespace content gets a warning (the
    transport worked — exit stays 0 — but the human must see why stdout is
    blank; reasoning models can spend the whole cap on hidden reasoning).
    """
    for m in result.members:
        if not m.ok:
            err = (m.error or "unknown error")[:500]
            _err.print(f"[red]{m.model_id}:[/red] {err}")
        elif not m.text.strip():
            reason = f" finish_reason={m.finish_reason}" if m.finish_reason else ""
            _err.print(
                f"[yellow]warning:[/yellow] {m.model_id} returned empty content "
                f"(tokens_out={m.tokens_out or 0} hit max-tokens cap? reasoning models "
                f"may need a higher --max-tokens){reason}"
            )


def cast_mode(mode: str) -> Mode:
    # narrowed after the membership check in `consult`
    return mode  # type: ignore[return-value]


def _resolve_task(task: str | None, file: Path | None, stdin: bool) -> str:
    if stdin:
        return sys.stdin.read()
    if file is not None:
        return file.read_text()
    if task is not None:
        return task
    _err.print("[red]no task given[/red] (pass an argument, --file, or --stdin)")
    raise typer.Exit(2)


# --------------------------------------------------------------------------
# models
# --------------------------------------------------------------------------


@app.command()
def models(
    tag: str | None = typer.Option(None, "--tag", help="Filter by routing tag."),
    provider: str | None = typer.Option(None, "--provider", help="Filter by provider."),
    validate: bool = typer.Option(False, "--validate", help="Run schema + route cross-checks."),
) -> None:
    """Render the registry, or validate it (R11)."""
    reg = _load_registry_or_die()

    if validate:
        _validate_registry(reg)
        return

    cards = reg.cards
    if tag is not None:
        cards = [c for c in cards if tag in c.routing_tags]
    if provider is not None:
        cards = [c for c in cards if c.provider == provider]

    table = Table(title="council registry")
    table.add_column("id")
    table.add_column("provider")
    table.add_column("route")
    table.add_column("tags")
    table.add_column("$out/Mtok", justify="right")
    table.add_column("ctx", justify="right")
    table.add_column("latency")
    table.add_column("flags")
    for c in cards:
        flags = []
        if c.baseline:
            flags.append("baseline")
        if c.status == "retired":
            flags.append("retired")
        if c.cost_is_estimate:
            flags.append("est")
        table.add_row(
            c.id,
            c.provider,
            c.litellm_route or "-",
            ",".join(c.routing_tags),
            f"{c.cost_per_mtok_out:.2f}" if c.cost_per_mtok_out is not None else "-",
            str(c.context_window) if c.context_window else "-",
            c.latency_class or "-",
            " ".join(flags),
        )
    _out.print(table)


def _validate_registry(reg: Registry) -> None:
    """R1/R3 schema+evidence already passed at load; cross-check routes."""
    known = _litellm_model_names()
    problems: list[str] = []
    for c in reg.cards:
        if c.baseline:
            continue
        if not c.litellm_route:
            problems.append(f"{c.id}: non-baseline card has no litellm_route")
            continue
        if known and c.litellm_route not in known:
            problems.append(
                f"{c.id}: litellm_route {c.litellm_route!r} not found in litellm-config.yaml"
            )
    if not known:
        _err.print(
            "[yellow]warning:[/yellow] litellm-config.yaml not found; skipped route cross-check"
        )
    if problems:
        for p in problems:
            _err.print(f"[red]invalid:[/red] {p}")
        raise typer.Exit(1)
    _out.print(f"[green]OK[/green] {len(reg.cards)} cards valid; routes resolve in litellm-config")


# --------------------------------------------------------------------------
# log
# --------------------------------------------------------------------------


@app.command(name="log")
def log_cmd(
    since: int | None = typer.Option(None, "--since", help="Only consults from the last N days."),
    tag: str | None = typer.Option(None, "--tag", help="Filter by routing tag."),
    unmarked: bool = typer.Option(False, "--unmarked", help="Only consults with no outcome yet."),
    limit: int = typer.Option(50, "--limit", help="Max rows."),
) -> None:
    """Recent consultations newest-first from the ledger (R12)."""
    since_dt = datetime.now(UTC) - timedelta(days=since) if since is not None else None
    try:
        rows = queries.recent_consultations(
            since=since_dt, tag=tag, unmarked_only=unmarked, limit=limit
        )
    except Exception as exc:
        _err.print(f"[red]ledger error:[/red] {exc}")
        raise typer.Exit(2) from exc

    table = Table(title="council log")
    table.add_column("id")
    table.add_column("when")
    table.add_column("mode")
    table.add_column("tag")
    table.add_column("models")
    table.add_column("tok in/out", justify="right")
    table.add_column("cost", justify="right")
    table.add_column("ms", justify="right")
    table.add_column("outcome")
    for r in rows:
        outcome = "-" if not r.outcome_marked else ("changed" if r.changed else "unchanged")
        table.add_row(
            str(r.id),
            r.created_at.strftime("%m-%d %H:%M"),
            r.mode,
            r.tag or "-",
            ",".join(r.model_ids),
            f"{r.tokens_in or 0}/{r.tokens_out or 0}",
            f"{r.cost_usd:.4f}" if r.cost_usd is not None else "-",
            str(r.latency_ms or "-"),
            outcome,
        )
    _out.print(table)


# --------------------------------------------------------------------------
# outcome
# --------------------------------------------------------------------------


@app.command()
def outcome(
    consultation_id: str = typer.Argument(..., help="The consultation id (from consult stderr)."),
    changed: bool = typer.Option(False, "--changed", help="The consult changed the outcome."),
    unchanged: bool = typer.Option(False, "--unchanged", help="The consult did not change it."),
    note: str | None = typer.Option(None, "--note", help="Optional note."),
) -> None:
    """Record whether a consultation changed the caller's plan/output (R13)."""
    if changed == unchanged:
        _err.print("[red]pass exactly one of --changed / --unchanged[/red]")
        raise typer.Exit(2)
    try:
        cid = uuid.UUID(consultation_id)
    except ValueError as exc:
        _err.print(f"[red]not a valid consultation id:[/red] {consultation_id}")
        raise typer.Exit(2) from exc
    try:
        if queries.get_consultation(cid) is None:
            _err.print(f"[red]no such consultation:[/red] {cid}")
            raise typer.Exit(1)
        queries.mark_outcome(consultation_id=cid, changed=changed, note=note)
    except typer.Exit:
        raise
    except Exception as exc:
        _err.print(f"[red]ledger error:[/red] {exc}")
        raise typer.Exit(2) from exc
    _out.print(f"[green]recorded[/green] {cid} changed={changed}")


# --------------------------------------------------------------------------
# db
# --------------------------------------------------------------------------


@db_app.command("migrate")
def db_migrate() -> None:
    """Apply pending ledger migrations idempotently (R24)."""
    try:
        applied = run_migrate()
    except Exception as exc:
        _err.print(f"[red]migration error:[/red] {exc}")
        raise typer.Exit(2) from exc
    if applied:
        _out.print(f"[green]applied[/green] migrations: {applied}")
    else:
        _out.print("[green]up to date[/green] (no pending migrations)")


# --------------------------------------------------------------------------
# exec (external executor)
# --------------------------------------------------------------------------


@app.command(name="exec")
def exec_cmd(
    task: str = typer.Argument(
        ..., help='The self-contained task, or the literal "reap" to sweep orphans.'
    ),
    card: str = typer.Option(
        None, "--card", help="Registry card id (must be active, w/ ollama_tag)."
    ),
    workspace: Path = typer.Option(
        None, "--workspace", help="Sandbox jail: writes confined here (created if absent)."
    ),
    allow_network: bool = typer.Option(False, "--allow-network", help="Grant network egress."),
    secret: list[str] = typer.Option(
        None, "--secret", help="Grant a declared secret by name (repeatable)."
    ),
    timeout: int = typer.Option(1800, "--timeout", help="Wall-clock timeout seconds."),
    older_than: int = typer.Option(
        1800, "--older-than", help="(reap) Sweep runs stuck pending/running longer than N seconds."
    ),
) -> None:
    """Run a task on the headless Claude Code executor (R41-R43).

    ``council exec "<task>" --card <id> --workspace DIR`` runs the task and
    prints the artifacts list on stdout, the run id + status on stderr.
    ``council exec reap [--older-than N]`` finalizes orphaned runs (amendment 3).
    """
    if task == "reap":
        _exec_reap(older_than)
        return
    if not card:
        _err.print("[red]--card is required[/red]")
        raise typer.Exit(2)
    if workspace is None:
        _err.print("[red]--workspace is required[/red]")
        raise typer.Exit(2)

    from lab.council.executor.claude_code import ClaudeCodeExecutor
    from lab.council.executor.contract import Constraints

    constraints = Constraints(
        workspace=workspace,
        allowed_secrets=list(secret or []),
        allow_network=allow_network,
        timeout_s=timeout,
        model_card=card,
    )
    try:
        result = ClaudeCodeExecutor().invoke(task, constraints)
    except RegistryError as exc:
        _err.print(f"[red]executor error:[/red] {exc}")
        raise typer.Exit(2) from exc

    color = "green" if result.ok else "red"
    _err.print(
        f"[dim]executor run[/dim] {result.run_id} "
        f"[{color}]{result.status}[/{color}]" + (f" — {result.reason}" if result.reason else "")
    )
    for art in result.artifacts:
        sys.stdout.write(f"{art.path}\t{art.sha256}\t{art.bytes}\n")
    sys.stdout.flush()
    if not result.ok:
        raise typer.Exit(1)


def _exec_reap(older_than: int) -> None:
    """Finalize orphaned executor rows (pending/running past timeout) to
    ``timeout`` (amendment 3)."""
    from lab.council.ledger import queries as q

    try:
        reaped = q.reap_orphan_executor_runs(older_than_s=older_than)
    except Exception as exc:
        _err.print(f"[red]reap error:[/red] {exc}")
        raise typer.Exit(2) from exc
    if reaped:
        _out.print(f"[green]reaped[/green] {len(reaped)} orphaned run(s): {reaped}")
    else:
        _out.print("[green]nothing to reap[/green]")


# --------------------------------------------------------------------------
# collector
# --------------------------------------------------------------------------


@app.command()
def collector() -> None:
    """Persist ``agent.*`` (and any) bus events into ``council.events`` (R29).

    A foreground sidecar subscribing to ``council:events`` and writing the
    durable history the TUI's orchestration tree reads. Idempotent on
    ``event_id`` (R26); the TUI embeds the same loop, so running both is
    harmless. Ctrl-C / SIGTERM exits cleanly.
    """
    from lab.council.collector import run_collector

    _err.print("[dim]council collector[/dim] — subscribing to council:events (Ctrl-C to stop)")
    run_collector(on_status=lambda m: _err.print(f"[dim]{m}[/dim]"))


# --------------------------------------------------------------------------
# tui
# --------------------------------------------------------------------------

# Derived from this module's location (audit P3.1: no hardcoded /data/lab
# paths). lab.council is an editable/workspace install, so __file__ lives at
# <repo>/packages/lab-council/src/lab/council/cli.py — parents[5] is the repo.
_TUI_BIN = (
    Path(__file__).resolve().parents[5] / "apps" / "council" / ".venv" / "bin" / "council-tui"
)


@app.command(
    context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
)
def tui(ctx: typer.Context) -> None:
    """Launch the observability TUI (``apps/council``, R35-R38)."""
    if _TUI_BIN.exists():
        # Hand off to the TUI's own venv entry point (fixed, trusted path).
        os.execv(str(_TUI_BIN), [str(_TUI_BIN), *ctx.args])  # noqa: S606
    _err.print(
        "[yellow]council tui[/yellow] is not installed.\n"
        "Install its venv first:\n"
        "  [cyan]cd /data/lab/code/apps/council && uv sync[/cyan]"
    )
    raise typer.Exit(1)


def main() -> Any:
    return app()


if __name__ == "__main__":
    main()
