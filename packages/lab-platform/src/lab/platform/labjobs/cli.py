"""``labjobs`` CLI — inspect and steer the durable job board (ADR-077 §CLI).

Typer, crew-CLI shape: ``no_args_is_help=True`` and heavy imports deferred into
each command so ``labjobs --help`` stays fast. Read verbs
(``list``/``show``/``doctor``) need only Postgres; ``wait`` subscribes to
``labjobs:events`` with a PG-poll fallback; steer verbs
(``clear``/``terminate``/``pause``/``resume``) publish control messages; ``submit``
registers a job without sourcing the bash lib (the dispatch / one-liner entry).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.table import Table

from lab.platform.labjobs import _protocol as P

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="labjobs — durable semantic job registry + board (ADR-077).",
)
_out = Console()
_err = Console(stderr=True)

_STATUS_STYLE = {
    P.STATUS_RUNNING: "yellow",
    P.STATUS_QUEUED: "cyan",
    P.STATUS_STARTING: "cyan",
    P.STATUS_PAUSED: "magenta",
    P.STATUS_DONE: "green",
    P.STATUS_FAILED: "bold red",
    P.STATUS_TERMINATED: "dim red",
}


def _age(ts: Any) -> str:
    if ts is None:
        return "-"
    from datetime import UTC, datetime

    secs = (datetime.now(UTC) - ts).total_seconds()
    if secs < 60:
        return f"{int(secs)}s"
    if secs < 3600:
        return f"{int(secs // 60)}m"
    if secs < 86400:
        return f"{int(secs // 3600)}h"
    return f"{int(secs // 86400)}d"


def _styled_status(status: str) -> str:
    style = _STATUS_STYLE.get(status)
    return f"[{style}]{status}[/{style}]" if style else status


# ── read verbs ────────────────────────────────────────────────────────────────
@app.command(name="list")
def list_cmd(
    all_: bool = typer.Option(False, "--all", "-a", help="Include cleared jobs too."),
    cleared: bool = typer.Option(False, "--cleared", help="Only cleared jobs."),
    kind: str = typer.Option(None, "--kind", help="Filter by kind."),
) -> None:
    """Show the job board (uncleared jobs by default)."""
    from lab.platform.labjobs import _store

    try:
        if all_:
            jobs = _store.list_jobs(cleared=False, kind=kind) + _store.list_jobs(
                cleared=True, kind=kind
            )
        else:
            jobs = _store.list_jobs(cleared=cleared, kind=kind)
    except Exception as exc:
        _err.print(f"[red]labjobs: registry unavailable:[/red] {exc}")
        raise typer.Exit(1) from exc
    if not jobs:
        _out.print("[dim](no jobs)[/dim]")
        return
    table = Table(title="labjobs")
    for col in ("id", "title", "kind", "issuer", "status", "progress", "age"):
        table.add_column(col)
    for j in jobs:
        table.add_row(
            j.job_id[-8:],
            j.title[:48],
            j.kind,
            (j.issuer or "-")[:18],
            _styled_status(j.status),
            _progress_cell(j),
            _age(j.created_at),
        )
    _out.print(table)


def _progress_cell(job: Any) -> str:
    bars = job.progress.get("bars") if isinstance(job.progress, dict) else None
    if not bars:
        return "-"
    parts = []
    for name, b in bars.items():
        total = max(1, int(b.get("total", 1)))
        cur = int(b.get("current", 0))
        parts.append(f"{name} {int(100 * cur / total)}%")
    return ", ".join(parts)


@app.command()
def show(job_id: str = typer.Argument(..., help="Job id (full or last-8 suffix).")) -> None:
    """Show a single job's full card + recent events."""
    from lab.platform.labjobs import _store

    job = _resolve(_store, job_id)
    if job is None:
        _err.print(f"[red]no such job:[/red] {job_id}")
        raise typer.Exit(1)
    _out.print(f"[bold]{job.title}[/bold]  [dim]{job.job_id}[/dim]")
    _out.print(
        f"  kind={job.kind}  status={_styled_status(job.status)}  issuer={job.issuer or '-'}"
    )
    if job.description:
        _out.print(f"  {job.description}")
    if job.links:
        _out.print(f"  links: {json.dumps(job.links, default=str)}")
    if job.resources:
        _out.print(f"  resources: {json.dumps(job.resources, default=str)}")
    _out.print(f"  created={_age(job.created_at)} ago  hb={_age(job.last_hb)} ago")
    if job.error:
        _out.print(f"  [red]error:[/red] {job.error[:400]}")
    for ev in reversed(_store.events_for(job.job_id, limit=12)):
        _out.print(f"  [dim]{ev.ts:%H:%M:%S}[/dim] {ev.type} {json.dumps(ev.payload, default=str)}")


