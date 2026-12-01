"""``crew`` CLI — manage the coordination fabric from the shell.

Read verbs (``list``/``claims``/``inbox``/``gpu``/``doctor``) need no session
identity; self verbs (``whoami``/``status``/``claim``/``release``/``msg``) resolve
this session via ``$CLAUDE_CODE_SESSION_ID`` and error out cleanly if run outside
a Claude Code session. Heavy imports are deferred into commands so ``crew --help``
stays fast.
"""

from __future__ import annotations

import contextlib
import os
from pathlib import Path
from typing import Any

import typer
from lab.crew import protocol as P
from lab.crew.identity import SelfIdentity, resolve_self
from rich.console import Console
from rich.table import Table

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="crew — durable cross-session coordination (registry / claims / inbox). Replaces nexus.",
)
db_app = typer.Typer(add_completion=False, help="Schema management.")
app.add_typer(db_app, name="db")

_out = Console()
_err = Console(stderr=True)


def _self_or_die() -> SelfIdentity:
    ident = resolve_self()
    if ident is None:
        _err.print(
            "[red]crew: cannot identify this session[/red] "
            "(no $CLAUDE_CODE_SESSION_ID; set $CREW_SELF_NAME to act as a named peer)."
        )
        raise typer.Exit(2)
    return ident


def _self_name() -> str:
    """Best-effort actor label for audit rows (read verbs must not need identity)."""
    import os

    ident = resolve_self()
    if ident is not None:
        return ident.name
    return os.environ.get("CREW_SELF_NAME") or os.environ.get("USER") or "unknown"


def _age(ts: Any) -> str:
    from datetime import UTC, datetime

    secs = (datetime.now(UTC) - ts).total_seconds()
    if secs < 60:
        return f"{int(secs)}s"
    if secs < 3600:
        return f"{int(secs // 60)}m"
    if secs < 86400:
        return f"{int(secs // 3600)}h"
    return f"{int(secs // 86400)}d"


# ── roster ───────────────────────────────────────────────────────────────────
@app.command(name="list")
def list_cmd(
    all_: bool = typer.Option(False, "--all", "-a", help="Include gone sessions."),
) -> None:
    """Show the crew roster (who is here)."""
    from lab.crew import store

    try:
        sessions = store.list_sessions(include_gone=all_)
    except Exception as exc:
        _err.print(f"[red]crew: registry unavailable:[/red] {exc}")
        raise typer.Exit(1) from exc
    if not sessions:
        _out.print("[dim](no sessions registered)[/dim]")
        return
    table = Table(title="crew")
    for col in ("name", "role", "status", "branch", "gpu", "activity", "seen"):
        table.add_column(col)
    for s in sessions:
        style = {
            P.STATUS_BUSY: "yellow",
            P.STATUS_IDLE: "green",
            P.STATUS_WAITING: "magenta",
            P.STATUS_GONE: "dim",
        }.get(s.status)
        status_cell = f"[{style}]{s.status}[/{style}]" if style else s.status
        table.add_row(
            s.name,
            s.role or "-",
            status_cell,
            s.branch or "-",
            "●" if s.gpu_holder else "",
            (s.activity or "-")[:48],
            _age(s.last_seen),
        )
    _out.print(table)


@app.command()
def whoami() -> None:
    """Print this session's crew identity."""
    ident = _self_or_die()
    _out.print(f"[bold]{ident.name}[/bold]  ({ident.role})  {ident.session_id}")
    _out.print(f"  cwd={ident.cwd}")
    _out.print(f"  worktree={ident.worktree or '-'}  branch={ident.branch or '-'}")


@app.command()
def register(
    activity: str = typer.Option(None, "--activity", "-m", help="One-line what-I'm-doing."),
) -> None:
    """Register/refresh this session (normally the SessionStart hook does this)."""
    from lab.crew import registry

    ident = _self_or_die()
    registry.register(ident, status=P.STATUS_BUSY, activity=activity)
    _out.print(f"[green]registered[/green] as [bold]{ident.name}[/bold]")


@app.command()
def status(new_status: str = typer.Argument(..., help="busy|idle|waiting-input")) -> None:
    """Set this session's status."""
    from lab.crew import registry

    ident = _self_or_die()
    registry.set_status(ident.session_id, new_status)
    _out.print(f"[green]status[/green] {ident.name} → {new_status}")


@app.command()
def rename(new_name: str = typer.Argument(..., help="New display name.")) -> None:
    """Rename this session (also updates the crew roster)."""
    from lab.crew import registry
    from lab.crew.store import NameTaken

    ident = _self_or_die()
    try:
        registry.rename(ident.session_id, new_name)
    except NameTaken:
        _err.print(
            f"[red]name taken:[/red] another session is already called {new_name!r}. "
            "Crew names are unique — pick another (see `crew list`)."
        )
        raise typer.Exit(2) from None
    _out.print(
        f"[green]renamed[/green] {ident.name} → {new_name} "
        f"(set $CREW_SELF_NAME={new_name} to persist across restarts)"
    )


