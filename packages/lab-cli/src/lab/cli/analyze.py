"""`lab analyze` — analyze sweep results."""

from __future__ import annotations

import sys
from pathlib import Path

import typer

from lab.analyze.report import make_report
from lab.cli._common import console
from lab.core.finding import (
    TRUST_RUNGS,
    TrustLevel,
)
from lab.observability.mlflow_client import post_json

# ---------------------------------------------------------------------------
# analyze
# ---------------------------------------------------------------------------

analyze_app = typer.Typer(help="Analyze sweep results")


@analyze_app.command("scoreboard")
def analyze_scoreboard(
    require_finding_trust: str | None = typer.Option(
        None,
        "--require-finding-trust",
        help=(
            "Stricter gate: only include entries whose associated finding doc is at or "
            "above this trust level. Valid values: verified, reliability_confirmed, "
            "deployable. Default: off (run trust_level='verified' is the only gate)."
        ),
    ),
) -> None:
    """Multi-axis scoreboard over verified results (ADR-009): capability/
    reliability/safety gate, safety veto, cost reported. Sparse until baselines.

    By default, gates on run trust_level='verified'. Pass --require-finding-trust
    to additionally gate on the finding-doc trust_level (a stricter requirement).
    """
    from lab.analyze.scoreboard import render_scoreboard

    finding_trust_level: TrustLevel | None = None
    if require_finding_trust is not None:
        valid_levels = set(TRUST_RUNGS) - {"unverified"}
        if require_finding_trust not in valid_levels:
            console.print(
                f"[red]invalid finding trust level[/] {require_finding_trust!r}. "
                f"Valid: {', '.join(sorted(valid_levels))}"
            )
            raise typer.Exit(code=2)
        finding_trust_level = require_finding_trust

    sys.stdout.write(render_scoreboard(require_finding_trust=finding_trust_level))


@analyze_app.command("report")
def analyze_report(
    experiment: str = typer.Argument(..., help="Experiment slug"),
    out: Path | None = typer.Option(None, "--out", help="Write to file instead of stdout"),
) -> None:
    """Generate a markdown report for an experiment's runs."""
    md = make_report(experiment)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8")
        console.print(f"wrote {len(md):,} bytes to [bold]{out}[/]")
    else:
        sys.stdout.write(md)


@analyze_app.command("attribute")
def analyze_attribute(
    experiment: str = typer.Argument(..., help="Experiment slug"),
) -> None:
    """Label composition-pipeline cells with the harness attribution verdict.

    For each cell in `experiment` that ran via the `composition_pipeline`
    scaffold, decide whether the failing stage was the researcher, the
    verifier, both, or unknown (ADR-014 §5, EXP-018 H4). Reads cached
    stage_outputs + eval_results from Postgres; updates composition_attribution
    in place. Skips cells that succeeded end-to-end (no failure to attribute).
    """
    from lab.analyze.attribution import label_pipeline_failures

    counts = label_pipeline_failures(experiment)
    console.print(f"composition_attribution verdicts for [bold]{experiment}[/]:")
    for k in ("researcher", "verifier", "both", "unknown", "skipped"):
        console.print(f"  {k:11s} {counts[k]}")


@analyze_app.command("spend-pull")
def analyze_spend_pull(
    actor: str = typer.Argument(..., help="actor name to attribute pulled spend to"),
    since: str = typer.Option(
        ...,
        "--since",
        help="ISO timestamp (e.g. 2026-06-17T00:00:00Z). All /spend/logs entries after this are pulled.",
    ),
    litellm_url: str = typer.Option(
        "http://localhost:4000", "--litellm-url", help="LiteLLM proxy base URL"
    ),
    key_file: Path | None = typer.Option(
        None, "--key-file", help="File containing LiteLLM master key"
    ),
) -> None:
    """Pull per-request spend from LiteLLM and mirror into actor_spend.

    D2 follow-up to the wave-5 wire-up (ADR-026). The runner-side
    ``record_spend`` call only fires when ``cost_usd > 0`` but cells
    today leave it None; this CLI pulls the ground-truth from
    LiteLLM's `/spend/logs` and upserts. Run after a sweep or as a
    periodic mirror.
    """
    from datetime import datetime

    from lab.platform.spend import pull_litellm_spend

    key: str | None = None
    if key_file is not None:
        key = key_file.read_text().strip()
    since_dt = datetime.fromisoformat(since.replace("Z", "+00:00"))
    summary = pull_litellm_spend(
        actor=actor, since=since_dt, litellm_url=litellm_url, litellm_key=key
    )
    console.print(f"spend-pull for [bold]{actor}[/]: {summary}")