def _resolve(store: Any, job_id: str) -> Any:
    job = store.get_job(job_id)
    if job is not None:
        return job
    for j in store.list_jobs(cleared=False) + store.list_jobs(cleared=True):
        if j.job_id.endswith(job_id):
            return j
    return None


@app.command()
def wait(
    job_id: str = typer.Argument(..., help="Job id to wait on."),
    timeout: float = typer.Option(0.0, "--timeout", help="Max seconds (0 = forever)."),
) -> None:
    """Block until the job reaches a terminal state; one line per transition.

    Exit codes: 0 done, 1 failed, 2 terminated, 3 timeout. Monitor-friendly.
    """
    from lab.platform.labjobs import _store

    job = _resolve(_store, job_id)
    if job is None:
        _err.print(f"[red]no such job:[/red] {job_id}")
        raise typer.Exit(3)
    jid = job.job_id
    last = None
    deadline = time.monotonic() + timeout if timeout > 0 else None
    while True:
        job = _store.get_job(jid)
        if job is None:
            _err.print("[red]job vanished from registry[/red]")
            raise typer.Exit(3)
        if job.status != last:
            last = job.status
            _out.print(f"{jid[-8:]} → {job.status}")
        if job.status in P.TERMINAL_STATUSES:
            code = {P.STATUS_DONE: 0, P.STATUS_FAILED: 1, P.STATUS_TERMINATED: 2}[job.status]
            raise typer.Exit(code)
        if deadline is not None and time.monotonic() > deadline:
            _out.print(f"{jid[-8:]} → timeout")
            raise typer.Exit(3)
        time.sleep(1.0)


# ── steer verbs ───────────────────────────────────────────────────────────────
@app.command()
def clear(
    job_id: str = typer.Argument(None, help="Job id to clear."),
    done: bool = typer.Option(False, "--done", help="Clear all terminal jobs."),
    older_than: str = typer.Option(
        None, "--older-than", help="With --done: only jobs older than e.g. 7d, 12h."
    ),
    kind: str = typer.Option(None, "--kind", help="With --done: only jobs of this kind."),
    force: bool = typer.Option(
        False, "--force", help="Clear even a non-terminal job (un-tracks live work)."
    ),
) -> None:
    """Clear a job (or, with --done, all terminal jobs) off the board.

    Succeeded jobs clear themselves (ADR-077 amendment), so --done is now aimed
    at the failures and kills still sitting on the board awaiting reconciliation.
    """
    from lab.platform.labjobs import _store

    who = os.environ.get("CREW_SELF_NAME") or os.environ.get("USER") or "user"
    if done:
        secs = _parse_duration(older_than) if older_than else None
        n = _store.clear_done(older_than_seconds=secs, by=who, kind=kind)
        scope = f" of kind {kind}" if kind else ""
        _out.print(f"[green]cleared[/green] {n} terminal job(s){scope}")
        return
    if not job_id:
        _err.print("[red]labjobs clear:[/red] pass a job id or --done")
        raise typer.Exit(2)
    job = _resolve(_store, job_id)
    if job is None:
        _err.print(f"[red]no such job:[/red] {job_id}")
        raise typer.Exit(1)
    if job.status not in P.TERMINAL_STATUSES and not force:
        # Every daemon query filters `cleared_at IS NULL`, so clearing a live job
        # removes it from the board AND from stale_candidates and the
        # snapshotter: the work runs on, invisible and unreapable — exactly the
        # untracked heavy work ADR-077 §2/§6 exists to prevent. One typo'd id
        # should not silently un-track a running sweep.
        _err.print(
            f"[red]refusing:[/red] {job.job_id[-8:]} is [yellow]{job.status}[/yellow], not "
            "terminal — clearing it would un-track live work (invisible to the board "
            "and to the reaper).\n"
            f"  terminate it:  labjobs terminate {job.job_id}\n"
            f"  or force:      labjobs clear {job.job_id} --force"
        )
        raise typer.Exit(2)
    ok = _store.clear_job(job.job_id, who)
    _out.print("[green]cleared[/green]" if ok else "[yellow]already cleared[/yellow]")


