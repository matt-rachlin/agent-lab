"""Per-agent (per-Bundle) egress allowlist — declaration, enforcement config, audit.

Wave 4 assurance (roadmap §54). Closes the documented gap where a
default-deny egress posture was *inert*: agent specs used to sit on
``services_default`` (``internal: false``), so ``network.default: deny``
firewalled nothing and every container had open internet egress (the
exfiltration leg of the external audit's T1 finding).

The gap this module closes is the *per-agent* one. Two enforcement primitives
already exist on the bridge (see ADR-039 / ADR-052):

1. ``lab-egress-internal`` — a podman ``internal: true`` network with **no route
   off-box**. Joining it makes ``default: deny`` genuinely binding: a container
   on it can reach *only* other containers on the bridge, never the internet.
   :mod:`lab.platform.container_runner` already joins it. This is deny-by-default
   at the network layer.
2. ``lab-web-egress`` — a squid forward-CONNECT proxy on the bridge (ADR-052).
   It is the container's *only* route off-box, and it enforces an allowlist
   before it will relay. Until now that allowlist was a **single global
   ``authorized_domains.txt``** shared by every agent — not per-agent.

This module makes the egress allowlist **first-class and per-agent**:

* :class:`EgressPolicy` — one agent's declared allowlist (deny-by-default),
  reconciled from a :class:`~lab.platform.container_spec.ContainerSpec` or a
  Bundle manifest.
* :func:`evaluate` — the pure decision function (deny-by-default, squid
  ``dstdomain`` subdomain semantics), used by both tests and the audit path.
* :func:`render_squid_config` — generates the **enforcement config**: a squid
  configuration whose per-*user* ACLs let agent ``A`` reach only ``A``'s hosts
  and agent ``B`` only ``B``'s, terminating in ``http_access deny all``. The
  agent authenticates as its own proxy user, so the proxy — not the agent's
  own judgement — enforces which agent may reach which host.
* :func:`parse_squid_audit_line` + :func:`audit_egress_decision` — a blocked
  egress attempt is both *blocked* (squid returns 403 / ``TCP_DENIED``) and
  *audited* (its access-log line parses into an :class:`EgressAuditRecord`
  and is appended to the JSONL egress-audit trail).

The enforcement is real config, not an assertion: the squid ACLs are what a
running proxy evaluates, and the internal network is what podman routes on.
See ``tests/unit/platform/test_egress_policy.py`` for the config-generation
proof and the module docstring's manual-verification note.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import subprocess
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from lab.platform.container_spec import ContainerSpec

logger = logging.getLogger(__name__)

EgressDecisionKind = Literal["allow", "deny"]

# Hosts that never need the off-box proxy: the loopback names and any host that
# is reachable purely on the internal bridge by container-DNS name (no dot) or
# by loopback. These are contained by ``lab-egress-internal`` itself.
_LOCAL_NAMES: frozenset[str] = frozenset({"localhost", "localhost.localdomain"})

# Default location of the structured egress-audit JSONL trail. Overridable via
# ``LAB_EGRESS_AUDIT_LOG`` (read at call time so tests can redirect it).
_DEFAULT_AUDIT_LOG = "/data/lab/logs/egress-audit.jsonl"

# Default squid listen port on the bridge (matches services/compose.yml).
DEFAULT_PROXY_PORT = 3128
DEFAULT_PROXY_HOST = "lab-web-egress"

# Podman networks KNOWN to be `internal: true` (no off-box route). This is the
# fail-closed allowlist F3 requires: a spec that names a network NOT in this set
# is only accepted after a live ``podman network inspect`` confirms
# ``.Internal == true``. A substring heuristic ("internal" in the name) is
# explicitly NOT used — ``my-internal-open-net`` would wrongly pass. Keep this
# set in lock-step with the ``--internal`` networks in services/web-egress.
KNOWN_INTERNAL_NETWORKS: frozenset[str] = frozenset({"lab-egress-internal"})

# Per-agent proxy secrets file: JSON ``{agent_id: token}``, mode 0600, written by
# scripts/gen_egress_proxy_passwd.py alongside the hashed squid ``passwd``. This
# is the same shape as /data/lab/services/valkey-password (a 0600 secret file the
# dispatcher reads at launch). Overridable via ``LAB_EGRESS_TOKENS_FILE``.
_DEFAULT_AGENT_TOKENS_FILE = "/data/lab/services/web-egress/agent-tokens.json"

_lock = threading.Lock()


class EgressPolicyError(ValueError):
    """Raised when an egress policy is malformed or unenforceable."""


def is_external_host(host: str) -> bool:
    """True if reaching ``host`` requires an off-box route (needs the proxy).

    On-bridge service names (``lab-litellm``, ``lab-pg`` — no dot, resolved by
    podman's internal DNS), loopback names, and IP literals (which an internal
    network cannot route off-box anyway) are **not** external. A dotted DNS name
    (``api.github.com``, ``.githubusercontent.com``) is external: it can only be
    reached by resolving a public record and routing off-box, which on
    ``lab-egress-internal`` is possible *only* through the egress proxy.
    """
    name = host.strip().lower().lstrip(".")
    if not name or name in _LOCAL_NAMES:
        return False
    try:
        ipaddress.ip_address(name)
        return False  # an IP literal — no proxy DNS hop, blocked by internal net
    except ValueError:
        pass
    return "." in name


def _host_matches(entry: str, host: str) -> bool:
    """Squid ``dstdomain`` match semantics.

    A leading-dot entry (``.example.com``) matches the domain and every
    subdomain; a plain entry matches that exact host only. Case-insensitive.
    """
    e = entry.strip().lower()
    h = host.strip().lower()
    if e.startswith("."):
        base = e[1:]
        return h == base or h.endswith("." + base)
    return h == e


@dataclass(frozen=True)
class EgressPolicy:
    """One agent's declared egress allowlist (deny-by-default).

    ``agent_id`` is the stable identity the enforcement keys on — the
    ContainerSpec ``name`` or the Bundle ``name`` — and becomes the proxy
    username so squid can attribute and gate each request per agent.
    """

    agent_id: str
    default: EgressDecisionKind = "deny"
    allowed_hosts: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.agent_id or not self.agent_id.strip():
            raise EgressPolicyError("egress policy requires a non-empty agent_id")
        if self.default not in ("allow", "deny"):
            raise EgressPolicyError(f"{self.agent_id}: default must be 'allow' or 'deny'")

    @property
    def external_hosts(self) -> tuple[str, ...]:
        """The allowlisted hosts that require the off-box proxy (deduped, sorted).

        On-bridge service names and IP literals are excluded — they are
        contained by the internal network and reached by bridge DNS, not the
        proxy. These are the hosts the squid ACL must grant.
        """
        return tuple(sorted({h for h in self.allowed_hosts if is_external_host(h)}))

    @property
    def proxy_user(self) -> str:
        """The squid proxy USERNAME for this agent (the spec name; not secret).

        Isolation does NOT rest on this being unguessable — it rests on the
        DISTINCT per-agent secret (see :func:`resolve_agent_credential` /
        scripts/gen_egress_proxy_passwd.py). Presenting agent B's username with
        agent A's secret fails squid auth: the secrets differ.
        """
        return self.agent_id


@dataclass(frozen=True)
class EgressDecision:
    """The verdict for one (agent, host) egress attempt."""

    kind: EgressDecisionKind
    reason: str

    @property
    def allowed(self) -> bool:
        return self.kind == "allow"


def evaluate(policy: EgressPolicy, host: str) -> EgressDecision:
    """Pure deny-by-default decision for ``host`` under ``policy``.

    This mirrors what the generated squid config enforces, so a unit test of
    this function is a faithful model of the running proxy's verdict.
    """
    if policy.default == "allow":
        return EgressDecision("allow", "policy default is allow")
    for entry in policy.allowed_hosts:
        if _host_matches(entry, host):
            return EgressDecision("allow", f"host matches allowlist entry {entry!r}")
    return EgressDecision("deny", "deny-by-default: host not on allowlist")


# --------------------------------------------------------------------------- #
# Enforcement config generation (squid per-agent ACLs).
# --------------------------------------------------------------------------- #

# The audit logformat the parser in this module understands. Kept in sync with
# ``parse_squid_audit_line`` — one whitespace-separated line per request.
#   epoch.ms  client_ip  "auth_user"  method  target  http_status  bytes  squid_status
_AUDIT_LOGFORMAT = '%ts.%03tu %>a "%ul" %rm %ru %>Hs %<st %Ss:%Sh'


def _squid_acl_name(agent_id: str) -> str:
    """A squid-safe ACL token derived from an agent id (no spaces/quotes)."""
    return "".join(c if (c.isalnum() or c in "-_") else "_" for c in agent_id)


def _squid_dstdomain_hosts(hosts: tuple[str, ...]) -> tuple[str, ...]:
    """Return a squid-``dstdomain``-safe host list (no redundant overlaps).

    Squid FATALs if an ACL lists a host that is already covered by a
    leading-dot entry in the same ACL (``.github.com`` + ``github.com`` →
    "``github.com`` is a subdomain of ``.github.com``"). A leading-dot entry
    ``.d`` covers ``d`` and every ``*.d``; drop anything it subsumes so the
    emitted config loads. Ordering is preserved (dotted-wins).
    """
    dotted_bases = {h[1:].lower() for h in hosts if h.startswith(".")}

    def covered_by_dotted(h: str) -> bool:
        hn = h.lstrip(".").lower()
        for base in dotted_bases:
            if hn == base or hn.endswith("." + base):
                # a dotted entry equal to itself is not "covered"
                if h.startswith(".") and hn == base:
                    continue
                return True
        return False

    out: list[str] = []
    for h in hosts:
        if covered_by_dotted(h):
            continue
        if h not in out:
            out.append(h)
    return tuple(out)


def render_squid_config(
    policies: tuple[EgressPolicy, ...] | list[EgressPolicy],
    *,
    listen_port: int = DEFAULT_PROXY_PORT,
    passwd_path: str = "/etc/squid/passwd",  # noqa: S107 (path to htpasswd file, not a secret)
    access_log: str = "/var/log/squid/access.log",
    cache_log: str = "/var/log/squid/cache.log",
) -> str:
    """Render a squid.conf that enforces each agent's egress allowlist per-user.

    The security-load-bearing shape (deny-by-default, per-user):

    * Every request must authenticate (``proxy_auth REQUIRED``) — anonymous
      egress is refused, so an unauthenticated container cannot use the proxy.
    * For each policy, ``http_access allow user_<id> dom_<id>`` grants agent
      ``<id>`` *only* its own external hosts. There is no shared allow rule.
    * The config **ends in ``http_access deny all``** — anything not matched by
      a per-user allow (a wrong agent, or an unlisted host) is denied and the
      denial is logged (``TCP_DENIED`` in the audit log).

    A policy whose ``default`` is ``allow`` is rejected: an open-egress agent
    has no place behind the chokepoint (it would defeat the audit). Raise early
    rather than silently emit an ``allow all``.
    """
    seen: set[str] = set()
    for p in policies:
        if p.default == "allow":
            raise EgressPolicyError(
                f"{p.agent_id}: cannot render a proxy allow-rule for a default=allow "
                "policy — an open-egress agent bypasses the chokepoint"
            )
        if p.agent_id in seen:
            raise EgressPolicyError(f"duplicate agent_id in policy set: {p.agent_id!r}")
        seen.add(p.agent_id)

    lines: list[str] = [
        "# GENERATED by lab.platform.egress_policy.render_squid_config — do not hand-edit.",
        "# Per-agent egress allowlist (Wave 4). Deny-by-default; one allow rule per agent.",
        "",
        f"http_port {listen_port}",
        "",
        "# --- safety ACLs ---",
        "acl SSL_ports port 443",
        "acl Safe_ports port 80",
        "acl Safe_ports port 443",
        "acl CONNECT method CONNECT",
        "",
        "# --- agent<->proxy auth (Basic; one user per agent, minted from cs) ---",
        "auth_param basic program /usr/lib/squid/basic_ncsa_auth " + passwd_path,
        "auth_param basic realm lab-egress",
        "auth_param basic children 4",
        "acl authed proxy_auth REQUIRED",
        "",
        "# --- per-agent identity + destination ACLs ---",
    ]

    for p in policies:
        tok = _squid_acl_name(p.agent_id)
        lines.append(f"acl user_{tok} proxy_auth {p.proxy_user}")
        hosts = _squid_dstdomain_hosts(p.external_hosts)
        if hosts:
            lines.append(f"acl dom_{tok} dstdomain {' '.join(hosts)}")
        else:
            # No external hosts: agent may authenticate but reach nothing off-box.
            # Emit no dstdomain acl; the agent simply never matches an allow rule.
            lines.append(f"# {p.agent_id}: no external egress hosts declared")

    lines += [
        "",
        "# --- access policy: deny-by-default, one allow per agent ---",
        "http_access deny !Safe_ports",
        "http_access deny CONNECT !SSL_ports",
    ]
    for p in policies:
        tok = _squid_acl_name(p.agent_id)
        if p.external_hosts:
            lines.append(f"http_access allow user_{tok} dom_{tok}")
    lines += [
        "http_access deny all",
        "",
        "# --- forward proxy only, no caching ---",
        "cache deny all",
        "",
        "# --- per-request audit (host-level; no payload). Parsed by",
        "#     lab.platform.egress_policy.parse_squid_audit_line. ---",
        f"logformat egress_audit {_AUDIT_LOGFORMAT}",
        f"access_log {access_log} egress_audit",
        f"cache_log {cache_log}",
        "",
        "# --- hardening ---",
        "pinger_enable off",
        "via off",
        "forwarded_for delete",
        "httpd_suppress_version_string on",
        "dns_v4_first on",
        "shutdown_lifetime 5 seconds",
        "",
    ]
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Config verification (is a DEPLOYED squid.conf actually the enforcing form?).
# --------------------------------------------------------------------------- #


def _parse_squid_acls(config_text: str) -> dict[str, tuple[str, tuple[str, ...]]]:
    """Map ``acl_name -> (acl_type, args)`` from a squid config's ``acl`` lines."""
    acls: dict[str, tuple[str, tuple[str, ...]]] = {}
    for raw in config_text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or not line.startswith("acl "):
            continue
        parts = line.split()
        if len(parts) < 3:
            continue
        _, name, acl_type, *args = parts
        acls[name] = (acl_type.lower(), tuple(args))
    return acls