# ── claims ───────────────────────────────────────────────────────────────────
@app.command()
def claim(
    resource: str = typer.Argument(..., help="Path, glob, EXP id, or resource name."),
    mode: str = typer.Option("write", "--mode", help="write|read."),
    kind: str = typer.Option("path", "--kind", help="path|exp|gpu|resource."),
    note: str = typer.Option(None, "--note", help="Optional note."),
    block: bool = typer.Option(False, "--block", help="Exit non-zero if it collides."),
) -> None:
    """Claim intent to write a resource; surfaces overlapping claims."""
    from lab.crew import claims as claims_mod

    ident = _self_or_die()
    claim_id, collisions = claims_mod.claim(ident, resource, kind=kind, mode=mode, note=note)
    if collisions:
        owners = ", ".join(sorted({c.owner_name or c.session_id for c in collisions}))
        _err.print(f"[yellow]⚠ collision[/yellow] {resource} is also claimed by: {owners}")
        for c in collisions:
            _err.print(f"    [dim]{c.owner_name or c.session_id}: {c.resource} ({c.mode})[/dim]")
        if block:
            raise typer.Exit(1)
    else:
        _out.print(f"[green]claimed[/green] {resource} [dim](#{claim_id})[/dim]")


@app.command()
def claims(
    auto: bool = typer.Option(False, "--auto", "-a", help="Include auto-claims recorded on write."),
) -> None:
    """List active claims across the crew (deliberate claims by default).

    Auto-claims are hidden unless asked for: every Edit records one, so showing
    them by default would bury the handful of claims a human actually declared
    under a live edit log.
    """
    from lab.crew import store

    rows = store.active_claims(include_auto=auto)
    if not rows:
        hint = "" if auto else " [dim](--auto to include write-recorded claims)[/dim]"
        _out.print(f"[dim](no active claims)[/dim]{hint}")
        return
    table = Table(title="crew claims")
    for col in ("resource", "owner", "mode", "kind", "age", "note"):
        table.add_column(col)
    for c in rows:
        table.add_row(
            c.resource,
            c.owner_name or c.session_id[:8],
            c.mode,
            c.kind,
            _age(c.created_at),
            (c.note or "-")[:32],
        )
    _out.print(table)


@app.command()
def release(
    resource: str = typer.Argument(None, help="Resource to release (default: all mine)."),
) -> None:
    """Release this session's claim(s)."""
    from lab.crew import claims as claims_mod

    ident = _self_or_die()
    n = claims_mod.release(ident, resource)
    _out.print(f"[green]released[/green] {n} claim(s)")


# ── inbox ────────────────────────────────────────────────────────────────────
@app.command()
def msg(
    target: str = typer.Argument(..., help="Session name, role, or 'all'."),
    body: list[str] = typer.Argument(..., help="Message text."),
) -> None:
    """Send a durable message (delivered on the target's next start if offline)."""
    from lab.crew import inbox, store

    ident = resolve_self()
    result = inbox.send(ident, target, " ".join(body))
    dest = "all" if result.broadcast else (result.to_name or f"role:{result.to_role}")
    live = f" (nudged {', '.join(result.nudged)})" if result.nudged else ""
    _out.print(f"[green]sent[/green] → {dest} [dim]#{result.message_id}[/dim]{live}")
    # A name that has NEVER existed is a typo, not an offline peer — and the two
    # are indistinguishable from the receipt above (the message just sits
    # undeliverable forever). Roles/broadcast are free-form by design, so only
    # warn on a name-target we have never seen. The message is still stored: it
    # may be for a peer that has not registered yet.
    if result.to_name and not result.broadcast:
        with contextlib.suppress(Exception):
            if store.get_session(result.to_name) is None:
                _err.print(
                    f"[yellow]warning:[/yellow] no session named {result.to_name!r} has ever "
                    "registered — typo? The message is stored and will deliver if that name "
                    "appears (see `crew list --all`)."
                )


@app.command()
def broadcast(body: list[str] = typer.Argument(..., help="Message text.")) -> None:
    """Broadcast a message to every session."""
    from lab.crew import inbox

    ident = resolve_self()
    result = inbox.send(ident, "all", " ".join(body))
    _out.print(f"[green]broadcast[/green] [dim]#{result.message_id}[/dim]")


def inbox_cmd(
    all_: bool = typer.Option(False, "--all", "-a", help="Include already-read messages."),
    keep: bool = typer.Option(False, "--keep", help="Do not mark shown messages read."),
) -> None:
    """Show messages addressed to this session."""
    from lab.crew import inbox

    ident = _self_or_die()
    msgs = inbox.fetch(ident, unread_only=not all_)
    if not msgs:
        _out.print("[dim](inbox empty)[/dim]")
        return
    for m in msgs:
        who = m.from_name or "?"
        scope = "broadcast" if m.broadcast else (f"@{m.to_role}" if m.to_role else "direct")
        _out.print(f"[cyan]{who}[/cyan] [dim]{_age(m.created_at)} ago · {scope}[/dim]\n  {m.body}")
    if not keep:
        inbox.mark_read(ident, msgs)
        with contextlib.suppress(Exception):
            from lab.crew.bus import Bus

            Bus().clear_unread(ident.session_id)


