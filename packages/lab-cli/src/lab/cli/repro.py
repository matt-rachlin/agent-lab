"""``lab repro`` — reconstruct the environment that produced a run/finding.

Reads the provenance ExpRun stamped into a run's ``result.json`` (Wave-4 capstone of the
certify-lab-ops program) and emits + verifies the reproduction recipe: the git sha to
check out, the uv.lock the deps came from, and whether the tree was clean (a dirty run is
not reproducible from a sha). The git sha pins the tracked model ``revision=`` pins and
each suite's ``source_artifact_sha256``, so sha + lock is a complete reproduction key.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import typer

from lab.cli._common import console

repro_app = typer.Typer(help="Reconstruct + verify the environment behind a run or finding.")

_REPO_ROOT = Path(__file__).resolve().parents[5]
_RUN_ROOTS = (
    Path("/data/lab/runs"),  # audit-P3.1-fallback: canonical lab run-root default
    _REPO_ROOT / "analysis",
    _REPO_ROOT / "store" / "runs",
)


def _find_result(target: str) -> Path | None:
    p = Path(target)
    if p.is_file():
        return p
    if p.is_dir():
        for n in ("result.json", "final.json"):
            if (p / n).is_file():
                return p / n
    slug = target.upper().replace("F-", "").strip()  # EXP-054 / 054 / a path fragment
    for root in _RUN_ROOTS:
        if not root.is_dir():
            continue
        for res in sorted(root.rglob("result.json")):
            try:
                doc = json.loads(res.read_text())
            except (OSError, ValueError):
                continue
            if slug in str(doc.get("exp_slug", "")).upper() or slug in str(res).upper():
                return res
    return None


def _git(*args: str) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            ["git", *args], cwd=_REPO_ROOT, capture_output=True, text=True, check=False
        )
    except FileNotFoundError:
        return 127, ""
    return proc.returncode, proc.stdout.strip()


@repro_app.callback(invoke_without_command=True)
def repro(
    target: str = typer.Argument(..., help="A run dir / result.json, or an EXP-NNN / F-NNN slug."),
    rerun: bool = typer.Option(
        False, help="Print the exact re-dispatch command (does not execute)."
    ),
) -> None:
    """Show + verify how to reproduce a run's environment."""
    res = _find_result(target)
    if res is None:
        console.print(
            f"[red]no result.json found for {target!r}[/] (searched {[str(r) for r in _RUN_ROOTS]})"
        )
        raise typer.Exit(2)
    doc = json.loads(res.read_text())
    prov = doc.get("provenance")
    if not isinstance(prov, dict):
        console.print(
            f"[yellow]{res} has no provenance[/] — this run predates Wave-4 stamping; "
            "not reproducible-from-a-sha."
        )
        raise typer.Exit(1)

    sha = str(prov.get("git_sha", ""))
    dirty = bool(prov.get("git_dirty"))
    lock = str(prov.get("env_lock_sha256", ""))
    console.print(f"[bold]run:[/] {res}")
    console.print(
        f"[bold]exp:[/] {doc.get('exp_slug', '?')}   captured: {prov.get('captured_at', '?')}"
    )
    console.print("\n[bold]reproduction recipe[/]")
    console.print(f"  1. git checkout {sha}")
    console.print(
        f"  2. provision the env matching uv.lock sha256 {lock[:12]}… "
        "(uv sync; heavy runtimes: scripts/provision-vision-venv.sh etc.)"
    )
    console.print(
        f"  3. re-dispatch the driver for {doc.get('exp_slug', 'the experiment')} at that sha"
    )

    console.print("\n[bold]verification[/]")
    rc, _ = _git("cat-file", "-e", f"{sha}^{{commit}}") if sha else (1, "")
    reachable = rc == 0
    console.print(
        f"  {'[green]✓[/]' if reachable else '[red]✗[/]'} git sha reachable in this clone: {sha[:12]}…"
    )
    cur_lock = ""
    lp = _REPO_ROOT / "uv.lock"
    if lp.is_file():
        cur_lock = hashlib.sha256(lp.read_bytes()).hexdigest()
    lock_match = cur_lock == lock and bool(lock)
    console.print(
        f"  {'[green]✓ current[/]' if lock_match else '[yellow]≠ drifted[/]'} "
        f"uv.lock matches ({cur_lock[:12]}… vs {lock[:12]}…)"
    )
    if dirty:
        console.print(
            "  [red]✗ the run's tree was DIRTY[/] — not exactly reproducible from the sha alone."
        )
    else:
        console.print("  [green]✓ the run's tree was clean[/] — sha + lock reconstruct it exactly.")

    ok = reachable and not dirty
    console.print(
        f"\n[bold]{'[green]REPRODUCIBLE' if ok else '[yellow]NOT fully reproducible'}[/][/] "
        f"(sha {'reachable' if reachable else 'MISSING'}, tree {'clean' if not dirty else 'DIRTY'})."
    )
    if rerun:
        console.print(
            f"\n[dim]re-dispatch (manual):[/] git checkout {sha} && uv sync && "
            f"~/scripts/lab-dispatch scripts/<driver for {doc.get('exp_slug', 'EXP')}>.py"
        )
    raise typer.Exit(0 if ok else 1)