def config_enforcement_violations(config_text: str) -> list[str]:
    """Reasons ``config_text`` does NOT fail closed per-agent (empty ⇒ enforcing).

    This is the gate that catches an *inert* deployed proxy: a config whose
    ``http_access`` policy grants egress by a single shared rule for every
    authenticated client (the legacy ADR-052 form,
    ``http_access allow authed authorized_domains`` over one global
    ``dstdomain "/etc/squid/authorized_domains.txt"`` file) is NOT per-agent —
    every agent that authenticates reaches every host on one list, so the
    per-agent :class:`EgressPolicy` declared in specs/manifests is unenforced.

    A config is considered enforcing when:

    * it terminates in ``http_access deny all`` (the default-deny floor);
    * it has no ``http_access allow all`` (blanket egress);
    * every ``http_access allow`` rule gates on a *per-user* ``proxy_auth
      <username>`` ACL — NOT the wildcard ``proxy_auth REQUIRED`` (which is any
      authenticated agent), and not an unauthenticated allow;
    * no ``http_access allow`` rule authorizes a destination sourced from an
      external shared allowlist file (``dstdomain "/path"``) — the per-agent
      form inlines each agent's own hosts.

    The verdicts are returned as human-readable strings so the generator's
    ``--verify`` mode (and CI) can print exactly why a deployed config is inert.
    """
    acls = _parse_squid_acls(config_text)
    wildcard_auth = {
        name
        for name, (typ, args) in acls.items()
        if typ == "proxy_auth" and tuple(a.lower() for a in args) == ("required",)
    }
    per_user_auth = {
        name
        for name, (typ, args) in acls.items()
        if typ == "proxy_auth" and tuple(a.lower() for a in args) != ("required",)
    }
    file_dstdomain = {
        name
        for name, (typ, args) in acls.items()
        if typ == "dstdomain" and any(a.startswith(('"', "'")) for a in args)
    }

    violations: list[str] = []
    has_deny_all = False
    saw_allow = False
    for raw in config_text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or not line.startswith("http_access"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        action = parts[1].lower()
        refs = [r.lstrip("!") for r in parts[2:]]
        if action == "deny" and refs == ["all"]:
            has_deny_all = True
            continue
        if action == "allow":
            saw_allow = True
            if refs == ["all"]:
                violations.append(f"blanket allow-all egress rule: {line!r}")
                continue
            if any(r in wildcard_auth for r in refs):
                violations.append(
                    "shared allow rule for every authenticated agent (not per-agent): "
                    f"{line!r} — references the wildcard 'proxy_auth REQUIRED' ACL"
                )
            elif not any(r in per_user_auth for r in refs):
                violations.append(
                    f"allow rule without a per-agent 'proxy_auth <user>' gate: {line!r}"
                )
            if any(r in file_dstdomain for r in refs):
                violations.append(
                    "allow rule authorizes a shared external allowlist file, not per-agent "
                    f"inline hosts: {line!r}"
                )
    if not has_deny_all:
        violations.append("no terminating 'http_access deny all' — default is not deny")
    if saw_allow and not per_user_auth:
        violations.append("no per-agent 'proxy_auth <user>' ACL — enforcement is not per-agent")
    return violations


def assert_config_enforces_per_agent_deny(config_text: str) -> None:
    """Raise :class:`EgressPolicyError` unless ``config_text`` is the enforcing form.

    The deploy-time / CI assertion that a squid config actually enforces the
    declared per-agent allowlist at the boundary. Wraps
    :func:`config_enforcement_violations`.
    """
    violations = config_enforcement_violations(config_text)
    if violations:
        raise EgressPolicyError(
            "squid config does not fail closed per-agent:\n  - " + "\n  - ".join(violations)
        )


def proxy_env(
    policy: EgressPolicy,
    credential: str,
    *,
    proxy_host: str = DEFAULT_PROXY_HOST,
    proxy_port: int = DEFAULT_PROXY_PORT,
    no_proxy_hosts: tuple[str, ...] = (),
) -> dict[str, str]:
    """The env vars that route an agent's off-box traffic through the proxy.

    The container joins ``lab-egress-internal`` (no direct route off-box), so
    setting ``HTTPS_PROXY``/``HTTP_PROXY`` to the agent's authenticated proxy
    URL makes the proxy the *only* way out — and the proxy enforces the
    per-agent allowlist. On-bridge service names bypass the proxy via
    ``NO_PROXY`` (they are internal DNS, not off-box).

    ``credential`` is the agent's proxy password (minted from cs at dispatch,
    never committed). It is placed in the URL userinfo; callers pass it via the
    container env, never argv.
    """
    url = f"http://{policy.proxy_user}:{credential}@{proxy_host}:{proxy_port}"
    internal = {h for h in policy.allowed_hosts if not is_external_host(h)}
    internal |= {"localhost", "127.0.0.1", proxy_host}
    internal |= set(no_proxy_hosts)
    no_proxy = ",".join(sorted(internal))
    return {
        "HTTP_PROXY": url,
        "HTTPS_PROXY": url,
        "http_proxy": url,
        "https_proxy": url,
        "NO_PROXY": no_proxy,
        "no_proxy": no_proxy,
    }


# --------------------------------------------------------------------------- #
# Network internality verification (F3 — the deny primitive must be real).
# --------------------------------------------------------------------------- #

_Runner = Callable[..., "subprocess.CompletedProcess[str]"]


def network_is_internal(
    name: str,
    *,
    live_inspect: bool = True,
    runner: _Runner | None = None,
) -> bool:
    """Return True only if podman network ``name`` is genuinely ``internal: true``.

    Fail-closed. A name in :data:`KNOWN_INTERNAL_NETWORKS` is trusted without a
    subprocess. Any OTHER name is trusted ONLY if ``live_inspect`` and
    ``podman network inspect <name> --format '{{.Internal}}'`` prints ``true`` —
    a routable bridge (``lab``, ``podman``, ``bridge``, a maliciously-named
    ``my-internal-open-net``) therefore returns False. A missing podman, a
    non-existent network, or any error → False (deny).
    """
    if not name:
        return False
    if name in KNOWN_INTERNAL_NETWORKS:
        return True
    if not live_inspect:
        return False
    run = runner or subprocess.run
    try:
        res = run(
            ["podman", "network", "inspect", name, "--format", "{{.Internal}}"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:  # pragma: no cover - env dependent
        logger.warning("network_is_internal(%s): podman inspect failed (%s); denying", name, exc)
        return False
    if res.returncode != 0:
        return False
    return res.stdout.strip().lower() == "true"


# --------------------------------------------------------------------------- #
# Reconciliation from a ContainerSpec.
# --------------------------------------------------------------------------- #


def spec_enforces_egress_deny(
    spec: ContainerSpec,
    *,
    live_verify: bool = False,
    runner: _Runner | None = None,
) -> bool:
    """True if ``spec``'s network block genuinely enforces deny-by-default.

    Enforcement requires ``network.default: deny`` AND, when an allowlist is
    present, membership of a network that is *actually* ``internal: true`` — not
    merely a non-empty ``podman_network`` name (F3). By default (``live_verify=
    False``) only :data:`KNOWN_INTERNAL_NETWORKS` names pass, so a spec naming a
    routable bridge fails the pure gate. Pass ``live_verify=True`` at dispatch to
    additionally accept a network a live ``podman network inspect`` confirms is
    internal. A ``default: deny`` spec with *no* allowlist gets ``--network none``
    and is always fine.
    """
    if spec.network_default != "deny":
        return False
    if not spec.allowed_hosts:
        return True  # --network none path
    if not spec.podman_network:
        return False
    return network_is_internal(spec.podman_network, live_inspect=live_verify, runner=runner)


def assert_spec_egress_enforced(
    spec: ContainerSpec,
    *,
    live_verify: bool = True,
    runner: _Runner | None = None,
) -> None:
    """Raise :class:`EgressPolicyError` unless ``spec`` fails CLOSED on egress.

    The dispatch/runtime guard (F3 + F4). Refuses:

    * ``network.default: allow`` — open, unaudited egress;
    * ``deny`` + an allowlist whose ``podman_network`` is not verifiably
      ``internal: true`` (a routable bridge would give a direct off-box route
      that ``HTTPS_PROXY`` cannot contain — raw sockets bypass it).

    ``deny`` + no allowlist (``--network none``) passes.
    """
    if spec.network_default == "allow":
        raise EgressPolicyError(
            f"{spec.name}: network.default=allow gives open, unaudited egress — refused. "
            "A containerized agent must be deny-by-default on an internal network."
        )
    if spec.allowed_hosts and not spec.podman_network:
        raise EgressPolicyError(
            f"{spec.name}: network.default=deny with an allowlist but no podman_network — "
            "the deny is inert (DNS-restricted, not L3). Join lab-egress-internal."
        )
    if spec.allowed_hosts and not network_is_internal(
        spec.podman_network or "", live_inspect=live_verify, runner=runner
    ):
        raise EgressPolicyError(
            f"{spec.name}: podman_network={spec.podman_network!r} is not verifiably "
            "internal:true (podman network inspect). A routable network gives a DIRECT "
            "off-box route that the proxy cannot contain — refused (fail-closed)."
        )


def policy_from_spec(
    spec: ContainerSpec,
    *,
    live_verify: bool = False,
    runner: _Runner | None = None,
) -> EgressPolicy:
    """Reconcile a :class:`ContainerSpec` into an :class:`EgressPolicy`.

    The policy's ``agent_id`` is the spec name; its allowlist is the spec's
    ``network.allowed_hosts``. Raises if the spec does not actually enforce
    deny-by-default (so a caller can't derive a policy from an inert or routable
    posture).
    """
    if not spec_enforces_egress_deny(spec, live_verify=live_verify, runner=runner):
        raise EgressPolicyError(
            f"{spec.name}: network block does not enforce deny-by-default "
            "(need network.default=deny + a verifiably internal podman_network). "
            "Refusing to derive an egress policy from an inert/routable posture."
        )
    return EgressPolicy(
        agent_id=spec.name,
        default=spec.network_default,
        allowed_hosts=tuple(spec.allowed_hosts),
    )


def parse_allowlist_hosts(text: str) -> tuple[str, ...]:
    """Parse an ``authorized_domains.txt``-style allowlist body into hosts.

    One host per line, squid ``dstdomain`` semantics (a leading dot matches
    subdomains). ``#`` starts a comment (whole-line or inline); blank lines are
    ignored; any trailing squid options after the host token are dropped. Order
    is preserved and duplicates removed.
    """
    hosts: list[str] = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        host = line.split()[0]
        if host not in hosts:
            hosts.append(host)
    return tuple(hosts)


def policy_from_allowlist_file(
    agent_id: str,
    path: str | Path,
    *,
    default: EgressDecisionKind = "deny",
) -> EgressPolicy:
    """Reconcile a legacy ``authorized_domains.txt`` file into an :class:`EgressPolicy`.

    Bridges the pre-per-agent global allowlist (the single
    ``/etc/squid/authorized_domains.txt`` the deployed proxy still enforces for
    the web-operator) into the per-agent enforcement type, so its declared hosts
    can be rendered as an agent-scoped squid ACL by :func:`render_squid_config`
    (deny-by-default, one allow rule for ``agent_id``) instead of a shared
    ``http_access allow authed authorized_domains`` rule that every agent hits.
    """
    text = Path(path).read_text(encoding="utf-8")
    return EgressPolicy(
        agent_id=agent_id, default=default, allowed_hosts=parse_allowlist_hosts(text)
    )


# --------------------------------------------------------------------------- #
# Per-agent proxy credentials (F1 — distinct secret per agent, not a shared one).
# --------------------------------------------------------------------------- #


def agent_secret_env_var(agent_id: str) -> str:
    """The per-agent env var name a distinct proxy secret is read from.

    Distinct per agent (``LAB_EGRESS_PROXY_SECRET_<AGENT>``), so injecting one
    agent's secret can never authenticate as another. This is the override the
    ``lab-dispatch`` wrapper / CI use; the durable source is the tokens file.
    """
    tok = "".join(c if c.isalnum() else "_" for c in agent_id).upper()
    return f"LAB_EGRESS_PROXY_SECRET_{tok}"


def cs_secret_name(agent_id: str) -> str:
    """The ``cs`` secret name holding this agent's distinct proxy token."""
    return f"lab-egress-proxy-{agent_id}"


def _agent_tokens_path() -> Path:
    return Path(os.environ.get("LAB_EGRESS_TOKENS_FILE", _DEFAULT_AGENT_TOKENS_FILE))


def resolve_agent_credential(
    agent_id: str,
    *,
    env: Mapping[str, str] | None = None,
    tokens_file: str | Path | None = None,
) -> str | None:
    """Resolve THIS agent's distinct proxy secret, or None if unprovisioned.

    Lookup order (both are per-agent — never a single shared token):

    1. env var :func:`agent_secret_env_var` (explicit override; tests / CI);
    2. the 0600 tokens file (``{agent_id: token}``) minted by the passwd
       generator, keyed by ``agent_id``.

    Returns None if neither provides a secret — the caller must then treat the
    agent's off-box hosts as UNREACHABLE (fail-closed), never fall back to a
    shared token.
    """
    environ = env if env is not None else os.environ
    val = environ.get(agent_secret_env_var(agent_id), "").strip()
    if val:
        return val
    path = Path(tokens_file) if tokens_file is not None else _agent_tokens_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(data, dict):
        tok = data.get(agent_id)
        if isinstance(tok, str) and tok.strip():
            return tok.strip()
    return None


def render_ncsa_passwd(hashed_credentials: Mapping[str, str]) -> str:
    """Format a squid ``basic_ncsa_auth`` passwd file from PRE-HASHED secrets.

    ``hashed_credentials`` maps ``agent_id -> crypt(3) hash`` (e.g. ``$6$...``
    from ``openssl passwd -6``). The hashing lives in the generator script; this
    stays pure/deterministic (and never touches plaintext) so it is unit-testable.
    One ``user:hash`` line per agent, sorted for stable output.
    """
    lines = []
    for user in sorted(hashed_credentials):
        h = hashed_credentials[user]
        if ":" in user or "\n" in user or "\n" in h:
            raise EgressPolicyError(f"invalid passwd entry for user {user!r}")
        lines.append(f"{user}:{h}")
    return "\n".join(lines) + ("\n" if lines else "")


# --------------------------------------------------------------------------- #
# Bundle <-> spec egress equality (F2 — declare == enforce, not subset).
# --------------------------------------------------------------------------- #


def normalize_external_hosts(hosts: tuple[str, ...] | list[str]) -> frozenset[str]:
    """The set of off-box hosts in ``hosts``, normalized for equality compare.

    Lowercased; the leading dot (subdomain marker) is significant and kept, so
    ``.github.com`` (a wildcard grant) is a DIFFERENT claim from ``github.com``
    (exact host). On-bridge names and IP literals are dropped.
    """
    return frozenset(h.strip().lower() for h in hosts if is_external_host(h))


def egress_sets_equal(declared: tuple[str, ...], enforced: tuple[str, ...]) -> bool:
    """True iff the declared and enforced off-box host sets are EQUAL (F2)."""
    return normalize_external_hosts(declared) == normalize_external_hosts(enforced)


# --------------------------------------------------------------------------- #
# Audit trail.
# --------------------------------------------------------------------------- #


def _audit_log_path() -> Path:
    return Path(os.environ.get("LAB_EGRESS_AUDIT_LOG", _DEFAULT_AUDIT_LOG))


@dataclass(frozen=True)
class EgressAuditRecord:
    """One audited egress decision — from the proxy log or a policy check."""

    ts: float
    agent_id: str
    host: str
    decision: EgressDecisionKind
    source: str  # "proxy" | "policy"
    method: str = ""
    port: int | None = None
    http_status: int | None = None
    squid_status: str = ""
    extra: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, object]:
        d: dict[str, object] = {
            "ts": self.ts,
            "ts_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.ts)),
            "agent_id": self.agent_id,
            "host": self.host,
            "decision": self.decision,
            "source": self.source,
        }
        if self.method:
            d["method"] = self.method
        if self.port is not None:
            d["port"] = self.port
        if self.http_status is not None:
            d["http_status"] = self.http_status
        if self.squid_status:
            d["squid_status"] = self.squid_status
        if self.extra:
            d["extra"] = self.extra
        return d


def audit_egress_decision(record: EgressAuditRecord) -> None:
    """Append ``record`` as one JSON line to the egress-audit trail.

    Fail-soft: an audit-write error is logged, never raised — a broken audit
    disk must not take down the run (the deny still happened at the proxy).
    """
    path = _audit_log_path()
    try:
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record.as_dict(), sort_keys=True) + "\n")
    except OSError as exc:  # pragma: no cover - disk-failure path
        logger.warning("egress-audit write failed (%s): %s", path, exc)


