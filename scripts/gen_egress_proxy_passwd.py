#!/usr/bin/env python3
# LAB_GATES: exempt=labjobs reason=sub-second admin credential generator (no GPU)
# EXP_PERSISTENCE_EXEMPT: one-shot credential minter, not an experiment
"""Mint a DISTINCT proxy secret per agent + write the squid ``passwd`` (F1).

Wave 4 (roadmap §54). Per-agent egress isolation is only real if squid can
distinguish agents by an UNGUESSABLE secret — the proxy username is the spec
name (public). This generator mints one random secret per agent and writes:

* ``agent-tokens.json`` (mode 0600) — ``{agent_id: token}``, read at dispatch by
  ``lab.platform.egress_policy.resolve_agent_credential`` (the same 0600-secret-
  file shape as ``/data/lab/services/valkey-password``);
* ``passwd`` (mode 0600) — squid ``basic_ncsa_auth`` entries ``agent:<$6$hash>``
  (SHA-512 crypt via ``openssl passwd -6 -stdin``), which squid loads to
  authenticate each agent SEPARATELY.

Idempotent: an agent already present in the tokens file keeps its token (so a
re-run does not rotate live credentials) unless ``--rotate`` is given. Best-effort
mirrors each secret into ``cs`` (``lab-egress-proxy-<agent>``) for durability.

Usage::

    python scripts/gen_egress_proxy_passwd.py --from-specs conf/agents \
        --out-dir /data/lab/services/web-egress
    python scripts/gen_egress_proxy_passwd.py --agent web-operator --agent research \
        --out-dir /data/lab/services/web-egress
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

from lab.platform.container_spec import ContainerSpecError, load_spec
from lab.platform.egress_policy import (
    cs_secret_name,
    policy_from_spec,
    render_ncsa_passwd,
)


def _agents_from_specs(spec_dir: Path) -> list[str]:
    agents: list[str] = []
    for yaml_path in sorted(spec_dir.glob("*.yaml")):
        try:
            spec = load_spec(yaml_path)
            policy = policy_from_spec(spec)
        except (ContainerSpecError, ValueError) as exc:
            print(f"skip {yaml_path.name}: {exc}", file=sys.stderr)
            continue
        if policy.external_hosts:
            agents.append(policy.agent_id)
    return agents


def _hash_token(token: str) -> str:
    """SHA-512 crypt hash squid ``basic_ncsa_auth`` accepts (no plaintext in argv)."""
    if not shutil.which("openssl"):
        raise SystemExit("openssl not found — required to hash proxy secrets")
    res = subprocess.run(
        ["openssl", "passwd", "-6", "-stdin"],
        input=token + "\n",
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    return res.stdout.strip()


def _mirror_to_cs(agent_id: str, token: str) -> None:
    if not shutil.which("cs"):
        return
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        subprocess.run(
            ["cs", "set", cs_secret_name(agent_id), "--persist"],
            input=token,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--from-specs", type=Path, help="conf/agents dir; agents w/ off-box hosts")
    ap.add_argument("--agent", action="append", default=[], help="explicit agent id (repeatable)")
    ap.add_argument(
        "--out-dir",
        type=Path,
        default=Path("/data/lab/services/web-egress"),
        help="where passwd + agent-tokens.json are written",
    )
    ap.add_argument("--rotate", action="store_true", help="re-mint even existing agents")
    ap.add_argument("--no-cs", action="store_true", help="do not mirror secrets into cs")
    args = ap.parse_args(argv)

    agents: list[str] = list(args.agent)
    if args.from_specs:
        agents += _agents_from_specs(args.from_specs)
    agents = sorted(set(agents))
    if not agents:
        print("no agents with off-box egress hosts — nothing to mint", file=sys.stderr)
        return 1

    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    tokens_path = out_dir / "agent-tokens.json"
    passwd_path = out_dir / "passwd"

    existing: dict[str, str] = {}
    if tokens_path.exists():
        try:
            loaded = json.loads(tokens_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = {str(k): str(v) for k, v in loaded.items()}
        except ValueError:
            pass

    tokens: dict[str, str] = {}
    for agent in agents:
        if not args.rotate and agent in existing and existing[agent].strip():
            tokens[agent] = existing[agent]
        else:
            tokens[agent] = secrets.token_urlsafe(32)  # DISTINCT per agent

    # Write the 0600 tokens file (dispatch reads THIS agent's own secret).
    tokens_path.write_text(json.dumps(tokens, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(tokens_path, 0o600)

    # Write the 0600 squid passwd (hashed; squid distinguishes agents by it).
    hashed = {agent: _hash_token(token) for agent, token in tokens.items()}
    passwd_path.write_text(render_ncsa_passwd(hashed), encoding="utf-8")
    os.chmod(passwd_path, 0o600)

    if not args.no_cs:
        for agent, token in tokens.items():
            _mirror_to_cs(agent, token)

    print(
        f"minted {len(tokens)} distinct proxy secret(s) -> {tokens_path} + {passwd_path}: "
        f"{', '.join(sorted(tokens))}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
