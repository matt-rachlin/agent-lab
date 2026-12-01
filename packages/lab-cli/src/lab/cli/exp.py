"""`lab exp` — experiment plans: pre-registration, list, show."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.table import Table

from lab.cli._common import console
from lab.core.experiment import (
    get_experiment,
    list_experiments,
    register_plan,
    validate_plan,
)

exp_app = typer.Typer(help="Experiment plans: pre-registration, list, show")


@exp_app.command("validate")
def exp_validate(plan: Path = typer.Argument(..., exists=True, readable=True)) -> None:
    """Check whether a plan is ready for `lab exp register` without committing it."""
    v = validate_plan(plan)
    table = Table("Field", "Value")
    table.add_row("slug", v.slug)
    table.add_row("title", v.title)
    table.add_row("plan_path", str(v.plan_path))
    table.add_row("git_sha", v.git_sha or "[red](uncommitted)[/]")
    table.add_row("git_dirty", "[red]yes[/]" if v.git_dirty else "no")
    table.add_row(
        "missing_sections",
        "[red]" + ", ".join(v.missing_sections) + "[/]" if v.missing_sections else "(none)",
    )
    if v.numeric_checks_enforced:
        issues = v.numeric_issues
        table.add_row(
            "numeric_checks",
            "[red]" + "; ".join(issues) + "[/]" if issues else "[green]pass[/]",
        )
    else:
        table.add_row("numeric_checks", "(grandfathered)")
    table.add_row("ready", "[green]yes[/]" if v.ok else "[red]no[/]")
    console.print(table)
    if not v.ok:
        raise typer.Exit(code=1)


@exp_app.command("register")
def exp_register(
    plan: Path = typer.Argument(..., exists=True, readable=True),
    hypothesis: str = typer.Option("", "--hypothesis", help="One-line hypothesis to store"),
    allow_dirty: bool = typer.Option(False, "--allow-dirty", help="Permit uncommitted plan files"),
    note: str = typer.Option("", "--note", help="Retroactive-registration reason, if any"),
    slug: str = typer.Option(
        "",
        "--slug",
        help=(
            "Override the slug used as the DB key. Use when the EXP doc id (e.g. 'EXP-016c') "
            "differs from the sweep config's experiment.slug (e.g. 'CONSTRAINT-GATE-001-C'). "
            "--enforce-pre-registration checks the sweep slug, so the two must match."
        ),
    ),
) -> None:
    """Pre-register an experiment plan (records slug + git SHA + timestamp).

    By default the slug is derived from the plan's H1 heading or filename.
    Pass --slug to key the registration under a different slug — typically
    the sweep config's experiment.slug so that --enforce-pre-registration
    can find the record.
    """
    try:
        v = register_plan(
            plan,
            hypothesis=hypothesis or None,
            allow_dirty=allow_dirty,
            note=note or None,
            slug_override=slug or None,
        )
    except ValueError as exc:
        console.print(f"[red]registration failed[/]: {exc}")
        raise typer.Exit(code=1) from exc
    sha_short = v.git_sha[:12] if v.git_sha else "?"
    console.print(f"[green]registered[/] {v.slug} at {sha_short}… from {v.plan_path}")
    console.print("commit to seal pre-registration.")


@exp_app.command("list")
def exp_list() -> None:
    """List all experiments in the lab DB."""
    rows = list_experiments()
    if not rows:
        console.print("(no experiments yet)")
        return
    table = Table("Slug", "Status", "Pre-reg", "Runs", "Plan path")
    for r in rows:
        sha = r.get("plan_git_sha")
        pre = f"[green]{str(sha)[:8]}[/]" if sha else "[red]no[/]"
        table.add_row(
            str(r["slug"]),
            str(r.get("status") or ""),
            pre,
            str(r.get("n_runs") or 0),
            str(r.get("plan_path") or ""),
        )
    console.print(table)


@exp_app.command("show")
def exp_show(slug: str = typer.Argument(..., help="Experiment slug")) -> None:
    """Show one experiment's full record."""
    row = get_experiment(slug)
    if not row:
        console.print(f"[red]not found[/]: {slug}")
        raise typer.Exit(code=1)
    table = Table("Field", "Value")
    for k, v in row.items():
        table.add_row(k, str(v) if v is not None else "")
    console.print(table)


# --------------------------------------------------------------------------- #
# watchdog — the "7-day rule that actually fires" (audit P3)
# --------------------------------------------------------------------------- #
def _exp_docs_dir() -> Path:
    from lab.core.settings import get_settings

    return get_settings().code_root / "docs" / "exp"


def _parse_frontmatter(text: str) -> dict[str, object]:
    import yaml

    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    try:
        data = yaml.safe_load(text[3:end])
    except yaml.YAMLError:
        return {}
    return data if isinstance(data, dict) else {}


def _days_since(value: object) -> int | None:
    """Days between an ISO date (str or date) in the frontmatter and today."""
    import datetime as _dt

    if value is None:
        return None
    if isinstance(value, _dt.date):
        d = value
    else:
        try:
            d = _dt.date.fromisoformat(str(value)[:10])
        except ValueError:
            return None
    return (_dt.date.today() - d).days


