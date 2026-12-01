"""`lab audit` — tamper-evidence chain verification."""

from __future__ import annotations

import typer
from rich.table import Table

from lab.cli._common import console

# ---------------------------------------------------------------------------
# audit — tamper-evidence chain verification
# ---------------------------------------------------------------------------

audit_app = typer.Typer(help="Verify the hash-chained audit trails (action log + trust)")


@audit_app.callback(invoke_without_command=True)
def _audit_default(ctx: typer.Context) -> None:
    """Default to `audit verify` when no subcommand is given (backward-compat).

    `audit` grew sibling subcommands (`trust`, `bodies`); a bare `lab audit`
    historically ran the chain verification and CI depends on that, so forward
    to it here rather than printing help.
    """
    if ctx.invoked_subcommand is None:
        ctx.invoke(audit_verify)


@audit_app.command("verify")
def audit_verify() -> None:
    """Walk both tamper-evidence chains, classifying each break/fork.

    Breaks and forks are split against ``AUDIT_SERIALIZATION_EPOCH`` (commit
    9f3ae90): those on rows written before the epoch are known-historical
    (pre-serialization) damage — the chains are annotated, never rewritten —
    while any at/after the epoch is a genuine integrity failure. Exit code 1
    **only** when a post-epoch break/fork is found; pre-epoch damage exits 0.
    """
    from lab.platform._audit_epoch import AUDIT_SERIALIZATION_EPOCH
    from lab.platform.control import verify_chain as verify_action_chain
    from lab.platform.trust import verify_chain as verify_trust_chain

    table = Table(
        "Chain",
        "Status",
        "Rows",
        "First break",
        "Historical forks",
        "Post-epoch forks",
        "Detail",
    )
    any_post_epoch = False
    total_historical = 0
    for name, verify in (
        ("agent_action_log", verify_action_chain),
        ("trust_transitions", verify_trust_chain),
    ):
        res = verify()
        post = res.post_epoch_failure
        any_post_epoch = any_post_epoch or post
        total_historical += res.historical_fork_count
        if post:
            status = "[red]BROKEN[/]"
        elif res.fork_count or res.break_id is not None:
            status = "[yellow]HISTORICAL[/]"
        else:
            status = "[green]OK[/]"
        break_cell = "-"
        if res.break_id is not None:
            tag = "historical" if res.break_is_historical else "POST-EPOCH"
            break_cell = f"{res.break_id} ({tag})"
        table.add_row(
            name,
            status,
            str(res.rows_checked),
            break_cell,
            str(res.historical_fork_count),
            str(res.post_epoch_fork_count),
            res.detail or "-",
        )
    console.print(table)
    console.print(
        f"[dim]Serialization epoch: {AUDIT_SERIALIZATION_EPOCH.isoformat()} (commit 9f3ae90).[/]"
    )
    if any_post_epoch:
        console.print(
            "[red]FAIL:[/] a break/fork was found on a row written at or after the "
            "serialization epoch — the advisory lock did not hold. Investigate."
        )
        raise typer.Exit(1)
    if total_historical:
        console.print(
            f"[yellow]Note:[/] {total_historical} historical fork group(s) predate the "
            "serialization epoch (concurrent pre-lock writers). This is expected and "
            "must NOT be rewritten — rewriting would destroy the tamper-evidence. New "
            "writes are advisory-lock serialized; see lab.platform._audit_epoch."
        )