def _parse_target(target: str) -> tuple[str, int | None]:
    """Split a squid request target into (host, port).

    Handles ``CONNECT host:443`` (bare authority) and ``http://host:80/path``.
    """
    t = target.strip()
    if "://" in t:
        t = t.split("://", 1)[1]
    # Strip any path.
    authority = t.split("/", 1)[0]
    if ":" in authority and not authority.startswith("["):
        host, _, port_s = authority.rpartition(":")
        try:
            return host, int(port_s)
        except ValueError:
            return authority, None
    return authority, None


def parse_squid_audit_line(line: str) -> EgressAuditRecord | None:
    """Parse one squid ``egress_audit`` access-log line into a record.

    Logformat (see ``_AUDIT_LOGFORMAT``):
        ``epoch.ms client_ip "auth_user" method target http_status bytes Ss:Sh``

    A ``TCP_DENIED`` squid status (or an HTTP 403) is recorded as
    ``decision="deny"`` — this is the blocked-egress-attempt audit record.
    Returns ``None`` for a blank / unparseable line (fail-soft).
    """
    raw = line.strip()
    if not raw:
        return None
    # Extract the quoted auth_user first so it can't be split on internal spaces.
    try:
        pre, rest = raw.split('"', 1)
        user, post = rest.split('"', 1)
    except ValueError:
        return None
    pre_parts = pre.split()
    post_parts = post.split()
    if len(pre_parts) < 2 or len(post_parts) < 4:
        return None
    try:
        ts = float(pre_parts[0])
    except ValueError:
        return None
    method = post_parts[0]
    target = post_parts[1]
    try:
        http_status: int | None = int(post_parts[2])
    except ValueError:
        http_status = None
    squid_status = post_parts[4] if len(post_parts) >= 5 else ""
    host, port = _parse_target(target)
    denied = "TCP_DENIED" in squid_status or http_status == 403
    agent = user if user and user != "-" else "-"
    return EgressAuditRecord(
        ts=ts,
        agent_id=agent,
        host=host,
        decision="deny" if denied else "allow",
        source="proxy",
        method=method,
        port=port,
        http_status=http_status,
        squid_status=squid_status,
    )


def ingest_squid_audit_log(log_path: str | Path) -> list[EgressAuditRecord]:
    """Parse a squid ``egress_audit`` access log into structured audit records.

    Every parsed line is also appended to the JSONL egress-audit trail via
    :func:`audit_egress_decision`, so proxy denials land in the same trail as
    policy-side decisions. Returns the records (denials included).
    """
    records: list[EgressAuditRecord] = []
    p = Path(log_path)
    if not p.exists():
        return records
    for line in p.read_text(encoding="utf-8").splitlines():
        rec = parse_squid_audit_line(line)
        if rec is None:
            continue
        records.append(rec)
        audit_egress_decision(rec)
    return records
