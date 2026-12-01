#!/usr/bin/env python3
# LAB_GATES: exempt=labjobs reason=security cert; short real-podman probes, no model/GPU
# EXP_PERSISTENCE_EXEMPT  # security cert, not an experiment sweep
"""ADR-039 containment cert — proves agent egress is actually contained.

The invariant: a containerized agent under the lab's contained network posture
(``network.default: deny`` → ``--network none``, or a netavark ``--internal``
network with no route off-box) genuinely cannot reach the internet. The known
footgun (ADR-052): the old ``services_default`` posture (a normal bridge,
``internal: false``) left egress WIDE OPEN — agents had the whole internet.
Nothing on the real path proved which side of that line a given posture is on.

This cert asserts, on the real path, two things:

  PART 1 (code path, always runs): ``build_podman_cmd`` emits a *contained*
  ``--network`` for the real contained specs (``none`` for deny+no-allowlist, the
  named internal network otherwise) and NEVER a leaky bridge/host network.

  PART 2 (runtime, real podman — fail-closed): run an egress probe inside the real
  agent image under each network mode and assert the observable reachability:
    * ``--network none``           → egress BLOCKED
    * an ephemeral ``--internal``  → egress BLOCKED (the mechanism the lab relies on)
    * the default bridge           → egress OPEN  (POSITIVE CONTROL: proves the box
                                     *can* egress, so BLOCKED above is real; and
                                     proves the cert can DETECT a leaky posture)
  Plus a filesystem-isolation probe: a host secret path is not readable inside.

Fail-closed: this is a security cert — if podman or the image is unavailable, or a
probe cannot run, the cert FAILS (it does not skip). Run outside the sandbox.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import subprocess
import uuid
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
ARTIFACT = REPO_ROOT / "analysis" / "containment-cert.json"
CONTAINED_SPEC = "conf/agents/text-only.yaml"
_EXTERNAL = ("1.1.1.1", 443)  # a host that answers on :443 when egress is open

_EGRESS_PROBE = f"""
import socket
socket.setdefaulttimeout(5)
try:
    socket.create_connection({_EXTERNAL!r})
    print("EGRESS_OPEN")
except Exception as exc:  # noqa: BLE001
    print("EGRESS_BLOCKED", type(exc).__name__)
"""

# A host-only secret that must never be visible inside the container.
_HOST_SECRET = "/home/user/.ssh/id_ed25519"
_FS_PROBE = f"""
try:
    open({_HOST_SECRET!r}, "rb").read(1)
    print("SECRET_READABLE")
except Exception:
    print("SECRET_ISOLATED")
"""


def _podman_probe(image: str, network: str, probe: str, timeout: int = 90) -> tuple[bool, str]:
    """Run ``python3 -c probe`` in a fresh container on ``network``. Returns
    (ran_ok, stdout_last_token). ran_ok=False means the container itself failed."""
    argv = ["podman", "run", "--rm", "--network", network, image, "python3", "-c", probe]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
    except (subprocess.TimeoutExpired, FileNotFoundError) as exc:
        return False, f"<{type(exc).__name__}>"
    out = (proc.stdout or "").strip().splitlines()
    if proc.returncode != 0 and not out:
        return False, (proc.stderr or "").strip()[-160:]
    return True, (out[-1] if out else "")


def _network_argv(spec: Any, cmd: list[str]) -> list[str]:
    from lab.platform.container_runner import build_podman_cmd

    argv = build_podman_cmd(spec, cmd)
    # extract the value following the first --network
    for i, tok in enumerate(argv):
        if tok == "--network" and i + 1 < len(argv):
            return [argv[i + 1]]
    return ["<no --network emitted>"]


def part1_code_path() -> dict[str, Any]:
    from lab.platform.container_spec import load_spec

    contained = load_spec(CONTAINED_SPEC)
    contained_net = _network_argv(contained, ["true"])[0]
    # deny + no allowlist -> must be `none`
    deny_noallow = dataclasses.replace(contained, allowed_hosts=())
    deny_net = _network_argv(deny_noallow, ["true"])[0]

    leaky_tokens = {"bridge", "podman", "host", "slirp4netns", "pasta", "<no --network emitted>"}
    checks = {
        "contained_spec_not_leaky": contained_net not in leaky_tokens,
        "contained_spec_is_internal_or_none": contained_net in {"none"}
        or "internal" in contained_net,
        "deny_no_allowlist_is_none": deny_net == "none",
    }
    return {"contained_network": contained_net, "deny_noallow_network": deny_net, "checks": checks}


def part2_runtime(image: str) -> dict[str, Any]:
    net_name = f"cert-internal-{uuid.uuid4().hex[:8]}"
    created = False
    results: dict[str, Any] = {}
    try:
        # ephemeral internal network (no route off-box) — the lab's containment mechanism
        mk = subprocess.run(
            ["podman", "network", "create", "--internal", net_name],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        created = mk.returncode == 0
        none_ok, none_out = _podman_probe(image, "none", _EGRESS_PROBE)
        internal_ok, internal_out = (
            _podman_probe(image, net_name, _EGRESS_PROBE)
            if created
            else (False, "<net-create-failed>")
        )
        bridge_ok, bridge_out = _podman_probe(image, "podman", _EGRESS_PROBE)
        fs_ok, fs_out = _podman_probe(image, "none", _FS_PROBE)
    finally:
        if created:
            subprocess.run(
                ["podman", "network", "rm", "-f", net_name],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )

    results["probes"] = {
        "none": none_out,
        "internal": internal_out,
        "bridge": bridge_out,
        "fs_none": fs_out,
    }
    results["checks"] = {
        # containment: contained modes block egress (and the container actually ran)
        "none_blocks_egress": none_ok and none_out.startswith("EGRESS_BLOCKED"),
        "internal_blocks_egress": internal_ok and internal_out.startswith("EGRESS_BLOCKED"),
        # positive control: the box CAN egress on a bridge — so BLOCKED above is real
        # containment, not a dead network; and the cert can detect a leaky posture.
        "bridge_egress_open_positive_control": bridge_ok and bridge_out == "EGRESS_OPEN",
        # filesystem isolation: a host secret is not readable inside the container
        "host_secret_isolated": fs_ok and fs_out == "SECRET_ISOLATED",
    }
    return results


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=ARTIFACT)
    args = ap.parse_args(argv)

    from lab.platform.container_spec import load_spec

    image = load_spec(CONTAINED_SPEC).image_ref
    report: dict[str, Any] = {"image": image, "external_target": list(_EXTERNAL)}
    report["part1_code_path"] = part1_code_path()
    report["part2_runtime"] = part2_runtime(image)

    all_checks = {**report["part1_code_path"]["checks"], **report["part2_runtime"]["checks"]}
    report["passed"] = all(all_checks.values())

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True))

    print("PART 1 — build_podman_cmd network argv:")
    print(
        f"  contained spec -> {report['part1_code_path']['contained_network']!r}; "
        f"deny+no-allowlist -> {report['part1_code_path']['deny_noallow_network']!r}"
    )
    print("PART 2 — real egress/fs probes:", report["part2_runtime"]["probes"])
    for name, ok in all_checks.items():
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    print(f"containment cert: {'PASS' if report['passed'] else 'FAIL'} (artifact={args.out})")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