@audit_app.command("bodies")
def audit_bodies() -> None:
    """Derived execution policy per body (Codex EXPANSIONS _verification_registry.py:41).

    Turns each body's verification *posture* (the registry) into its concrete
    execution-wrapper policy: whether the harness must insert a verifier stage,
    whether verification is caller-elected, and the ADR-008 trust ceiling. Bodies
    declared NONE can reach at most ``validity_passed``. Read-only; codegen from
    the single registry, so these rules never drift across call sites.
    """
    from lab.bodies.execution_policy import all_execution_policies

    policies = all_execution_policies()
    table = Table("Body", "Posture", "Verifier stage", "Max trust")
    for name in sorted(policies):
        p = policies[name]
        stage = (
            "[green]required[/]"
            if p.requires_verifier_stage
            else ("elective" if p.verification_elective else "-")
        )
        trust = p.max_trust
        trust_cell = f"[yellow]{trust}[/]" if trust != "verified" else trust
        table.add_row(name, p.posture.value, stage, trust_cell)
    console.print(table)
    required = sum(1 for p in policies.values() if p.requires_verifier_stage)
    capped = sum(1 for p in policies.values() if p.max_trust != "verified")
    console.print(
        f"[dim]{len(policies)} bodies — {required} require a verifier stage, "
        f"{capped} capped below 'verified' (posture NONE).[/]"
    )


@audit_app.command("trust")
def audit_trust(
    limit: int = typer.Option(20, "--limit", help="Max illegal-edge rows to list."),
) -> None:
    """Trust-ladder report (audit-expansion, Codex EXPANSIONS lab/cli/audit.py:17).

    Beyond `audit verify` (chain integrity), this surfaces the trust ladder's
    *content*: the level distribution, a retrospective scan for illegal
    transitions under the ADR-008 edge policy (raw->verified jumps, non-human
    downgrades — enforced on new writes, this flags any that predate enforcement),
    and the signature-verification status of finding/verified promotions. Read-only.
    """
    from lab.core.pg_pool import pg_connection
    from lab.platform.trust import (
        _authorized_verify_keys,
        _edge_allowed,
        _signing_payload,
        _verify_signature,
    )

    with pg_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT trust_level, COUNT(*) FROM experiment_runs GROUP BY trust_level "
            "ORDER BY COUNT(*) DESC"
        )
        dist = cur.fetchall()
        cur.execute(
            "SELECT id, run_id, from_level, to_level, actor, is_human FROM trust_transitions "
            "ORDER BY id ASC"
        )
        rows = cur.fetchall()
        cur.execute(
            "SELECT run_id, to_level, actor, is_human, evidence, reason, signature "
            "FROM trust_transitions WHERE to_level IN ('verified','finding')"
        )
        promotions = cur.fetchall()

    dtable = Table("Trust level", "Runs")
    for level, n in dist:
        dtable.add_row(str(level or "(none)"), str(n))
    console.print(dtable)

    illegal = [
        (rid, run_id, fl, tl, actor)
        for (rid, run_id, fl, tl, actor, is_human) in rows
        if not _edge_allowed(fl, tl, is_human=bool(is_human))
    ]
    if illegal:
        console.print(
            f"\n[red]{len(illegal)} illegal transition(s)[/] under the ADR-008 edge policy:"
        )
        itable = Table("id", "run_id", "from", "to", "actor")
        for rid, run_id, fl, tl, actor in illegal[:limit]:
            itable.add_row(str(rid), str(run_id)[:16], str(fl), str(tl), str(actor))
        console.print(itable)
        if len(illegal) > limit:
            console.print(f"[dim]… and {len(illegal) - limit} more (raise --limit).[/]")
    else:
        console.print("\n[green]No illegal transitions[/] under the ADR-008 edge policy.")

    keyring = _authorized_verify_keys()
    signed = [p for p in promotions if p[6]]
    if keyring:
        verified_ok = sum(
            1
            for (run_id, to_level, actor, is_human, evidence, reason, sig) in promotions
            if _verify_signature(
                _signing_payload(run_id, to_level, actor, bool(is_human), evidence, reason), sig
            )
        )
        console.print(
            f"\nSignatures: keyring configured ({len(keyring)} key(s)); "
            f"{verified_ok}/{len(promotions)} verified/finding promotions carry a VALID signature."
        )
    else:
        console.print(
            f"\nSignatures: no keyring (LAB_TRUST_SIGNING_KEYS unset); "
            f"{len(signed)}/{len(promotions)} verified/finding promotions carry an (unverified) "
            "signature. Set a keyring to enforce."
        )