def _parse_duration(text: str) -> int:
    text = text.strip().lower()
    mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    if text and text[-1] in mult:
        return int(float(text[:-1]) * mult[text[-1]])
    return int(float(text))


def _control(job_id: str, action: str) -> None:
    from lab.platform.labjobs import _store
    from lab.platform.labjobs._live import Live

    job = _resolve(_store, job_id)
    if job is None:
        _err.print(f"[red]no such job:[/red] {job_id}")
        raise typer.Exit(1)
    Live().publish(P.CHANNEL_CONTROL.format(job_id=job.job_id), {"action": action})
    _out.print(f"[green]{action}[/green] → {job.job_id[-8:]}")


@app.command()
def terminate(job_id: str = typer.Argument(..., help="Job id to terminate.")) -> None:
    """Signal a running job to terminate (JobTerminated in its main thread)."""
    _control(job_id, P.CTRL_TERMINATE)


@app.command()
def pause(job_id: str = typer.Argument(..., help="Job id to pause (cooperative).")) -> None:
    """Request a cooperative pause (honored at the job's next checkpoint)."""
    _control(job_id, P.CTRL_PAUSE)


@app.command()
def resume(job_id: str = typer.Argument(..., help="Job id to resume.")) -> None:
    """Resume a paused job."""
    _control(job_id, P.CTRL_RESUME)


@app.command()
def finish(
    job_id: str = typer.Argument(..., help="Job id to finish."),
    status: str = typer.Option(
        P.STATUS_DONE, "--status", help="Terminal status: done|failed|terminated."
    ),
    error: str = typer.Option(None, "--error", help="Error text (failed jobs)."),
) -> None:
    """Mark a job terminal (bash / external issuers — PG + live layer in one shot)."""
    from lab.platform.labjobs import _store
    from lab.platform.labjobs._live import Live

    if status not in P.TERMINAL_STATUSES:
        _err.print(f"[red]not a terminal status:[/red] {status}")
        raise typer.Exit(2)
    job = _resolve(_store, job_id)
    if job is None:
        _err.print(f"[red]no such job:[/red] {job_id}")
        raise typer.Exit(1)
    if job.status in P.TERMINAL_STATUSES:
        _out.print(f"[yellow]already terminal:[/yellow] {job.status}")
        return
    _store.set_status(job.job_id, status, error=error, mark_started=True)
    _store.append_event(job.job_id, P.EVT_JOB_UPDATE, {"status": status, "error": error})
    live = Live()
    v1_event = {
        P.STATUS_DONE: P.EVT_JOB_COMPLETE,
        P.STATUS_FAILED: P.EVT_JOB_FAIL,
        P.STATUS_TERMINATED: P.EVT_JOB_TERMINATE,
    }[status]
    payload: dict[str, Any] = {"type": v1_event, "job_id": job.job_id}
    if error:
        payload["error"] = error
    live.publish(P.CHANNEL_EVENTS, payload)
    live.publish(
        P.CHANNEL_EVENTS,
        {"type": P.EVT_JOB_UPDATE, "job_id": job.job_id, "status": status},
    )
    _out.print(f"[green]{status}[/green] → {job.job_id[-8:]}")


