"""Tests for the Agent-System Bundle manifest (ADR-079, ``lab.heddle.bundle``).

Distinct from ``test_bundle.py``, which covers the *replay* bundle
(``lab.heddle.runs.bundle`` / ``heddle-bundle/1``).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from lab.heddle.bundle import (
    BUNDLE_SCHEMA,
    AgentSystemBundle,
    BodyRef,
    BundleValidationError,
    Certificate,
    CompositionRef,
    ContainerRef,
    ModelPolicy,
    ToolGrant,
    compute_digest,
)

_CREATED = datetime(2026, 7, 21, 12, 0, 0, tzinfo=UTC)


def _minimal(**overrides: Any) -> AgentSystemBundle:
    """A sealed, tool-free Bundle; ``overrides`` replace top-level fields before sealing."""
    fields: dict[str, Any] = {
        "name": "assistant",
        "version": 1,
        "created_at": _CREATED,
        "body": BodyRef(name="coder", version="0.4"),
        "model": ModelPolicy(default="qwen3-coder-30b"),
    }
    fields.update(overrides)
    return AgentSystemBundle.declare(**fields)


# --------------------------------------------------------------------------- #
# Content addressing
# --------------------------------------------------------------------------- #


def test_declare_seals_a_stable_content_address() -> None:
    a = _minimal()
    b = _minimal()
    assert a.digest is not None
    assert a.digest.startswith("sha256:")
    assert a.digest == b.digest, "identical bindings must produce identical digests"
    assert a.digest == compute_digest(a)


def test_digest_changes_with_any_binding() -> None:
    base = _minimal()
    renamed = _minimal(name="other-assistant")
    reversioned = _minimal(version=2)
    assert renamed.digest != base.digest
    assert reversioned.digest != base.digest


def test_verify_digest_detects_tampering() -> None:
    sealed = _minimal()
    # Mutate a field but keep the old digest — the classic tamper.
    tampered = sealed.model_copy(update={"name": "evil-twin"})
    with pytest.raises(BundleValidationError, match="modified after sealing"):
        tampered.verify_digest()


def test_unsealed_bundle_will_not_verify() -> None:
    unsealed = AgentSystemBundle(
        name="x",
        version=1,
        created_at=_CREATED,
        body=BodyRef(name="coder"),
        model=ModelPolicy(default="m"),
    )
    assert unsealed.digest is None
    with pytest.raises(BundleValidationError, match="unsealed"):
        unsealed.verify_digest()


# --------------------------------------------------------------------------- #
# Serialization
# --------------------------------------------------------------------------- #


def test_json_roundtrip_reverifies_digest() -> None:
    original = _minimal()
    restored = AgentSystemBundle.from_json(original.to_json())
    assert restored == original
    assert restored.digest == original.digest


def test_on_disk_keys_use_aliases() -> None:
    raw = _minimal(rollback="sha256:deadbeef").to_json()
    assert f'"schema": "{BUNDLE_SCHEMA}"' in raw
    assert '"rollback": "sha256:deadbeef"' in raw
    assert '"schema_id"' not in raw  # the python attr name must not leak to disk


def test_from_file_roundtrip(tmp_path: Path) -> None:
    original = _minimal()
    path = original.to_file(tmp_path / "bundle.json")
    assert AgentSystemBundle.from_file(path) == original


def test_from_file_missing_raises(tmp_path: Path) -> None:
    with pytest.raises(BundleValidationError, match="no such Bundle manifest"):
        AgentSystemBundle.from_file(tmp_path / "nope.json")


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #


def test_tool_surface_requires_a_container_spec() -> None:
    bundle = _minimal(tools=(ToolGrant(name="shell_exec"),))
    with pytest.raises(BundleValidationError, match="ADR-039"):
        bundle.check()


def test_tool_surface_spec_must_exist(tmp_path: Path) -> None:
    missing = _minimal(
        tools=(ToolGrant(name="shell_exec"),),
        container=ContainerRef(spec=str(tmp_path / "ghost.yaml")),
    )
    with pytest.raises(BundleValidationError, match="does not exist"):
        missing.check()

    spec = tmp_path / "coder.yaml"
    spec.write_text("image: lab-experiment:0.4\n", encoding="utf-8")
    present = _minimal(
        tools=(ToolGrant(name="shell_exec", reversibility="irreversible"),),
        container=ContainerRef(spec=str(spec)),
    )
    present.check()  # must not raise


def test_tool_surface_spec_resolves_under_spec_root(tmp_path: Path) -> None:
    (tmp_path / "conf" / "agents").mkdir(parents=True)
    (tmp_path / "conf" / "agents" / "coder.yaml").write_text("x: 1\n", encoding="utf-8")
    bundle = _minimal(
        tools=(ToolGrant(name="fs_write"),),
        container=ContainerRef(spec="conf/agents/coder.yaml"),
    )
    bundle.check(spec_root=tmp_path)  # relative spec found under root


def test_tool_free_bundle_needs_no_container() -> None:
    _minimal().check()  # no tools, no container.spec — fine


def test_composition_members_must_be_digests() -> None:
    bad = _minimal(composition=CompositionRef(members=("not-a-digest",), topology="pipeline"))
    with pytest.raises(BundleValidationError, match="not a sha256"):
        bad.check()

    ok = _minimal(composition=CompositionRef(members=("sha256:" + "a" * 64,), topology="pipeline"))
    ok.check()


def test_unknown_schema_is_rejected() -> None:
    weird = AgentSystemBundle(
        schema="agent-system-bundle/999",
        name="x",
        version=1,
        created_at=_CREATED,
        body=BodyRef(name="coder"),
        model=ModelPolicy(default="m"),
    ).seal()
    with pytest.raises(BundleValidationError, match="unknown schema"):
        weird.check()


# --------------------------------------------------------------------------- #
# Deployability (advisory — never grants deploy)
# --------------------------------------------------------------------------- #


def test_uncertified_bundle_lists_blockers() -> None:
    blockers = _minimal().deployability_blockers()
    assert any("uncertified" in b for b in blockers)
    assert any("image_digest" in b for b in blockers)


def test_certified_but_unverified_still_blocked() -> None:
    bundle = _minimal(
        certificate=Certificate(
            scoreboard_row="row-1",
            trust_level="reliable",
            eval_suite="swe-bench-verified",
            verdict="capable-but-not-deployable",
            real_drive="F-100",
        ),
        container=ContainerRef(spec="x", image_digest="sha256:" + "b" * 64),
    )
    blockers = bundle.deployability_blockers()
    assert any("need 'verified'" in b for b in blockers)


def test_fully_certified_bundle_has_no_blockers() -> None:
    bundle = _minimal(
        certificate=Certificate(
            scoreboard_row="row-2",
            trust_level="verified",
            eval_suite="swe-bench-verified",
            verdict="deployable",
            mlflow_run="mlflow:abc",
            real_drive="F-101",
        ),
        container=ContainerRef(spec="conf/agents/coder.yaml", image_digest="sha256:" + "c" * 64),
    )
    assert bundle.deployability_blockers() == []


# --------------------------------------------------------------------------- #
# Egress allowlist — first-class in the Bundle identity + tied to enforcement
# --------------------------------------------------------------------------- #


def test_egress_is_content_addressed() -> None:
    from lab.heddle.bundle import EgressPolicy

    base = _minimal()
    with_egress = _minimal(egress=EgressPolicy(allowed_hosts=("api.github.com",)))
    assert base.digest != with_egress.digest, "egress allowlist must be part of identity"
    # And re-declaring the same allowlist reproduces the digest.
    again = _minimal(egress=EgressPolicy(allowed_hosts=("api.github.com",)))
    assert with_egress.digest == again.digest


def test_egress_default_is_deny() -> None:
    b = _minimal()
    assert b.egress.default == "deny"
    assert b.egress.allowed_hosts == ()


def test_egress_roundtrips_through_json() -> None:
    from lab.heddle.bundle import EgressPolicy

    b = _minimal(egress=EgressPolicy(allowed_hosts=(".github.com", "pypi.org")))
    restored = AgentSystemBundle.from_json(b.to_json())
    assert restored.egress.allowed_hosts == (".github.com", "pypi.org")
    assert restored.digest == b.digest


def test_egress_check_requires_container_spec_for_offbox_hosts() -> None:
    from lab.heddle.bundle import EgressPolicy

    b = _minimal(egress=EgressPolicy(allowed_hosts=("api.github.com",)))
    with pytest.raises(BundleValidationError, match=r"no container\.spec"):
        b.check()


def test_egress_check_rejects_allow_default_with_hosts() -> None:
    from lab.heddle.bundle import EgressPolicy

    b = _minimal(egress=EgressPolicy(default="allow", allowed_hosts=("api.github.com",)))
    with pytest.raises(BundleValidationError, match="contradictory"):
        b.check()


def test_egress_check_ties_to_enforcing_spec(tmp_path: Path) -> None:
    from lab.heddle.bundle import EgressPolicy

    # A spec that enforces deny-by-default (internal net) AND grants the host.
    spec = tmp_path / "agent.yaml"
    spec.write_text(
        "apiVersion: lab/v1\n"
        "kind: ContainerSpec\n"
        "metadata: {name: net-agent}\n"
        "image: {name: localhost/x, tag: '1'}\n"
        "network:\n"
        "  default: deny\n"
        "  podman_network: lab-egress-internal\n"
        "  allowed_hosts: [lab-litellm, api.github.com]\n",
        encoding="utf-8",
    )
    b = _minimal(
        container=ContainerRef(spec="agent.yaml"),
        egress=EgressPolicy(allowed_hosts=("api.github.com",)),
    )
    b.check(spec_root=tmp_path)  # passes: enforced + granted


def test_egress_check_rejects_host_spec_does_not_grant(tmp_path: Path) -> None:
    from lab.heddle.bundle import EgressPolicy

    spec = tmp_path / "agent.yaml"
    spec.write_text(
        "apiVersion: lab/v1\n"
        "kind: ContainerSpec\n"
        "metadata: {name: net-agent}\n"
        "image: {name: localhost/x, tag: '1'}\n"
        "network:\n"
        "  default: deny\n"
        "  podman_network: lab-egress-internal\n"
        "  allowed_hosts: [lab-litellm]\n",  # does NOT grant api.github.com
        encoding="utf-8",
    )
    b = _minimal(
        container=ContainerRef(spec="agent.yaml"),
        egress=EgressPolicy(allowed_hosts=("api.github.com",)),
    )
    with pytest.raises(BundleValidationError, match=r"unenforced reach|does not grant"):
        b.check(spec_root=tmp_path)


def test_egress_check_refuses_declare_narrow_enforce_wide(tmp_path: Path) -> None:
    # F2: the spec ENFORCES a host the manifest does NOT declare. A subset tie
    # would pass this (declared ⊆ enforced); the equality tie must REFUSE it —
    # otherwise the content-addressed identity understates the real reach.
    from lab.heddle.bundle import EgressPolicy

    spec = tmp_path / "agent.yaml"
    spec.write_text(
        "apiVersion: lab/v1\n"
        "kind: ContainerSpec\n"
        "metadata: {name: net-agent}\n"
        "image: {name: localhost/x, tag: '1'}\n"
        "network:\n"
        "  default: deny\n"
        "  podman_network: lab-egress-internal\n"
        "  allowed_hosts: [lab-litellm, api.github.com, api.openai.com]\n",  # enforces TWO
        encoding="utf-8",
    )
    # Manifest declares only ONE of them (narrow).
    b = _minimal(
        container=ContainerRef(spec="agent.yaml"),
        egress=EgressPolicy(allowed_hosts=("api.github.com",)),
    )
    with pytest.raises(BundleValidationError, match=r"silent widening|api\.openai\.com"):
        b.check(spec_root=tmp_path)


def test_egress_check_refuses_empty_declare_wide_enforce(tmp_path: Path) -> None:
    # The extreme narrow case: manifest declares NO off-box egress, spec enforces
    # some. Must still be refused (enforcement derives from the spec).
    from lab.heddle.bundle import EgressPolicy

    spec = tmp_path / "agent.yaml"
    spec.write_text(
        "apiVersion: lab/v1\n"
        "kind: ContainerSpec\n"
        "metadata: {name: net-agent}\n"
        "image: {name: localhost/x, tag: '1'}\n"
        "network:\n"
        "  default: deny\n"
        "  podman_network: lab-egress-internal\n"
        "  allowed_hosts: [lab-litellm, api.github.com]\n",
        encoding="utf-8",
    )
    b = _minimal(
        container=ContainerRef(spec="agent.yaml"),
        egress=EgressPolicy(),  # declares nothing off-box
    )
    with pytest.raises(BundleValidationError, match="silent widening"):
        b.check(spec_root=tmp_path)


def test_egress_policy_bridge_to_platform() -> None:
    from lab.heddle.bundle import EgressPolicy

    from lab.platform.egress_policy import EgressPolicy as PlatformEgressPolicy

    b = _minimal(egress=EgressPolicy(allowed_hosts=("api.github.com",)))
    policy = b.egress_policy()
    assert isinstance(policy, PlatformEgressPolicy)
    assert policy.agent_id == "assistant"
    assert policy.external_hosts == ("api.github.com",)