def _scan_watchdog(stale_days: int) -> list[tuple[str, str, str]]:
    """Return (severity, slug, detail) findings across all EXP docs.

    Detectors:
      - STALE_PLANNED: status=planned and untouched > stale_days.
      - STATUS_DRIFT: status=active and untouched > stale_days (likely a
        concluded thread whose frontmatter was never closed).
      - FINISHED_UNANALYZED: status=complete but no analysis/<slug>/ dir.
      - PAST_DECISION_DATE: a decision_due / resurrect_by / decision_by date has
        passed.
    A doc opts out of a flag by setting `watchdog_ack:` in its frontmatter to a
    non-empty reason (ack-with-reason snooze).
    """
    import re

    from lab.core.settings import get_settings

    root = get_settings().code_root
    docs = _exp_docs_dir()
    analysis_root = root / "analysis"

    # Set of EXP numbers that at least one finding references (experiment_slug),
    # normalised to the bare "EXP-NNN" number so lettered variants (EXP-065a→h)
    # count as analysed when a finding cites the base EXP-065.
    def _exp_num(s: str) -> str:
        m = re.match(r"(?i)(exp-\d+)", s.strip())
        return m.group(1).upper() if m else s.strip().upper()

    analysed_nums: set[str] = set()
    findings_dir = root / "docs" / "findings"
    if findings_dir.exists():
        for fmd in findings_dir.glob("F-*.md"):
            ffm = _parse_frontmatter(fmd.read_text(encoding="utf-8"))
            ref = ffm.get("experiment_slug")
            if ref:
                analysed_nums.add(_exp_num(str(ref)))

    findings: list[tuple[str, str, str]] = []
    for md in sorted(docs.glob("EXP-*.md")):
        fm = _parse_frontmatter(md.read_text(encoding="utf-8"))
        if not fm:
            continue
        slug = str(fm.get("doc_id") or md.stem)
        num = _exp_num(slug)
        status = str(fm.get("status") or "").lower()
        if str(fm.get("watchdog_ack") or "").strip():
            continue
        age = _days_since(fm.get("last_updated"))
        if status == "planned" and age is not None and age > stale_days:
            findings.append(("STALE_PLANNED", slug, f"planned, untouched {age}d"))
        if status == "active" and age is not None and age > stale_days:
            findings.append(
                ("STATUS_DRIFT", slug, f"active, untouched {age}d — close or continue?")
            )
        if status == "complete":
            has_analysis = any(
                (analysis_root / c).exists() for c in (slug, slug.upper(), num, num.lower())
            )
            if not has_analysis and num not in analysed_nums:
                findings.append(
                    (
                        "FINISHED_UNANALYZED",
                        slug,
                        "status=complete, no analysis/ dir and no finding cites it",
                    )
                )
        for key in ("decision_due", "resurrect_by", "decision_by", "kill_or_resurrect_by"):
            dd = _days_since(fm.get(key))
            if dd is not None and dd >= 0:
                findings.append(("PAST_DECISION_DATE", slug, f"{key} passed {dd}d ago"))
    return findings


def _watchdog_notify(findings: list[tuple[str, str, str]]) -> None:
    """Best-effort ntfy summary (same token+topic path as the sentinel)."""
    import os
    import urllib.error
    import urllib.request

    counts: dict[str, int] = {}
    for sev, _slug, _detail in findings:
        counts[sev] = counts.get(sev, 0) + 1
    if findings:
        body = "\n".join(f"{n}x {sev}" for sev, n in sorted(counts.items()))
        title = f"lab watchdog: {len(findings)} EXP finding(s)"
        tags = "eyes"
    else:
        body = "no stalled / drifted / unanalyzed / past-due EXP docs"
        title = "lab watchdog: clean"
        tags = "white_check_mark"
    url = os.environ.get("NTFY_URL", "http://127.0.0.1:8090").rstrip("/")
    topic = os.environ.get("NTFY_TOPIC", "lab-alerts")
    token = os.environ.get("NTFY_TOKEN", "")
    headers = {"Title": title, "Priority": "default", "Tags": tags}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    import contextlib

    req = urllib.request.Request(  # noqa: S310  # fixed loopback ntfy URL
        f"{url}/{topic}", data=body.encode("utf-8"), headers=headers, method="POST"
    )
    with contextlib.suppress(urllib.error.URLError, OSError):
        urllib.request.urlopen(req, timeout=10).close()  # noqa: S310


@exp_app.command("watchdog")
def exp_watchdog(
    stale_days: int = typer.Option(
        21,
        "--stale-days",
        help="Planned/active docs untouched longer than this (days) are flagged. Default 21 = the audit's >3-week bar.",
    ),
    report: bool = typer.Option(
        False, "--report", help="Print all findings; exit 0 even if any (for cron)."
    ),
    notify: bool = typer.Option(
        False, "--notify", help="Also push a summary to ntfy (uses NTFY_URL/TOPIC/TOKEN env)."
    ),
) -> None:
    """Surface stalled pre-regs, drifted statuses, unanalyzed finished sweeps, and
    past-due decisions — the standing 'watchdog' rule the index only had as prose.

    Exits non-zero when findings exist (unless --report), so it can gate.
    """
    findings = _scan_watchdog(stale_days)
    if notify:
        _watchdog_notify(findings)
    if not findings:
        console.print(
            "[green]watchdog: clean[/] — no stalled / drifted / unanalyzed / past-due EXP docs."
        )
        return
    order = {
        "PAST_DECISION_DATE": 0,
        "FINISHED_UNANALYZED": 1,
        "STALE_PLANNED": 2,
        "STATUS_DRIFT": 3,
    }
    findings.sort(key=lambda f: (order.get(f[0], 9), f[1]))
    table = Table("Severity", "EXP", "Detail")
    for sev, slug, detail in findings:
        color = {"PAST_DECISION_DATE": "red", "FINISHED_UNANALYZED": "yellow"}.get(sev, "cyan")
        table.add_row(f"[{color}]{sev}[/]", slug, detail)
    console.print(table)
    console.print(
        f"\n{len(findings)} finding(s). Snooze one by adding `watchdog_ack: <reason>` to its "
        "frontmatter, or resolve it (kill/park-with-date/analyze)."
    )
    if not report:
        raise typer.Exit(code=1)
