"""Unit tests for `lab.platform.egress_policy` — per-agent egress allowlist.

These prove the *enforcement config* (squid per-user ACLs + deny-by-default)
and the audit path. The live end-to-end proof (a real squid actually blocking a
non-allowlisted host while relaying an allowlisted one) is documented in the
task report; here we model the same verdicts with :func:`evaluate`, which
mirrors the squid ``dstdomain`` semantics the generated config uses.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from lab.platform.container_spec import ContainerSpec, load_spec
from lab.platform.egress_policy import (
    EgressAuditRecord,
    EgressPolicy,
    EgressPolicyError,
    agent_secret_env_var,
    assert_config_enforces_per_agent_deny,
    assert_spec_egress_enforced,
    audit_egress_decision,
    config_enforcement_violations,
    egress_sets_equal,
    evaluate,
    ingest_squid_audit_log,
    is_external_host,
    network_is_internal,
    normalize_external_hosts,
    parse_allowlist_hosts,
    parse_squid_audit_line,
    policy_from_allowlist_file,
    policy_from_spec,
    proxy_env,
    render_ncsa_passwd,
    render_squid_config,
    resolve_agent_credential,
    spec_enforces_egress_deny,
)

# The exact inert form the deployed proxy still runs (ADR-052 global allowlist):
# one shared user, one shared dstdomain file, one allow rule for every authed agent.
_LEGACY_GLOBAL_CONFIG = """
http_port 3128
acl SSL_ports port 443
acl Safe_ports port 443
acl CONNECT method CONNECT
acl authorized_domains dstdomain "/etc/squid/authorized_domains.txt"
auth_param basic program /usr/lib/squid/basic_ncsa_auth /etc/squid/passwd
acl authed proxy_auth REQUIRED
http_access deny !Safe_ports
http_access deny CONNECT !SSL_ports
http_access allow authed authorized_domains
http_access deny all
"""


def _spec(**over: object) -> ContainerSpec:
    base: dict[str, object] = {
        "name": "a",
        "description": "",
        "image_ref": "x:1",
        "image_digest": None,
        "runtime_name": "runsc",
        "runtime_flags": (),
        "security_opts": (),
        "user": "10001:10001",
        "workdir": "/workspace",
        "network_default": "deny",
        "allowed_hosts": ("api.github.com",),
        "mounts": (),
        "podman_network": "lab-egress-internal",
    }
    base.update(over)
    return ContainerSpec(**base)  # type: ignore[arg-type]


def _fake_runner(internal: bool, *, rc: int = 0) -> Callable[..., subprocess.CompletedProcess[str]]:
    def run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            argv, rc, stdout=("true" if internal else "false"), stderr=""
        )

    return run


# --------------------------------------------------------------------------- #
# host classification
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("host", "external"),
    [
        ("api.github.com", True),
        (".githubusercontent.com", True),
        ("example.co.uk", True),
        ("lab-litellm", False),  # on-bridge service name (no dot)
        ("lab-pg", False),
        ("localhost", False),
        ("127.0.0.1", False),  # IP literal — internal net can't route it off-box
        ("100.64.0.10", False),
        ("::1", False),
    ],
)
def test_is_external_host(host: str, external: bool) -> None:
    assert is_external_host(host) is external


# --------------------------------------------------------------------------- #
# pure decision function (deny-by-default + dstdomain semantics)
# --------------------------------------------------------------------------- #


def test_evaluate_deny_by_default() -> None:
    p = EgressPolicy(agent_id="a", allowed_hosts=("api.github.com",))
    assert evaluate(p, "api.github.com").allowed
    d = evaluate(p, "pypi.org")
    assert not d.allowed
    assert d.kind == "deny"
    assert "deny-by-default" in d.reason


def test_evaluate_subdomain_leading_dot() -> None:
    p = EgressPolicy(agent_id="a", allowed_hosts=(".github.com",))
    assert evaluate(p, "api.github.com").allowed
    assert evaluate(p, "github.com").allowed
    assert not evaluate(p, "github.com.evil.com").allowed  # not a real subdomain


def test_evaluate_exact_match_not_subdomain() -> None:
    p = EgressPolicy(agent_id="a", allowed_hosts=("github.com",))
    assert evaluate(p, "github.com").allowed
    # a plain (no leading dot) entry does NOT grant subdomains
    assert not evaluate(p, "api.github.com").allowed


def test_policy_requires_agent_id() -> None:
    with pytest.raises(EgressPolicyError):
        EgressPolicy(agent_id="  ")


def test_external_hosts_property_filters_and_sorts() -> None:
    p = EgressPolicy(
        agent_id="a",
        allowed_hosts=("lab-pg", "b.example.com", "a.example.com", "localhost", "127.0.0.1"),
    )
    assert p.external_hosts == ("a.example.com", "b.example.com")


# --------------------------------------------------------------------------- #
# enforcement config generation (the security-load-bearing shape)
# --------------------------------------------------------------------------- #


def test_render_squid_config_is_deny_by_default_per_agent() -> None:
    a = EgressPolicy(agent_id="agent-a", allowed_hosts=("api.github.com", "lab-pg"))
    b = EgressPolicy(agent_id="agent-b", allowed_hosts=("pypi.org",))
    cfg = render_squid_config((a, b))

    # Every request must authenticate.
    assert "acl authed proxy_auth REQUIRED" in cfg
    # Per-agent identity ACLs (proxy user == agent id).
    assert "acl user_agent-a proxy_auth agent-a" in cfg
    assert "acl user_agent-b proxy_auth agent-b" in cfg
    # Per-agent destination ACLs carry ONLY that agent's external hosts.
    assert "acl dom_agent-a dstdomain api.github.com" in cfg
    assert "acl dom_agent-b dstdomain pypi.org" in cfg
    # On-bridge service names never enter the proxy allowlist.
    assert "lab-pg" not in cfg.split("dstdomain", 1)[1].split("\n", 1)[0]
    # One allow rule per agent, tying user -> its own domains.
    assert "http_access allow user_agent-a dom_agent-a" in cfg
    assert "http_access allow user_agent-b dom_agent-b" in cfg
    # b's hosts are NOT reachable by a's allow rule (no cross grant).
    assert "http_access allow user_agent-a dom_agent-b" not in cfg
    # Terminates in an explicit deny.
    assert cfg.rstrip().endswith("shutdown_lifetime 5 seconds") or "http_access deny all" in cfg
    assert "http_access deny all" in cfg
    # The deny-all comes AFTER all the per-agent allow rules.
    assert cfg.index("http_access deny all") > cfg.index("http_access allow user_agent-b")


def test_render_squid_config_dedupes_overlapping_dstdomain() -> None:
    # Squid FATALs on `.github.com` + `github.com` in one ACL ("subdomain of").
    # The generator must emit a squid-safe list: the dotted entry subsumes the
    # bare one and any covered subdomain.
    p = EgressPolicy(
        agent_id="a", allowed_hosts=(".github.com", "github.com", "api.github.com", "pypi.org")
    )
    cfg = render_squid_config((p,))
    dom_line = next(ln for ln in cfg.splitlines() if ln.startswith("acl dom_a dstdomain"))
    entries = dom_line.split("dstdomain", 1)[1].split()
    assert ".github.com" in entries
    assert "github.com" not in entries  # subsumed by .github.com
    assert "api.github.com" not in entries  # subsumed by .github.com
    assert "pypi.org" in entries


def test_render_squid_config_rejects_allow_default() -> None:
    # An open-egress agent has no place behind the chokepoint.
    p = EgressPolicy(agent_id="open", default="allow", allowed_hosts=())
    with pytest.raises(EgressPolicyError):
        render_squid_config((p,))


def test_render_squid_config_rejects_duplicate_agent() -> None:
    a = EgressPolicy(agent_id="dup", allowed_hosts=("a.com",))
    b = EgressPolicy(agent_id="dup", allowed_hosts=("b.com",))
    with pytest.raises(EgressPolicyError):
        render_squid_config((a, b))


def test_render_squid_config_agent_without_external_hosts_gets_no_allow() -> None:
    # An agent that reaches only on-bridge services gets NO allow rule — it can
    # authenticate but the proxy relays nothing off-box for it.
    p = EgressPolicy(agent_id="internal-only", allowed_hosts=("lab-pg", "lab-litellm"))
    cfg = render_squid_config((p,))
    assert "http_access allow user_internal-only" not in cfg
    assert "http_access deny all" in cfg


# --------------------------------------------------------------------------- #
# proxy env injection
# --------------------------------------------------------------------------- #


def test_proxy_env_routes_off_box_and_bypasses_bridge() -> None:
    p = EgressPolicy(agent_id="agent-a", allowed_hosts=("api.github.com", "lab-pg"))
    env = proxy_env(p, "s3cr3t")
    assert env["HTTPS_PROXY"] == "http://agent-a:s3cr3t@lab-web-egress:3128"
    assert env["HTTP_PROXY"] == env["HTTPS_PROXY"]
    # On-bridge names bypass the proxy; off-box names do NOT appear in NO_PROXY.
    assert "lab-pg" in env["NO_PROXY"]
    assert "lab-web-egress" in env["NO_PROXY"]
    assert "api.github.com" not in env["NO_PROXY"]


# --------------------------------------------------------------------------- #
# reconciliation from a real ContainerSpec
# --------------------------------------------------------------------------- #


def test_policy_from_real_spec_enforces() -> None:
    spec = load_spec("conf/agents/text-only-litellm-with-lab.yaml")
    assert spec_enforces_egress_deny(spec)
    policy = policy_from_spec(spec)
    assert policy.agent_id == "text-only-litellm-with-lab"
    assert policy.default == "deny"
    # This spec reaches only on-bridge services, so no external egress hosts.
    assert policy.external_hosts == ()


def test_container_spec_refuses_the_inert_posture() -> None:
    # The exfiltration posture this project closes: default=deny + an allowlist
    # but NO internal network. ContainerSpec's own __post_init__ refuses to even
    # construct it — the primitive the enforcement helper relies on.
    from lab.platform.container_spec import ContainerSpec, ContainerSpecError

    with pytest.raises(ContainerSpecError):
        ContainerSpec(
            name="inert",
            description="",
            image_ref="x:1",
            image_digest=None,
            runtime_name="runsc",
            runtime_flags=(),
            security_opts=(),
            user="10001:10001",
            workdir="/workspace",
            network_default="deny",
            allowed_hosts=("api.github.com",),
            mounts=(),
            podman_network=None,  # <-- inert: no internal network
        )


def test_policy_from_spec_refuses_non_enforcing_spec() -> None:
    # A network_default=allow spec does not enforce deny-by-default; deriving an
    # egress policy from it must fail (can't build a chokepoint from open egress).
    from lab.platform.container_spec import ContainerSpec

    open_spec = ContainerSpec(
        name="open",
        description="",
        image_ref="x:1",
        image_digest=None,
        runtime_name="runsc",
        runtime_flags=(),
        security_opts=(),
        user="10001:10001",
        workdir="/workspace",
        network_default="allow",
        allowed_hosts=("api.github.com",),
        mounts=(),
        podman_network="lab-egress-internal",
    )
    assert not spec_enforces_egress_deny(open_spec)
    with pytest.raises(EgressPolicyError):
        policy_from_spec(open_spec)


# --------------------------------------------------------------------------- #
# audit — blocked attempts are recorded
# --------------------------------------------------------------------------- #


def test_parse_squid_denied_line() -> None:
    # epoch.ms client "user" method target status bytes Ss:Sh
    line = '1721600000.123 10.0.0.5 "agent-a" CONNECT pypi.org:443 403 0 TCP_DENIED:HIER_NONE'
    rec = parse_squid_audit_line(line)
    assert rec is not None
    assert rec.agent_id == "agent-a"
    assert rec.host == "pypi.org"
    assert rec.port == 443
    assert rec.decision == "deny"
    assert rec.http_status == 403
    assert "TCP_DENIED" in rec.squid_status


def test_parse_squid_allowed_line() -> None:
    line = '1721600001.000 10.0.0.5 "agent-a" CONNECT api.github.com:443 200 5120 TCP_TUNNEL:HIER_DIRECT'
    rec = parse_squid_audit_line(line)
    assert rec is not None
    assert rec.decision == "allow"
    assert rec.host == "api.github.com"


def test_parse_squid_http_target() -> None:
    line = (
        '1721600002.000 10.0.0.5 "agent-b" GET http://example.com:80/x 403 0 TCP_DENIED:HIER_NONE'
    )
    rec = parse_squid_audit_line(line)
    assert rec is not None
    assert rec.host == "example.com"
    assert rec.port == 80
    assert rec.decision == "deny"


def test_parse_blank_line_is_none() -> None:
    assert parse_squid_audit_line("") is None
    assert parse_squid_audit_line("   ") is None


def test_audit_decision_appends_jsonl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    log = tmp_path / "egress-audit.jsonl"
    monkeypatch.setenv("LAB_EGRESS_AUDIT_LOG", str(log))
    rec = EgressAuditRecord(
        ts=1721600000.0,
        agent_id="agent-a",
        host="pypi.org",
        decision="deny",
        source="proxy",
        method="CONNECT",
        port=443,
        http_status=403,
        squid_status="TCP_DENIED:HIER_NONE",
    )
    audit_egress_decision(rec)
    rows = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(rows) == 1
    assert rows[0]["decision"] == "deny"
    assert rows[0]["agent_id"] == "agent-a"
    assert rows[0]["host"] == "pypi.org"
    assert rows[0]["ts_iso"].endswith("Z")


def test_ingest_squid_log_records_denials(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    access = tmp_path / "access.log"
    access.write_text(
        '1721600000.1 10.0.0.5 "agent-a" CONNECT pypi.org:443 403 0 TCP_DENIED:HIER_NONE\n'
        '1721600001.2 10.0.0.5 "agent-a" CONNECT api.github.com:443 200 10 TCP_TUNNEL:HIER_DIRECT\n'
        "\n",  # blank line tolerated
        encoding="utf-8",
    )
    audit = tmp_path / "egress-audit.jsonl"
    monkeypatch.setenv("LAB_EGRESS_AUDIT_LOG", str(audit))
    recs = ingest_squid_audit_log(access)
    assert len(recs) == 2
    denials = [r for r in recs if r.decision == "deny"]
    assert len(denials) == 1
    assert denials[0].host == "pypi.org"
    # every parsed record also landed in the JSONL trail
    assert len(audit.read_text().splitlines()) == 2


# --------------------------------------------------------------------------- #
# F3 — the deny primitive is actually verified (internal:true, not name-nonempty)
# --------------------------------------------------------------------------- #


def test_network_is_internal_known_set_no_subprocess() -> None:
    # A known-internal net is trusted without a podman call (runner would raise).
    def _boom(*a, **k):  # type: ignore[no-untyped-def]
        raise AssertionError("must not shell out for a known-internal network")

    assert network_is_internal("lab-egress-internal", runner=_boom) is True


def test_network_is_internal_live_inspect_true_false() -> None:
    assert network_is_internal("some-net", runner=_fake_runner(internal=True)) is True
    assert network_is_internal("some-net", runner=_fake_runner(internal=False)) is False
    # inspect failure -> deny (fail closed)
    assert network_is_internal("some-net", runner=_fake_runner(internal=True, rc=1)) is False


def test_network_is_internal_substring_heuristic_not_used() -> None:
    # `my-internal-open-net` must NOT pass on its name — only a live inspect saying
    # internal:true would, and here the (fake) inspect says false.
    assert network_is_internal("my-internal-open-net", runner=_fake_runner(internal=False)) is False


def test_spec_enforces_pure_gate_rejects_routable_name() -> None:
    # Pure gate (no live verify): only KNOWN_INTERNAL_NETWORKS names pass, so a
    # spec naming a routable bridge fails without any podman call.
    routable = _spec(podman_network="lab")
    assert spec_enforces_egress_deny(routable, live_verify=False) is False
    internal = _spec(podman_network="lab-egress-internal")
    assert spec_enforces_egress_deny(internal, live_verify=False) is True


def test_assert_spec_egress_enforced_refuses_routable_network() -> None:
    routable = _spec(podman_network="lab")
    with pytest.raises(EgressPolicyError, match="not verifiably internal"):
        # live inspect reports false for the routable net
        assert_spec_egress_enforced(routable, runner=_fake_runner(internal=False))


def test_assert_spec_egress_enforced_refuses_allow_default() -> None:
    with pytest.raises(EgressPolicyError, match="open, unaudited egress"):
        assert_spec_egress_enforced(_spec(network_default="allow"))


def test_assert_spec_egress_enforced_passes_known_internal() -> None:
    # No runner needed — known-internal net.
    assert_spec_egress_enforced(_spec(), live_verify=True)


def test_assert_spec_egress_enforced_deny_no_allowlist_ok() -> None:
    assert_spec_egress_enforced(_spec(allowed_hosts=(), podman_network=None))


def test_policy_from_spec_pure_gate_rejects_routable() -> None:
    with pytest.raises(EgressPolicyError):
        policy_from_spec(_spec(podman_network="lab"))  # not known-internal


# --------------------------------------------------------------------------- #
# F1 — DISTINCT per-agent secret (never a single shared token)
# --------------------------------------------------------------------------- #


def test_agent_secret_env_var_is_per_agent() -> None:
    assert agent_secret_env_var("web-operator") == "LAB_EGRESS_PROXY_SECRET_WEB_OPERATOR"
    # distinct agents -> distinct env var names (can't inject one as another)
    assert agent_secret_env_var("agent-a") != agent_secret_env_var("agent-b")


def test_resolve_credential_env_override_per_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(agent_secret_env_var("agent-a"), "secret-A")
    monkeypatch.setenv(agent_secret_env_var("agent-b"), "secret-B")
    assert resolve_agent_credential("agent-a") == "secret-A"
    assert resolve_agent_credential("agent-b") == "secret-B"
    # An agent with no provisioned secret gets None — never a shared fallback.
    assert resolve_agent_credential("agent-c") is None


def test_resolve_credential_from_tokens_file(tmp_path: Path) -> None:
    tokens = tmp_path / "agent-tokens.json"
    tokens.write_text('{"agent-a": "tokA", "agent-b": "tokB"}', encoding="utf-8")
    assert resolve_agent_credential("agent-a", env={}, tokens_file=tokens) == "tokA"
    assert resolve_agent_credential("agent-b", env={}, tokens_file=tokens) == "tokB"
    assert resolve_agent_credential("agent-z", env={}, tokens_file=tokens) is None


def test_render_ncsa_passwd_one_line_per_agent() -> None:
    out = render_ncsa_passwd({"agent-b": "$6$hashB", "agent-a": "$6$hashA"})
    lines = out.splitlines()
    assert lines == ["agent-a:$6$hashA", "agent-b:$6$hashB"]  # sorted, one per agent


def test_render_ncsa_passwd_rejects_bad_user() -> None:
    with pytest.raises(EgressPolicyError):
        render_ncsa_passwd({"has:colon": "$6$x"})


# --------------------------------------------------------------------------- #
# F2 — declared egress must EQUAL enforced (not subset)
# --------------------------------------------------------------------------- #


def test_egress_sets_equal_semantics() -> None:
    assert egress_sets_equal(("api.github.com", "lab-pg"), ("api.github.com",))
    # dotted (wildcard) is a DIFFERENT claim than bare (exact)
    assert not egress_sets_equal((".github.com",), ("github.com",))
    # wide enforce vs narrow declare -> not equal
    assert not egress_sets_equal(("a.com",), ("a.com", "b.com"))


def test_normalize_external_hosts_drops_onbridge_and_ips() -> None:
    got = normalize_external_hosts(("API.GitHub.com", "lab-pg", "127.0.0.1", "localhost"))
    assert got == frozenset({"api.github.com"})


# --------------------------------------------------------------------------- #
# Legacy authorized_domains.txt -> per-agent policy bridge
# --------------------------------------------------------------------------- #


def test_parse_allowlist_hosts_strips_comments_and_dedupes() -> None:
    text = (
        "# header comment\n"
        "\n"
        ".github.com\n"
        "tls.peet.ws          # inline comment after host\n"
        ".github.com\n"  # duplicate
        "   \n"
    )
    assert parse_allowlist_hosts(text) == (".github.com", "tls.peet.ws")


def test_policy_from_allowlist_file_bridges_to_per_agent(tmp_path: Path) -> None:
    f = tmp_path / "authorized_domains.txt"
    f.write_text("# gate\n.github.com\napi.example.com\nlocalhost\n", encoding="utf-8")
    policy = policy_from_allowlist_file("web-operator", f)
    assert policy.agent_id == "web-operator"
    assert policy.default == "deny"
    # localhost is on-bridge — excluded from the off-box (proxy-requiring) set.
    assert policy.external_hosts == (".github.com", "api.example.com")


def test_rendered_config_from_allowlist_file_enforces_declared_hosts(tmp_path: Path) -> None:
    """A declared allowlist [hostA] permits hostA and denies hostB in the config."""
    f = tmp_path / "authorized_domains.txt"
    f.write_text("hostA.example.com\n", encoding="utf-8")
    policy = policy_from_allowlist_file("web-operator", f)
    cfg = render_squid_config((policy,))
    assert "acl dom_web-operator dstdomain hostA.example.com" in cfg
    assert "http_access allow user_web-operator dom_web-operator" in cfg
    # hostB was never declared -> it appears nowhere and hits the deny-all floor.
    assert "hostB.example.com" not in cfg
    assert cfg.count("http_access deny all") == 1


# --------------------------------------------------------------------------- #
# Config verification — is a DEPLOYED squid.conf the enforcing per-agent form?
# --------------------------------------------------------------------------- #


def test_legacy_global_config_is_flagged_inert() -> None:
    violations = config_enforcement_violations(_LEGACY_GLOBAL_CONFIG)
    assert violations, "legacy global-allowlist config must be flagged as inert"
    joined = " ".join(violations).lower()
    # The load-bearing reason: one shared rule for every authenticated agent.
    assert "not per-agent" in joined
    with pytest.raises(EgressPolicyError, match="does not fail closed per-agent"):
        assert_config_enforces_per_agent_deny(_LEGACY_GLOBAL_CONFIG)


def test_generated_per_agent_config_passes_verification() -> None:
    a = EgressPolicy(agent_id="agent-a", allowed_hosts=("api.github.com",))
    b = EgressPolicy(agent_id="agent-b", allowed_hosts=(".pypi.org",))
    cfg = render_squid_config((a, b))
    assert config_enforcement_violations(cfg) == []
    assert_config_enforces_per_agent_deny(cfg)  # does not raise


def test_config_missing_deny_all_is_flagged() -> None:
    cfg = (
        "acl user_a proxy_auth agent-a\n"
        "acl dom_a dstdomain api.github.com\n"
        "http_access allow user_a dom_a\n"
    )
    violations = config_enforcement_violations(cfg)
    assert any("deny all" in v for v in violations)


def test_config_allow_all_is_flagged() -> None:
    cfg = "acl a proxy_auth agent-a\nhttp_access allow all\nhttp_access deny all\n"
    assert any("allow-all" in v for v in config_enforcement_violations(cfg))


def test_config_wildcard_auth_allow_is_flagged() -> None:
    cfg = (
        "acl authed proxy_auth REQUIRED\n"
        "acl dom dstdomain api.github.com\n"
        "http_access allow authed dom\n"
        "http_access deny all\n"
    )
    violations = config_enforcement_violations(cfg)
    assert any("not per-agent" in v for v in violations)