# ── submit (bash / dispatch entry) ────────────────────────────────────────────
@app.command()
def submit(
    title: str = typer.Option(..., "--title", help="What the board shows (≤80 chars)."),
    kind: str = typer.Option(
        "adhoc", "--kind", help="experiment|pipeline|agent-run|service|adhoc."
    ),
    description: str = typer.Option(
        None, "--description", "--descr", help="One-paragraph context."
    ),
    link: list[str] = typer.Option(None, "--link", help="k=v cross-link (repeatable)."),
    est: int = typer.Option(None, "--est", help="Initial ETA in seconds."),
    pueue_task: int = typer.Option(None, "--pueue-task", help="Link a pueue task id."),
    issuer: str = typer.Option(None, "--issuer", help="Override the resolved issuer."),
    callback_crew: str = typer.Option(None, "--callback-crew", help="crew-msg target on finish."),
    callback_ntfy: str = typer.Option(None, "--callback-ntfy", help="ntfy topic on finish."),
    job_id: str = typer.Option(None, "--job-id", help="Use this id (else a fresh ULID)."),
    running: bool = typer.Option(
        False, "--running", help="Register as already running (self-executing bash jobs)."
    ),
) -> None:
    """Register a queued job and print its id (dispatch / one-liner entry)."""
    from lab.platform.labjobs import _callbacks, _store

    links: dict[str, Any] = {}
    for kv in link or []:
        k, _, v = kv.partition("=")
        if k:
            links[k.strip()] = v.strip()
    if pueue_task is not None:
        links["pueue_task"] = pueue_task
    callbacks: list[Any] = []
    if callback_crew:
        callbacks.append(_callbacks.CrewMsg(callback_crew))
    if callback_ntfy:
        callbacks.append(_callbacks.Ntfy(callback_ntfy))
    try:
        specs = _callbacks.normalize(callbacks) if callbacks else None
    except ValueError as exc:
        _err.print(f"[red]bad callback:[/red] {exc}")
        raise typer.Exit(2) from exc
    if kind != "adhoc" and not (description or "").strip():
        # ADR-077 §2: a card that cannot say what the work is was v1's defect.
        _err.print(
            f"[red]labjobs submit:[/red] kind={kind!r} requires --description "
            "(ADR-077 §2) — one sentence on what this run does and why. "
            "Only --kind adhoc may omit it."
        )
        raise typer.Exit(2)
    resolved_issuer, session = _resolve_issuer(issuer)
    jid = job_id or P.new_job_id()
    try:
        _store.submit_job(
            job_id=jid,
            title=title,
            kind=kind,
            description=description,
            issuer=resolved_issuer,
            issuer_session=session,
            host=os.uname().nodename,
            status=P.STATUS_RUNNING if running else P.STATUS_QUEUED,
            links=links,
            est_seconds=est,
            callback=specs,
        )
        _store.append_event(jid, P.EVT_JOB_START, {"kind": kind, "title": title})
    except Exception as exc:
        _err.print(f"[red]labjobs submit failed:[/red] {exc}")
        raise typer.Exit(1) from exc
    _out.print(jid)


@app.command()
def link(
    job_id: str = typer.Argument(..., help="Job id to link."),
    pairs: list[str] = typer.Argument(..., help="k=v cross-links (e.g. pueue_task=341)."),
) -> None:
    """Merge k=v entries into a job's links jsonb (dispatch wires pueue_task this way)."""
    from lab.platform.labjobs import _store

    job = _resolve(_store, job_id)
    if job is None:
        _err.print(f"[red]no such job:[/red] {job_id}")
        raise typer.Exit(1)
    links: dict[str, Any] = {}
    for kv in pairs:
        k, _, v = kv.partition("=")
        if not k or not v:
            _err.print(f"[red]malformed link:[/red] {kv!r} (use k=v)")
            raise typer.Exit(2)
        links[k.strip()] = int(v) if v.isdigit() else v.strip()
    _store.set_links(job.job_id, links)
    _out.print(f"[green]linked[/green] {links} → {job.job_id[-8:]}")


