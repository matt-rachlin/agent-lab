"""``lab cert`` — list, run, and score the lab's certifiers.

The one surface over the certification registry (lab.platform.cert_registry): what is
certified, how each runs (ci / scheduled / paid), whether it is falsifiable, and its last
verdict. See docs/plans/plan-certify-lab-ops-2026-07-17.md.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import typer
from rich.table import Table

from lab.cli._common import console

cert_app = typer.Typer(help="Certify lab operations: list / run / score the lab certifiers.")

_SCOREBOARD = Path("analysis/certs/scoreboard.json")


def _registry() -> Any:
    from lab.platform import cert_registry

    return cert_registry


def _canonical_verdict(cert: Any) -> tuple[datetime, str] | None:
    """(timestamp, verdict) from the per-cert result file execute() writes, or None.

    Covers run= certs and any command= cert run through ``lab cert run`` — the uniform
    scoreboard source. run= certs had no other on-disk trace (that was the "never" gap).
    """
    path = _registry().CERT_RESULTS_DIR / f"{cert.name}.json"
    if not path.is_file():
        return None
    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    verdict = "PASS" if doc.get("passed") else ("FAIL" if doc.get("ran", True) else "NO-RUN")
    ran_at = doc.get("ran_at")
    try:
        ts = datetime.fromisoformat(ran_at) if ran_at else _mtime(path)
    except ValueError:
        ts = _mtime(path)
    return ts, verdict


def _artifact_verdict(cert: Any) -> tuple[datetime, str] | None:
    """(timestamp, verdict) from a command= cert's OWN artifact, or None.

    Catches a cert dispatched out-of-band (a scheduled GPU/paid matrix run driven
    straight through lab-dispatch, never touching execute()) — its driver writes the
    artifact but no canonical file, so without this the scoreboard would read "never".
    """
    art = getattr(cert, "artifact", None)
    if art is None or not Path(art).is_file():
        return None
    try:
        doc = json.loads(Path(art).read_text())
    except (OSError, ValueError):
        return None
    passed = doc.get(cert.artifact_pass_key) == cert.artifact_pass_value
    return _mtime(Path(art)), ("PASS" if passed else "FAIL")


def _mtime(p: Path) -> datetime:
    return datetime.fromtimestamp(p.stat().st_mtime, tz=UTC)


def _last_verdict(cert: Any) -> tuple[str, str]:
    """(verdict, age) — the FRESHEST of the canonical result file and the command-cert's
    own artifact, so both in-process runs and out-of-band dispatched runs are reflected.
    ('—','never') if the cert has never produced either."""
    candidates = [c for c in (_canonical_verdict(cert), _artifact_verdict(cert)) if c is not None]
    if not candidates:
        return "—", "never"
    ts, verdict = max(candidates, key=lambda c: c[0])
    age_h = (datetime.now(tz=UTC) - ts).total_seconds() / 3600
    return verdict, (f"{age_h:.0f}h ago" if age_h >= 1 else "<1h ago")


@cert_app.command("list")
def list_certs(
    cadence: str = typer.Option("", help="Filter by cadence: ci | scheduled | paid"),
    domain: str = typer.Option("", help="Filter by domain"),
) -> None:
    """List registered certifiers."""
    cr = _registry()
    certs = cr.iter_certs(cadence=cadence or None, domain=domain or None)
    table = Table(title=f"lab certifiers ({len(certs)})")
    for col in ("cadence", "domain", "name", "falsifiable", "summary"):
        table.add_column(col)
    for c in certs:
        table.add_row(
            c.cadence,
            c.domain,
            c.name,
            "✓" if c.falsifiable else "unproven",
            c.summary[:70],
        )
    console.print(table)


@cert_app.command("run")
def run_certs(
    name: str = typer.Argument("", help="Certifier name; empty runs a filtered set."),
    cadence: str = typer.Option("", help="Run all certs of this cadence (e.g. ci)."),
    domain: str = typer.Option("", help="Run all certs of this domain."),
    timeout: int = typer.Option(1800, help="Per-cert timeout (s)."),
) -> None:
    """Run one certifier, or a filtered set. Exits non-zero if any fails."""
    cr = _registry()
    if name:
        targets = [cr.get_cert(name)]
    else:
        targets = cr.iter_certs(cadence=cadence or None, domain=domain or None)
    if not targets:
        console.print("[yellow]no certs matched[/]")
        raise typer.Exit(0)
    failed = 0
    for cert in targets:
        result = cert.execute(timeout=timeout)
        if not result.ran:
            console.print(f"[yellow]○ {cert.name}: could not run — {result.error}[/]")
            failed += 1
        elif result.passed:
            console.print(f"[green]✓ {cert.name}: PASS[/]")
        else:
            console.print(
                f"[red]✗ {cert.name}: FAIL[/] {dict(result.checks) or result.error or ''}"
            )
            failed += 1
    raise typer.Exit(1 if failed else 0)


@cert_app.command("status")
def status(write: bool = typer.Option(True, help="Write analysis/certs/scoreboard.json")) -> None:
    """Show the cert scoreboard: each cert's last on-disk verdict + freshness (no re-run)."""
    cr = _registry()
    certs = cr.iter_certs()
    rows: list[dict[str, Any]] = []
    table = Table(title="cert scoreboard (last on-disk verdict)")
    for col in ("verdict", "age", "cadence", "domain", "name", "falsifiable"):
        table.add_column(col)
    for c in certs:
        verdict, age = _last_verdict(c)
        color = {"PASS": "green", "FAIL": "red"}.get(verdict, "yellow")
        table.add_row(
            f"[{color}]{verdict}[/]",
            age,
            c.cadence,
            c.domain,
            c.name,
            "✓" if c.falsifiable else "unproven",
        )
        rows.append(
            {
                "name": c.name,
                "domain": c.domain,
                "cadence": c.cadence,
                "verdict": verdict,
                "age": age,
                "falsifiable": c.falsifiable,
            }
        )
    console.print(table)
    unproven = [r["name"] for r in rows if not r["falsifiable"]]
    if unproven:
        console.print(f"[yellow]asserted-not-certified (no falsifiability proof): {unproven}[/]")
    if write:
        _SCOREBOARD.parent.mkdir(parents=True, exist_ok=True)
        _SCOREBOARD.write_text(
            json.dumps(
                {"generated": datetime.now(tz=UTC).isoformat(), "certs": rows},
                indent=2,
                sort_keys=True,
            )
        )
        console.print(f"wrote {_SCOREBOARD}")
