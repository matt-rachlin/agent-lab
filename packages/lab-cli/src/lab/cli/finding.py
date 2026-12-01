"""`lab finding` — registry mirror of docs/findings/."""

from __future__ import annotations

from pathlib import Path
from typing import get_args

import typer
from rich.table import Table

from lab.cli._common import console
from lab.core.finding import (
    TRUST_RUNGS,
    TrustLevel,
    backfill_trust,
    list_findings,
    new_finding,
)
from lab.core.finding import sync as sync_findings

# ---------------------------------------------------------------------------
# finding — registry mirror of docs/findings/
# ---------------------------------------------------------------------------

finding_app = typer.Typer(help="Findings: new, sync, list, promote")

# Trust-level color map for TTY output.
_TRUST_COLORS: dict[str, str] = {
    "unverified": "yellow",
    "verified": "green",
    "reliability_confirmed": "bright_green",
    "deployable": "cyan",
    "retracted": "red",
}


@finding_app.command("new")
def finding_new(
    slug: str = typer.Argument(..., help="F-NNN slug (e.g. F-042)"),
    claim: str = typer.Argument("<one-line claim>", help="Short claim text"),
    run: str = typer.Option(
        None, "--run", help="source run_id; must be a 'verified' run (ADR-008)"
    ),
) -> None:
    """Scaffold a new findings markdown file from the template."""
    try:
        path = new_finding(slug, claim, source_run_id=run)
    except (ValueError, FileExistsError) as exc:
        console.print(f"[red]{exc}")
        raise typer.Exit(code=1) from exc
    if run is None:
        console.print(
            "[yellow]warning:[/] no --run given; this finding is unlinked/exploratory "
            "and is not eligible for verified promotion (ADR-008)."
        )
    console.print(f"[green]created[/] {path}")


@finding_app.command("draft")
def finding_draft_cmd(
    slug: str = typer.Argument(..., help="Completed experiment slug (e.g. EXP-041)"),
    model: str = typer.Option("gemma4-12b", "--model", help="Drafter driver model"),
    out: Path | None = typer.Option(
        None, "--out", help="Override output path (default analysis/drafts/<slug>-draft.md)"
    ),
) -> None:
    """Draft an F-NNN finding for completed experiment `slug` (EXP-025).

    Runs the read-only ``lab.bodies.drafter`` body CONTAINERIZED (ADR-039)
    via the ``text-only-litellm-with-lab`` spec, strips any wrapping code
    fence, writes the draft to ``analysis/drafts/<slug>-draft.md``, and
    prints the path plus the frontmatter-validity check (the EXP-025 H4
    gate). Does NOT commit; the user reviews-and-merges.
    """
    from lab._container_invoke import ContainerInvokeError, run_body_in_container
    from lab._finding_frontmatter import check_frontmatter, strip_code_fences
    from lab.core.settings import get_settings

    try:
        raw = run_body_in_container(
            runner="scripts/run_finding_drafter.py",
            spec="conf/agents/text-only-litellm-with-lab.yaml",
            args=["--slug", slug, "--model", model],
            out_suffix=".md",
            label=f"lab finding draft: {slug}",
        )
    except ContainerInvokeError as exc:
        console.print(f"[red]drafter failed:[/] {exc}")
        raise typer.Exit(code=1) from exc

    draft_md = strip_code_fences(raw)
    if not draft_md.strip():
        console.print("[red]drafter produced an empty draft[/]")
        raise typer.Exit(code=1)

    dest = out or (Path(get_settings().code_root) / "analysis" / "drafts" / f"{slug}-draft.md")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(draft_md, encoding="utf-8")
    console.print(f"[green]wrote[/] {len(draft_md):,} bytes to [bold]{dest}[/]")

    check = check_frontmatter(draft_md)
    if check["ok"]:
        console.print("[green]frontmatter ok[/] (doc_id/title/kind/status present, kind=finding)")
    else:
        reason = check.get("reason")
        missing = check.get("missing") or []
        detail = reason if reason else f"missing/invalid: {', '.join(missing) or '(none)'}"
        if not check.get("kind_finding", True):
            detail += "; kind != finding"
        console.print(f"[yellow]frontmatter check FAILED[/]: {detail}")
        console.print("[dim]authoritative gate is `m docs lint` over the merged doc.[/]")


