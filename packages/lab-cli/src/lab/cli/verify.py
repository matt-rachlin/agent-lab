"""`lab verify` — ADR-008 adversarial-verifier CLI (Codex EXPANSIONS).

Surfaces the X-2 minimum-refutation battery from `lab.platform.verifier`:

* ``lab verify coverage <run_id>`` — read-only. Reads the coverage a candidate
  has genuinely accumulated (distinct seeds / prompt variants / anchor models)
  and shows the verdict the *generic* DB-backed runner would produce, WITHOUT
  recording any trust transition. Use this to see how far a candidate is from
  certifiable before spending GPU on the effect-stability battery.
* ``lab verify run <run_id>`` — runs ``verify_candidate`` with the generic
  live runner and RECORDS the resulting transition (``verified`` only if the
  battery holds, else ``verification_attempted``). The generic runner never
  certifies on its own (effect-stability defaults to unproven); a real
  ``verified`` requires a finding-specific driver injected in code. This
  subcommand therefore records an honest ``verification_attempted`` for any
  candidate lacking that driver — which is exactly the audit trail we want.
"""

from __future__ import annotations

import typer

from lab.cli._common import console

verify_app = typer.Typer(help="ADR-008 adversarial verifier: refutation battery + verdict")


@verify_app.command("coverage")
def verify_coverage(run_id: str = typer.Argument(..., help="Candidate run_id.")) -> None:
    """Show accumulated battery coverage + the verdict, without recording anything."""
    from lab.platform.verifier import (
        BatteryConfig,
        _live_battery_runner,
        read_battery_coverage,
        verdict,
    )

    cfg = BatteryConfig()
    seeds, variants, anchors = read_battery_coverage(run_id)
    if seeds == 0 and variants == 0 and not anchors:
        console.print(f"[yellow]No coverage found for run_id={run_id}[/] (unknown or no cells).")
        raise typer.Exit(0)

    br = _live_battery_runner(run_id, cfg)
    v = verdict(br, cfg)
    console.print(f"[bold]Battery coverage for[/] {run_id}")
    console.print(
        f"  seeds: {seeds}/{cfg.min_seeds}   "
        f"prompt variants: {variants}/{cfg.min_prompt_variants}   "
        f"anchor classes: {len(anchors)}/{cfg.min_classes}"
    )
    if anchors:
        console.print(
            "  anchors/class: "
            + ", ".join(f"{k}={n}/{cfg.min_anchors_per_class}" for k, n in anchors.items())
        )
    colour = {"holds": "green", "artefact-suspected": "yellow", "inconclusive": "yellow"}.get(
        v.outcome, "white"
    )
    console.print(f"  verdict (generic runner): [{colour}]{v.outcome}[/] — {'; '.join(v.reasons)}")
    console.print(
        "[dim]Note: the generic runner leaves effect-stability unproven, so it can only reach "
        "'inconclusive'/'artefact-suspected'. Certifying 'verified' needs a finding-specific "
        "driver (verify_candidate(battery_runner=...)).[/]"
    )


@verify_app.command("run")
def verify_run(
    run_id: str = typer.Argument(..., help="Candidate run_id."),
    actor: str = typer.Option("system:verifier", "--actor", help="Actor recorded on the edge."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the write confirmation."),
) -> None:
    """Run the battery and RECORD the resulting trust transition (a write)."""
    from lab.platform.verifier import verify_candidate

    if not yes:
        console.print(
            f"[yellow]This records a trust transition for {run_id}[/] "
            "(→ verified if the battery holds, else verification_attempted)."
        )
        if not typer.confirm("Proceed?"):
            raise typer.Exit(1)
    v = verify_candidate(run_id, actor=actor)
    to_level = "verified" if v.outcome == "holds" else "verification_attempted"
    colour = "green" if v.outcome == "holds" else "yellow"
    console.print(
        f"Recorded [{colour}]{to_level}[/] for {run_id}: "
        f"verdict={v.outcome} — {'; '.join(v.reasons)}"
    )
