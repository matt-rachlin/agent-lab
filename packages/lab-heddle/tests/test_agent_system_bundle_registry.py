"""Tests for the Bundle lifecycle registry + deploy-gap-#3 enforcement (ADR-079 §2/§6)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from lab.heddle.bundle import (
    AgentSystemBundle,
    BodyRef,
    BundleValidationError,
    Certificate,
    ContainerRef,
    ModelPolicy,
)
from lab.heddle.bundle.registry import BundleRegistry, RegistryError

_AT = datetime(2026, 7, 21, 12, 0, 0, tzinfo=UTC)


def _bundle(**overrides: Any) -> AgentSystemBundle:
    fields: dict[str, Any] = {
        "name": "assistant",
        "version": 1,
        "created_at": _AT,
        "body": BodyRef(name="coder"),
        "model": ModelPolicy(default="m"),
    }
    fields.update(overrides)
    return AgentSystemBundle.declare(**fields)


def _deployable_bundle(**overrides: Any) -> AgentSystemBundle:
    """A Bundle whose manifest clears every deployability blocker."""
    base: dict[str, Any] = {
        "certificate": Certificate(
            scoreboard_row="row-1",
            trust_level="verified",
            eval_suite="swe-bench-verified",
            verdict="deployable",
            real_drive="F-101",
        ),
        "container": ContainerRef(spec="conf/agents/coder.yaml", image_digest="sha256:" + "c" * 64),
    }
    base.update(overrides)
    return _bundle(**base)


def test_register_is_idempotent(tmp_path: Path) -> None:
    reg = BundleRegistry(root=tmp_path)
    b = _bundle()
    first = reg.register(b, at=_AT)
    second = reg.register(b, at=_AT)
    assert first.state == "declared"
    assert first == second
    assert len(reg.list()) == 1


def test_register_refuses_unsealed(tmp_path: Path) -> None:
    reg = BundleRegistry(root=tmp_path)
    unsealed = AgentSystemBundle(
        name="x", version=1, created_at=_AT, body=BodyRef(name="c"), model=ModelPolicy(default="m")
    )
    with pytest.raises(BundleValidationError, match="unsealed"):
        reg.register(unsealed)


def test_promote_unknown_digest_raises(tmp_path: Path) -> None:
    reg = BundleRegistry(root=tmp_path)
    with pytest.raises(RegistryError, match="not registered"):
        reg.promote("sha256:" + "0" * 64, "certified")


def test_certify_requires_a_certificate(tmp_path: Path) -> None:
    reg = BundleRegistry(root=tmp_path)
    b = _bundle()  # uncertified
    reg.register(b, at=_AT)
    with pytest.raises(RegistryError, match="no evaluation certificate"):
        reg.promote(b.address, "certified", at=_AT)


def test_illegal_transition_is_refused(tmp_path: Path) -> None:
    reg = BundleRegistry(root=tmp_path)
    b = _deployable_bundle()
    reg.register(b, at=_AT)
    # Cannot jump declared → deployed; must pass through certified.
    with pytest.raises(RegistryError, match="illegal transition"):
        reg.promote(b.address, "deployed", at=_AT)


def test_deploy_guard_enforces_deployability(tmp_path: Path) -> None:
    reg = BundleRegistry(root=tmp_path)
    # Certified (has a certificate) but NOT deployable (unverified trust, no image).
    b = _bundle(
        certificate=Certificate(
            scoreboard_row="r",
            trust_level="reliable",
            eval_suite="s",
            verdict="capable-but-not-deployable",
        )
    )
    reg.register(b, at=_AT)
    reg.promote(b.address, "certified", at=_AT)
    with pytest.raises(RegistryError, match="deployable-evidence bar not cleared"):
        reg.promote(b.address, "deployed", at=_AT)


def test_full_lifecycle_declared_to_deployed(tmp_path: Path) -> None:
    reg = BundleRegistry(root=tmp_path)
    b = _deployable_bundle()
    reg.register(b, at=_AT)
    reg.promote(b.address, "certified", at=_AT, evidence="mlflow:abc")
    final = reg.promote(b.address, "deployed", at=_AT, note="prod")

    assert final.state == "deployed"
    assert [t.to_state for t in final.history] == ["declared", "certified", "deployed"]
    # The deployed record's digest is exactly the certified/declared digest — gap #3 closed.
    assert final.digest == b.address


def test_records_persist_across_registry_instances(tmp_path: Path) -> None:
    b = _deployable_bundle()
    BundleRegistry(root=tmp_path).register(b, at=_AT)
    # A fresh instance over the same root sees the record (file-backed durability).
    reloaded = BundleRegistry(root=tmp_path).get(b.address)
    assert reloaded is not None
    assert reloaded.manifest == b
    assert reloaded.state == "declared"


def test_retire_is_always_reachable(tmp_path: Path) -> None:
    reg = BundleRegistry(root=tmp_path)
    b = _bundle()
    reg.register(b, at=_AT)
    retired = reg.promote(b.address, "retired", at=_AT)
    assert retired.state == "retired"
    # Nothing transitions out of retired.
    with pytest.raises(RegistryError, match="illegal transition"):
        reg.promote(b.address, "certified", at=_AT)
