#!/usr/bin/env python3
# LAB_GATES: exempt=labjobs reason=sub-second config generator (no loop, no GPU)
# EXP_PERSISTENCE_EXEMPT: one-shot config renderer, not an experiment
"""Render the per-agent egress squid.conf from agent specs / Bundle manifests.

Wave 4 (roadmap §54). The single ``lab-web-egress`` proxy is made *per-agent*
by generating one squid ``proxy_auth`` user + destination ACL per agent, all
terminating in ``http_access deny all``. This script collects the egress
policies (from ``conf/agents/*.yaml`` and/or Bundle manifests) and emits the
enforcement config via :func:`lab.platform.egress_policy.render_squid_config`.

Usage::

    # from conf/agents specs that declare off-box egress hosts:
    python scripts/gen_egress_squid_config.py --from-specs conf/agents

    # from explicit Bundle manifests:
    python scripts/gen_egress_squid_config.py --from-bundle b1.json --from-bundle b2.json

    # write it where compose mounts it:
    python scripts/gen_egress_squid_config.py --from-specs conf/agents \
        -o /data/lab/services/web-egress/squid.conf

Only agents with at least one *off-box* host end up with an allow rule; on-bridge
service names are contained by ``lab-egress-internal`` and never touch the proxy.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from lab.heddle.bundle.manifest import BundleValidationError

from lab.platform.container_spec import ContainerSpecError, load_spec
from lab.platform.egress_policy import (
    EgressPolicy,
    config_enforcement_violations,
    policy_from_allowlist_file,
    policy_from_spec,
    render_squid_config,
)


def _policies_from_specs(spec_dir: Path) -> list[EgressPolicy]:
    out: list[EgressPolicy] = []
    for yaml_path in sorted(spec_dir.glob("*.yaml")):
        try:
            spec = load_spec(yaml_path)
            policy = policy_from_spec(spec)
        except (ContainerSpecError, ValueError) as exc:
            print(f"skip {yaml_path.name}: {exc}", file=sys.stderr)
            continue
        if policy.external_hosts:
            out.append(policy)
    return out


def _policies_from_bundles(paths: list[str], spec_root: Path | None) -> list[EgressPolicy]:
    """Derive policies from SEALED bundles, gated on the bundle==spec equality (F2).

    ``bundle.check()`` verifies the digest AND that the manifest's declared
    off-box egress EQUALS the container spec's enforced set — so the deployed
    proxy config provably derives from the sealed identity, not an unrelated
    ``--from-specs`` scan. A mismatch (declare-narrow / enforce-wide) refuses
    here rather than silently rendering the wider spec set.
    """
    from lab.heddle.bundle.manifest import AgentSystemBundle

    out: list[EgressPolicy] = []
    for p in paths:
        bundle = AgentSystemBundle.from_file(p)
        bundle.check(spec_root=spec_root)  # digest + egress-equality gate
        policy = bundle.egress_policy()
        if policy.external_hosts:
            out.append(policy)
    return out


def _policies_from_allowlists(pairs: list[str]) -> list[EgressPolicy]:
    """Fold legacy ``authorized_domains.txt`` files in as per-agent policies.

    Each ``pair`` is ``AGENT=FILE`` — the deployed proxy's single global
    allowlist (still the web-operator's authorization gate) becomes an
    agent-scoped squid ACL (deny-by-default, one allow rule for AGENT) rather
    than a shared ``http_access allow authed authorized_domains`` rule.
    """
    out: list[EgressPolicy] = []
    for pair in pairs:
        if "=" not in pair:
            raise SystemExit(f"--allowlist expects AGENT=FILE, got {pair!r}")
        agent, _, path = pair.partition("=")
        policy = policy_from_allowlist_file(agent.strip(), path.strip())
        if policy.external_hosts:
            out.append(policy)
    return out


def _verify(path: Path) -> int:
    """Assert an existing (deployed) squid.conf is the enforcing per-agent form."""
    violations = config_enforcement_violations(path.read_text(encoding="utf-8"))
    if violations:
        print(f"INERT — {path} does not fail closed per-agent:", file=sys.stderr)
        for v in violations:
            print(f"  - {v}", file=sys.stderr)
        return 3
    print(f"OK — {path} enforces a per-agent deny-by-default allowlist", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--from-specs", type=Path, help="directory of conf/agents/*.yaml specs")
    ap.add_argument(
        "--from-bundle", action="append", default=[], help="Bundle manifest JSON (repeatable)"
    )
    ap.add_argument(
        "--allowlist",
        action="append",
        default=[],
        metavar="AGENT=FILE",
        help="fold a legacy authorized_domains.txt in as agent AGENT (repeatable)",
    )
    ap.add_argument(
        "--spec-root",
        type=Path,
        default=None,
        help="root for resolving a bundle's relative container.spec (F2 equality gate)",
    )
    ap.add_argument(
        "--verify",
        type=Path,
        default=None,
        help="assert an existing squid.conf is the enforcing per-agent form, then exit",
    )
    ap.add_argument("-o", "--out", type=Path, help="write squid.conf here (default: stdout)")
    ap.add_argument("--listen-port", type=int, default=3128)
    args = ap.parse_args(argv)

    if args.verify is not None:
        return _verify(args.verify)

    policies: list[EgressPolicy] = []
    try:
        if args.from_specs:
            policies += _policies_from_specs(args.from_specs)
        if args.from_bundle:
            policies += _policies_from_bundles(args.from_bundle, args.spec_root)
        if args.allowlist:
            policies += _policies_from_allowlists(args.allowlist)
    except BundleValidationError as exc:
        # F2: a bundle whose declared egress != its spec's enforced egress is
        # refused here — the deployed config must derive from a consistent,
        # sealed identity, never a silently-widened spec.
        print(f"REFUSING to render — egress mismatch: {exc}", file=sys.stderr)
        return 2

    if not policies:
        print(
            "no agents declare off-box egress hosts — nothing to render "
            "(all egress is already denied by the internal network)",
            file=sys.stderr,
        )
        return 1

    config = render_squid_config(tuple(policies), listen_port=args.listen_port)
    # Never emit a config that would itself be inert — the rendered per-agent
    # form must pass the same gate `--verify` applies to a deployed config.
    leftover = config_enforcement_violations(config)
    if leftover:
        print("BUG: rendered config is not enforcing: " + "; ".join(leftover), file=sys.stderr)
        return 4
    if args.out:
        args.out.write_text(config, encoding="utf-8")
        print(f"wrote {args.out} ({len(policies)} agent(s))", file=sys.stderr)
    else:
        sys.stdout.write(config)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