@app.command()
def adopt(
    job_id: str = typer.Argument(None, help="Job id (default: $LABJOBS_JOB_ID)."),
) -> None:
    """Adopt a dispatch-pre-minted job: flip it to running and print its id.

    The bash-client equivalent of ``Job.adopt()`` — lab-dispatch registers the
    queued card and exports LABJOBS_JOB_ID; the executing script adopts instead
    of minting a second card (ADR-077 §6).
    """
    from lab.platform.labjobs import _store

    jid = job_id or os.environ.get("LABJOBS_JOB_ID") or os.environ.get("JOBS_STATUS_JOB_ID")
    if not jid:
        _err.print("[red]labjobs adopt:[/red] no job id (arg or $LABJOBS_JOB_ID)")
        raise typer.Exit(2)
    job = _resolve(_store, jid)
    if job is None:
        _err.print(f"[red]no such job:[/red] {jid}")
        raise typer.Exit(1)
    if job.status in (P.STATUS_QUEUED, P.STATUS_STARTING):
        _store.set_status(job.job_id, P.STATUS_RUNNING, mark_started=True)
        _store.append_event(job.job_id, P.EVT_JOB_UPDATE, {"status": P.STATUS_RUNNING})
        from lab.platform.labjobs._live import Live

        Live().publish(
            P.CHANNEL_EVENTS,
            {"type": P.EVT_JOB_UPDATE, "job_id": job.job_id, "status": P.STATUS_RUNNING},
        )
    _out.print(job.job_id)


def _resolve_issuer(explicit: str | None) -> tuple[str | None, str | None]:
    if explicit:
        return explicit, None
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if sid:
        return (os.environ.get("CREW_SELF_NAME") or f"session:{sid[:8]}"), sid
    unit = os.environ.get("LABJOBS_TIMER_UNIT")
    if unit:
        return f"timer:{unit}", None
    login = os.environ.get("USER") or os.environ.get("LOGNAME")
    return (f"user:{login}" if login else None), None


# ── doctor ────────────────────────────────────────────────────────────────────
@app.command()
def doctor() -> None:
    """Substrate health: Postgres + Valkey + labjobsd + pueue socket."""
    import subprocess

    from lab.platform.labjobs import _store
    from lab.platform.labjobs._live import Live

    try:
        _store.list_jobs(limit=1)
        pg = "[green]up[/green]"
    except Exception as exc:
        pg = f"[red]DOWN[/red] ({str(exc)[:60]})"
    valkey = (
        "[green]up[/green]" if Live().enabled else "[yellow]down (degraded, not fatal)[/yellow]"
    )
    try:
        active = subprocess.run(
            ["systemctl", "--user", "is-active", "labjobsd.service"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        ).stdout.strip()
        daemon = "[green]active[/green]" if active == "active" else f"[yellow]{active}[/yellow]"
    except Exception:
        daemon = "[dim]unknown[/dim]"
    pueue_sock = Path(f"/run/user/{os.getuid()}/pueue_m.socket")
    pueue = "[green]present[/green]" if pueue_sock.exists() else "[yellow]absent[/yellow]"
    _out.print(
        "labjobs doctor:\n"
        f"  Postgres (source of truth): {pg}\n"
        f"  Valkey (live layer):        {valkey}\n"
        f"  labjobsd:                   {daemon}\n"
        f"  pueue socket:               {pueue}"
    )


# ── tui ───────────────────────────────────────────────────────────────────────
def _tui_bin() -> Path:
    # Repo root via settings (env-overridable), not Path.parents arithmetic —
    # this file sits one package level deeper than the modules that pattern
    # was copied from (parents[5] here is packages/, an off-by-one that broke
    # `labjobs tui` on first live use).
    from lab.core.settings import get_settings

    return get_settings().code_root / "apps" / "labjobs" / ".venv" / "bin" / "labjobs-tui"


@app.command(context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def tui(ctx: typer.Context) -> None:
    """Launch the labjobs board TUI (apps/labjobs)."""
    bin_path = _tui_bin()
    if bin_path.exists():
        os.execv(str(bin_path), [str(bin_path), *ctx.args])  # noqa: S606
    _err.print(
        "[yellow]labjobs tui[/yellow] is not installed.\n"
        "  [cyan]cd /data/lab/code/apps/labjobs && uv sync[/cyan]"
    )
    raise typer.Exit(1)


def main() -> Any:
    return app()


if __name__ == "__main__":
    main()