@analyze_app.command("counterfactual")
def analyze_counterfactual(
    run_id: str = typer.Argument(..., help="experiment_runs.run_id to replay"),
    swap_stage: int = typer.Option(
        ...,
        "--swap-stage",
        help=(
            "0-indexed stage whose output gets replaced by --substitute. "
            "Use -1 to swap the cell's initial input."
        ),
    ),
    substitute: str = typer.Option(
        ...,
        "--substitute",
        help="Substitute output (str) — fed as input to stage swap_stage+1.",
    ),
    key_file: Path | None = typer.Option(
        None,
        "--key-file",
        help="LiteLLM master key file. Defaults to <services>/litellm-master-key.",
    ),
) -> None:
    """Replay a composition_pipeline run with one stage's output swapped.

    Reads the run from ``experiment_runs``, rebuilds the stage list via
    ``STAGE_REGISTRY``, re-executes everything after ``--swap-stage`` with
    ``--substitute`` as the upstream output, and upserts the flip outcome to
    ``composition_counterfactuals``.

    Methodology: CAR (arXiv:2606.08275), CausalFlow (arXiv:2605.25338),
    Reflect (arXiv:2606.09071). See docs/runbooks/counterfactual-replay-methodology.md.
    """
    from lab.analyze.counterfactual import (
        _load_litellm_key,
        persist_counterfactual,
        replay_run_with_swap,
    )

    litellm_key = _load_litellm_key(key_file)
    result = replay_run_with_swap(
        run_id=run_id,
        stage_index=swap_stage,
        substitute=substitute,
        litellm_key=litellm_key,
    )
    replay_id = persist_counterfactual(result)
    diff = result["diff"]
    console.print(
        f"counterfactual replay [bold]{run_id}[/] "
        f"(swap stage {swap_stage}, substitute={substitute!r}):\n"
        f"  replay_id   {replay_id}\n"
        f"  flip        [bold]{diff['flip']}[/]\n"
        f"  original_ok {diff['original_ok']}  replay_ok {diff['replay_ok']}\n"
        f"  original_error_stage {diff.get('original_error_stage')}  "
        f"replay_error_stage {diff.get('replay_error_stage')}\n"
        f"  replay_error {diff.get('replay_error')}"
    )


@analyze_app.command("tag-scoreboard")
def analyze_tag_scoreboard(
    slug: str = typer.Argument(
        ..., help="Experiment slug to tag (use 'ALL' to tag every experiment with verified rows)"
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Compute verdicts and print without writing tags"
    ),
) -> None:
    """Write scoreboard.<tier>.{status,detail} MLflow experiment-level tags.

    Replays the same logic the sweep finalize hook runs, but ad-hoc for any
    experiment slug. Useful for back-filling tags on experiments that finished
    before the sweep-finalize tagging hook landed — see ``bench`` TUI matrix +
    scoreboard view, which surfaces these tags.

    With ``ALL``, iterates over every distinct slug in the verified rows and
    writes tags for each. Tags are idempotent (set_experiment_tag overwrites).
    """
    from lab.analyze.scoreboard import (
        TIERS,
        TierVerdict,
        build_entries,
        evaluate_tier,
        query_verified_rows,
    )
    from lab.observability.mlflow_mirror import MlflowMirror

    rows = query_verified_rows()
    entries = build_entries(rows)
    if not entries:
        console.print("[yellow]no verified rows; nothing to tag[/]")
        raise typer.Exit(code=0)

    # Aggregate tier verdicts across all verified entries (same logic as
    # sweep finalize). The scoreboard model is model-centric, not
    # experiment-centric — so each experiment gets the same global verdict.
    _STATUS_RANK = {"pass": 0, "incomplete": 1, "fail": 2}
    agg: list[TierVerdict] = []
    for tier in TIERS:
        per_entry = [evaluate_tier(e, tier) for e in entries]
        worst = max(per_entry, key=lambda v: _STATUS_RANK.get(v.status, 0))
        agg.append(worst)
    status_summary = ", ".join(f"{v.tier}={v.status}" for v in agg)

    # Resolve target slug(s).
    targets: list[str]
    if slug == "ALL":
        try:
            response = post_json(
                "/api/2.0/mlflow/experiments/search", {"max_results": 1000}, timeout=10
            )
            targets = sorted(
                str(e.get("name", "")).strip()
                for e in response.get("experiments") or []
                if str(e.get("name", "")).strip()
            )
        except Exception as exc:
            console.print(f"[red]failed to list MLflow experiments:[/] {exc}")
            raise typer.Exit(code=2) from exc
        if not targets:
            console.print("[yellow]no MLflow experiments found[/]")
            raise typer.Exit(code=0)
    else:
        targets = [slug]

    console.print(f"verdict (aggregate across {len(entries)} entries): {status_summary}\n")

    mirror = MlflowMirror() if not dry_run else None
    n_ok = 0
    for s in targets:
        if dry_run:
            console.print(f"  [cyan]{s}[/]: would tag")
            continue
        ok = mirror.log_scoreboard_tags(s, agg) if mirror else False
        if ok:
            console.print(f"  [green]✓[/] {s}")
            n_ok += 1
        else:
            console.print(f"  [red]✗[/] {s}: write failed (mirror disabled?)")
    if not dry_run:
        console.print(f"\ntagged {n_ok}/{len(targets)} experiments")