app.command(name="inbox")(inbox_cmd)


@app.command()
def nudge(
    name: str = typer.Argument(..., help="Target session name."),
    body: list[str] = typer.Argument(..., help="Prompt text to inject."),
) -> None:
    """Inject a prompt into a live session's tmux pane (best-effort)."""
    from lab.crew import nudge as nudge_mod
    from lab.crew import store

    s = store.get_session(name)
    if s is None or not s.tmux_session:
        _err.print(f"[yellow]crew:[/yellow] {name} has no live tmux address; use `crew msg`.")
        raise typer.Exit(1)
    ok = nudge_mod.nudge(s.tmux_session, " ".join(body))
    _out.print("[green]nudged[/green]" if ok else "[red]nudge failed[/red]")


# ── infra surfaces ───────────────────────────────────────────────────────────
@app.command()
def gpu() -> None:
    """Show the current GPU lease holder (from lab.core.gpu_lease)."""
    try:
        from lab.core import gpu_lease

        lease = gpu_lease.current_lease()
    except Exception as exc:
        _err.print(f"[dim]gpu lease unavailable: {exc}[/dim]")
        raise typer.Exit(1) from exc
    if not lease:
        _out.print("[green]GPU free[/green] (no lease held)")
    else:
        _out.print(f"[yellow]GPU leased[/yellow] by {lease}")


@app.command()
def doctor() -> None:
    """Substrate health: Postgres (durable) + Valkey (live) + reaper timer."""
    import subprocess

    from lab.crew import store
    from lab.crew.bus import Bus

    # Postgres = source of truth.
    try:
        store.list_sessions()
        pg = "[green]up[/green]"
    except Exception as exc:
        pg = f"[red]DOWN[/red] ({str(exc)[:60]})"
    # Valkey = optional live layer.
    valkey = "[green]up[/green]" if Bus().enabled else "[yellow]down (degraded, not fatal)[/yellow]"
    # Reaper timer.
    try:
        active = subprocess.run(
            ["systemctl", "--user", "is-active", "crew-reaper.timer"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        ).stdout.strip()
        reaper = "[green]active[/green]" if active == "active" else f"[yellow]{active}[/yellow]"
    except Exception:
        reaper = "[dim]unknown[/dim]"
    _out.print(
        f"crew doctor:\n  Postgres (source of truth): {pg}\n"
        f"  Valkey (live notify):       {valkey}\n"
        f"  reaper timer:               {reaper}"
    )


@app.command()
def reap() -> None:
    """Sweep dead sessions (normally the crew-reaper timer does this)."""
    from lab.crew import reaper as reaper_mod

    reaped = reaper_mod.reap()
    _out.print(
        f"[green]reaped[/green] {len(reaped)}: {', '.join(reaped)}"
        if reaped
        else "[green]nothing to reap[/green]"
    )


@app.command()
def evict(name: str = typer.Argument(..., help="Session name to force-remove.")) -> None:
    """Force-mark another session gone and release its claims."""
    from lab.crew import registry, store

    s = store.get_session(name)
    if s is None:
        _err.print(f"[red]no such session:[/red] {name}")
        raise typer.Exit(1)
    registry.leave(s.session_id, reason="evicted", detail={"by": _self_name()})
    _out.print(f"[green]evicted[/green] {name} [dim]({s.session_id[:8]})[/dim]")


# ── db ───────────────────────────────────────────────────────────────────────
@db_app.command("migrate")
def db_migrate() -> None:
    """Apply the crew schema idempotently (create-if-not-exists)."""
    from lab.crew import store

    try:
        store.ensure_schema()
    except Exception as exc:
        _err.print(f"[red]schema error:[/red] {exc}")
        raise typer.Exit(1) from exc
    _out.print("[green]crew schema ready[/green]")


# ── tui ──────────────────────────────────────────────────────────────────────
_TUI_BIN = Path(__file__).resolve().parents[5] / "apps" / "crew" / ".venv" / "bin" / "crew-tui"


@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def tui(ctx: typer.Context) -> None:
    """Launch the crew management TUI (apps/crew)."""
    if _TUI_BIN.exists():
        os.execv(str(_TUI_BIN), [str(_TUI_BIN), *ctx.args])  # noqa: S606
    _err.print(
        "[yellow]crew tui[/yellow] is not installed.\n"
        "  [cyan]cd /data/lab/code/apps/crew && uv sync[/cyan]"
    )
    raise typer.Exit(1)


def main() -> Any:
    return app()


if __name__ == "__main__":
    main()
