"""``heddle bundle`` — build, validate, and inspect Agent-System Bundle manifests (ADR-079).

Mounted on the heddle app via :func:`register` (the same seam
:mod:`lab.heddle.runs.bundle` — the *replay* bundle — uses for ``heddle export`` /
``heddle import``). Note the command namespaces are deliberately distinct:
``heddle bundle …`` operates on the deployable ASB manifest; ``heddle export/import``
operate on post-run replay bundles.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import typer
from lab.heddle.bundle.capabilities import BUILTIN_CAPABILITIES, has_danger, reconcile
from lab.heddle.bundle.manifest import AgentSystemBundle, BundleValidationError
from lab.heddle.bundle.registry import BundleRegistry, BundleState, RegistryError

_PROMOTE_STATES = ("certified", "deployed", "retired")


def _load(manifest: str) -> AgentSystemBundle:
    """Load + digest-verify a sealed manifest, exiting 2 on any fault."""
    try:
        return AgentSystemBundle.from_file(manifest)
    except BundleValidationError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc


def _report_blockers(bundle: AgentSystemBundle) -> None:
    blockers = bundle.deployability_blockers()
    if not blockers:
        typer.echo("deployable-evidence bar: CLEAR (registry still authorizes the actual deploy)")
        return
    typer.echo(f"deployable-evidence bar: {len(blockers)} blocker(s):")
    for b in blockers:
        typer.echo(f"  - {b}")


def register(app: typer.Typer) -> None:
    """Mount the ``heddle bundle`` command group on ``app``."""

    bundle_app = typer.Typer(
        add_completion=False,
        help="Agent-System Bundles (ADR-079): the content-addressed deployable manifest.",
    )

    @bundle_app.command("build")
    def build(
        declaration: str = typer.Argument(
            ..., help="JSON declaration of Bundle fields (no digest — it is computed)."
        ),
        out: str = typer.Option(
            "", "--out", help="Write the sealed manifest here (default: print to stdout)."
        ),
        spec_root: str = typer.Option(
            "",
            "--spec-root",
            help="Root for resolving a relative container.spec during validation.",
        ),
    ) -> None:
        """Seal a declaration into a content-addressed Bundle, then validate it."""
        try:
            data = json.loads(Path(declaration).expanduser().read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            typer.echo(f"cannot read declaration {declaration!r}: {exc}", err=True)
            raise typer.Exit(code=1) from exc
        try:
            bundle = AgentSystemBundle.declare(**data)
            bundle.check(spec_root=spec_root or None)
        except ValueError as exc:  # pydantic ValidationError + BundleValidationError
            typer.echo(f"declaration is not a valid Bundle: {exc}", err=True)
            raise typer.Exit(code=2) from exc
        if out:
            path = bundle.to_file(out)
            typer.echo(f"sealed {bundle.name} v{bundle.version} → {path}")
            typer.echo(f"digest: {bundle.digest}")
        else:
            typer.echo(bundle.to_json())

    @bundle_app.command("validate")
    def validate(
        manifest: str = typer.Argument(..., help="Sealed Bundle manifest (JSON)."),
        spec_root: str = typer.Option(
            "", "--spec-root", help="Root for resolving a relative container.spec."
        ),
    ) -> None:
        """Structurally validate a sealed manifest (schema, digest, ADR-039 container tie)."""
        bundle = _load(manifest)
        try:
            bundle.check(spec_root=spec_root or None)
        except BundleValidationError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=2) from exc
        issues = reconcile(bundle)
        if issues:
            typer.echo("tool capability check:")
            for issue in issues:
                typer.echo(f"  - {issue}")
            if has_danger(issues):
                typer.echo(
                    "REFUSED: a tool grant under-claims its danger (see DANGER above)", err=True
                )
                raise typer.Exit(code=3)
        typer.echo(f"OK  {bundle.name} v{bundle.version}  {bundle.digest}")
        _report_blockers(bundle)

    @bundle_app.command("capabilities")
    def capabilities(
        manifest: str = typer.Argument(
            "", help="Optional sealed manifest to reconcile; omit to list the registry."
        ),
    ) -> None:
        """List the tool capability registry, or reconcile a Bundle's grants against it."""
        if not manifest:
            for cap in BUILTIN_CAPABILITIES.values():
                typer.echo(
                    f"  {cap.name:14} {cap.reversibility:12} {cap.cost_class:6} {cap.description}"
                )
            return
        bundle = _load(manifest)
        issues = reconcile(bundle)
        if not issues:
            typer.echo(
                f"{bundle.name} v{bundle.version}: all {len(bundle.tools)} tool grant(s) consistent"
            )
            return
        for issue in issues:
            typer.echo(f"  - {issue}")
        if has_danger(issues):
            raise typer.Exit(code=3)

    @bundle_app.command("digest")
    def digest(
        manifest: str = typer.Argument(..., help="Sealed Bundle manifest (JSON)."),
    ) -> None:
        """Print the content address of a sealed Bundle (digest-verified on load)."""
        typer.echo(_load(manifest).digest)

    @bundle_app.command("show")
    def show(
        manifest: str = typer.Argument(..., help="Sealed Bundle manifest (JSON)."),
    ) -> None:
        """Print a human summary of a Bundle: identity, body, model, tools, deployability."""
        b = _load(manifest)
        typer.echo(f"{b.name} v{b.version}   {b.digest}")
        typer.echo(
            f"  body      : {b.body.name}" + (f" ({b.body.version})" if b.body.version else "")
        )
        typer.echo(f"  model     : {b.model.default}  [{b.model.privacy_class}]")
        typer.echo(f"  container : {b.container.spec or '—'}")
        if b.tools:
            grants = ", ".join(f"{t.name}:{t.reversibility}" for t in b.tools)
            typer.echo(f"  tools     : {grants}")
        typer.echo(f"  certified : {'yes' if b.certificate else 'no'}")
        _report_blockers(b)

    @bundle_app.command("register")
    def register_(
        manifest: str = typer.Argument(..., help="Sealed Bundle manifest (JSON)."),
        root: str = typer.Option("", "--root", help="Registry root (default $HEDDLE_BUNDLE_ROOT)."),
    ) -> None:
        """Register a Bundle in the lifecycle registry as 'declared' (idempotent)."""
        bundle = _load(manifest)
        record = BundleRegistry(root=root or None).register(bundle)
        typer.echo(f"{record.state}  {record.digest}  ({bundle.name} v{bundle.version})")

    @bundle_app.command("certify")
    def certify(
        manifest: str = typer.Argument(..., help="Sealed Agent-System Bundle manifest (JSON)."),
        suite: str = typer.Option(..., "--suite", help="Eval suite id to certify against."),
        tier: str = typer.Option("tier-0-measured", "--tier", help="ADR-009 tier to gate on."),
        real_drive: str = typer.Option(
            "", "--real-drive", help="EXP-019-class real-application drive link (charter §5)."
        ),
        sign: str = typer.Option(
            "", "--sign", help="Ed25519 signature (hex) authorizing the 'verified' promotion."
        ),
        fresh_eval: bool = typer.Option(
            False,
            "--fresh-eval",
            help="Run a FRESH BFCL eval of the Bundle's model (real inference) instead of "
            "scraping the verified scoreboard. Caps trust at validity_passed (honest ceiling).",
        ),
        tasks: int = typer.Option(
            8, "--tasks", help="Fresh-eval only: BFCL tasks to run (round-robin over categories)."
        ),
        seeds: int = typer.Option(1, "--seeds", help="Fresh-eval only: seeds per task."),
        register_bundle: bool = typer.Option(
            False, "--register", help="Register the certified Bundle in the lifecycle registry."
        ),
        deploy: bool = typer.Option(
            False,
            "--deploy",
            help="Promote certified→deployed, enforcing the LIVE scoreboard deployable gate.",
        ),
        root: str = typer.Option("", "--root", help="Registry root (default $HEDDLE_BUNDLE_ROOT)."),
    ) -> None:
        """Run ``suite`` against the Bundle over the LIVE scoreboard, mint + attach its Certificate.

        The default runner (:class:`_ScoreboardSuiteRunner`) reads the ADR-009 verified board
        and is fail-closed — it refuses (a clean ``ValueError``) rather than blend configs of
        one base model. ``--deploy`` wires the live-scoreboard deployable gate into the
        registry so promoting certified→deployed is ENFORCED against the live board, not just
        the manifest's own blockers.
        """
        from lab.heddle.bundle.certify import (
            SuiteRunner,
            _ScoreboardSuiteRunner,
            run_report_card,
        )
        from lab.heddle.bundle.fresh_eval import FreshEvalSuiteRunner
        from lab.heddle.bundle.gate import make_deploy_evaluator
        from lab.heddle.bundle.gate_adapter import make_db_resolver

        from lab.analyze import scoreboard

        bundle = _load(manifest)
        runner: SuiteRunner
        if fresh_eval:
            # PROPER runner: a fresh BFCL run of the Bundle's exact model → a known config_hash,
            # honest validity_passed ceiling. No scoreboard scrape, no config-blend refusal.
            runner = FreshEvalSuiteRunner(tier, n_tasks=tasks, seeds=seeds)
        else:
            runner = _ScoreboardSuiteRunner(tier)
        try:
            certified, outcome = run_report_card(
                bundle,
                suite=suite,
                runner=runner,
                real_drive=real_drive or None,
                signature=sign or None,
            )
        except ValueError as exc:
            # Fail-closed refusals (config-ambiguity, missing config hash, no run row) surface
            # as a clean message + exit 1 — no traceback.
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc

        cert = certified.certificate
        assert cert is not None  # attach_certificate always sets it
        typer.echo(f"verdict: {cert.verdict}")
        typer.echo(f"trust_level: {cert.trust_level}  (tier {outcome.tier_status})")
        typer.echo(f"scoreboard_row: {cert.scoreboard_row}")
        typer.echo(f"digest: {certified.address}")
        for note in outcome.axis_detail:
            typer.echo(f"  - {note}")
        _report_blockers(certified)

        if register_bundle or deploy:
            reg = BundleRegistry(root=root or None)
            reg.register(certified)
            typer.echo(f"registered: {certified.address} [declared]")
            try:
                record = reg.promote(certified.address, "certified", evidence=cert.scoreboard_row)
            except RegistryError as exc:
                typer.echo(str(exc), err=True)
                raise typer.Exit(code=3) from exc
            typer.echo(f"{record.state}  {record.digest}")

        if deploy:
            # DEPLOY ENFORCES THE LIVE SCOREBOARD: the registry's deploy guard runs the
            # live-board gate (make_db_resolver) in addition to the manifest's own blockers.
            # The resolver + gate MUST run at the SAME tier the certificate was minted at
            # (--tier), or a cert minted at tier X would be resolved/gated at a different
            # tier → a spurious "row not found" once real certs exist.
            tier_cfg = next((t for t in scoreboard.TIERS if t.name == tier), None)
            if tier_cfg is None:
                typer.echo(
                    f"unknown tier {tier!r}; known: {[t.name for t in scoreboard.TIERS]}", err=True
                )
                raise typer.Exit(code=1)
            deploy_reg = BundleRegistry(
                root=root or None,
                deploy_evaluator=make_deploy_evaluator(
                    make_db_resolver(tier=tier_cfg), tier=tier_cfg.name
                ),
            )
            try:
                record = deploy_reg.promote(
                    certified.address, "deployed", evidence=cert.scoreboard_row
                )
            except RegistryError as exc:
                typer.echo(str(exc), err=True)
                raise typer.Exit(code=3) from exc
            typer.echo(f"{record.state}  {record.digest}")

    @bundle_app.command("promote")
    def promote(
        manifest: str = typer.Argument(..., help="Sealed Bundle manifest (JSON)."),
        to: str = typer.Option(..., "--to", help=f"Target state: {', '.join(_PROMOTE_STATES)}."),
        note: str = typer.Option("", "--note", help="Free-text note recorded on the transition."),
        evidence: str = typer.Option("", "--evidence", help="Evidence link (e.g. an MLflow run)."),
        root: str = typer.Option("", "--root", help="Registry root (default $HEDDLE_BUNDLE_ROOT)."),
    ) -> None:
        """Advance a registered Bundle's lifecycle (certify → deploy → retire), guarded.

        'deployed' is refused unless the manifest clears every deployability blocker — the
        deploy-gap-#3 enforcement point (a deployed digest is provably a certified digest).
        """
        if to not in _PROMOTE_STATES:
            typer.echo(
                f"invalid --to {to!r} (choose one of {', '.join(_PROMOTE_STATES)})", err=True
            )
            raise typer.Exit(code=1)
        bundle = _load(manifest)
        reg = BundleRegistry(root=root or None)
        reg.register(bundle)  # idempotent — ensures the digest is known before promoting
        try:
            record = reg.promote(
                bundle.address, cast(BundleState, to), note=note, evidence=evidence or None
            )
        except RegistryError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=3) from exc
        typer.echo(f"{record.state}  {record.digest}")

    @bundle_app.command("status")
    def status(
        manifest: str = typer.Argument(..., help="Sealed Bundle manifest (JSON)."),
        root: str = typer.Option("", "--root", help="Registry root (default $HEDDLE_BUNDLE_ROOT)."),
    ) -> None:
        """Show a Bundle's lifecycle state and transition history."""
        bundle = _load(manifest)
        record = BundleRegistry(root=root or None).get(bundle.address)
        if record is None:
            typer.echo(f"not registered: {bundle.name} v{bundle.version} ({bundle.address})")
            raise typer.Exit(code=1)
        typer.echo(f"{record.state}  {record.digest}  ({bundle.name} v{bundle.version})")
        for t in record.history:
            evidence = f"  [{t.evidence}]" if t.evidence else ""
            note = f"  {t.note}" if t.note else ""
            typer.echo(f"  {t.at.isoformat()}  → {t.to_state}{note}{evidence}")

    @bundle_app.command("ls")
    def ls(
        root: str = typer.Option("", "--root", help="Registry root (default $HEDDLE_BUNDLE_ROOT)."),
    ) -> None:
        """List every registered Bundle and its current lifecycle state."""
        records = BundleRegistry(root=root or None).list()
        if not records:
            typer.echo("(no Bundles registered)")
            return
        for r in records:
            typer.echo(f"  {r.state:10} {r.manifest.name:24} v{r.manifest.version}  {r.digest}")

    app.add_typer(bundle_app, name="bundle")