@finding_app.command("sync")
def finding_sync() -> None:
    """Walk docs/findings/ and upsert each F-NNN-*.md into the findings table."""
    synced, skipped = sync_findings()
    console.print(f"synced {synced} finding(s); skipped {skipped} unparseable file(s)")


@finding_app.command("list")
def finding_list() -> None:
    """List all findings in the lab DB with trust_level column."""
    rows = list_findings()
    if not rows:
        console.print("(no findings yet)")
        return
    tty = console.is_terminal
    table = Table("Slug", "Trust", "Confidence", "Source EXP", "Status", "Claim")
    for r in rows:
        trust = str(r.get("trust_level") or "unverified")
        if tty:
            color = _TRUST_COLORS.get(trust, "white")
            trust_cell = f"[{color}]{trust}[/{color}]"
        else:
            trust_cell = trust
        table.add_row(
            str(r["slug"]),
            trust_cell,
            str(r["confidence"]),
            str(r.get("source_exp_slug") or ""),
            str(r["status"]),
            str(r["claim"])[:70],
        )
    console.print(table)


@finding_app.command("promote")
def finding_promote(
    slug: str = typer.Argument(..., help="Finding slug, e.g. F-005"),
    level: str = typer.Argument(..., help="Target trust level"),
    force: bool = typer.Option(False, "--force", help="Allow skipping rungs (use with caution)"),
) -> None:
    """Promote a finding to the next trust level (ADR-008).

    Promotable ladder (TRUST_RUNGS): raw -> validity_passed ->
    reliability_confirmed -> verification_attempted -> verified -> finding.
    retracted is reachable from any rung (terminal). Legacy labels
    (unverified, deployable) are accepted for older docs.

    Refuses to skip rungs without --force. Requires depends_on evidence link
    in frontmatter for levels beyond unverified.
    """
    # Single source of truth: the accepted-value set is the TrustLevel Literal
    # (ADR-008 TRUST_RUNGS ladder + legacy labels + terminal 'retracted') — the
    # same set promote_finding() validates against. Deriving it here keeps the
    # CLI from drifting out of sync with the ladder (this list previously
    # hardcoded a stale unverified->verified->...->deployable vocabulary that
    # rejected the valid rung 'validity_passed').
    valid: set[str] = set(get_args(TrustLevel))
    if level not in valid:
        extra = sorted(valid - set(TRUST_RUNGS))
        console.print(
            f"[red]unknown level[/] {level!r}. "
            f"Promotable rungs (ADR-008): {' -> '.join(TRUST_RUNGS)}. "
            f"Also accepted: {', '.join(extra)}."
        )
        raise typer.Exit(code=2)
    target: TrustLevel = level  # type: ignore[assignment]
    try:
        # Resolve through the package namespace so ``patch("lab.cli.promote_finding")``
        # (the existing test seam) still intercepts this call after the CLI split.
        import lab.cli as _lab_cli

        path = _lab_cli.promote_finding(slug, target, force=force)
    except (ValueError, FileNotFoundError) as exc:
        console.print(f"[red]promote failed[/]: {exc}")
        raise typer.Exit(code=1) from exc
    console.print(f"[green]promoted[/] {slug} -> {level} in {path}")


@finding_app.command("backfill-trust")
def finding_backfill_trust() -> None:
    """Set trust_level: unverified on all finding docs that lack the field."""
    updated, already_set = backfill_trust()
    console.print(f"backfill complete: {updated} updated, {already_set} already had trust_level")
