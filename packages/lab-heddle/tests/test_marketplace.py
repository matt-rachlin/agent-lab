"""The capability-pack marketplace (:mod:`lab.heddle.marketplace`).

Proves the differentiator — an install is GATED on the pack's evaluation certificate:

* publish a pack with a passing, verified, covering certificate → install succeeds and its
  tools are usable via the Tool SDK's gated ``invoke_tool`` path;
* a pack with NO certificate → install refused (nothing registered);
* a pack with a low-trust certificate → refused;
* a pack with a failing (tier-failed) certificate → refused;
* a pack whose declared manifest exceeds what its certificate covers → refused as over-scope.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from lab.heddle.bundle.manifest import Certificate
from lab.heddle.bundle.report_card import SuiteOutcome, build_certificate
from lab.heddle.marketplace import (
    CapabilityPack,
    InstallRefused,
    MarketplaceRegistry,
    PackAlreadyPublished,
    PackManifest,
    PackNotFound,
    can_install,
    install,
    install_blockers,
)
from lab.heddle.runs.skills import Skill, SkillRegistry
from lab.heddle.toolsdk import (
    FileReadTool,
    FileWriteTool,
    InvocationContext,
    ToolRegistry,
    invoke_tool,
)

# ----- helpers -------------------------------------------------------------- #


def _passing_outcome(**overrides: object) -> SuiteOutcome:
    fields: dict[str, object] = {
        "eval_suite": "pbs-tools-v0.1",
        "scoreboard_row": "row-fs-pack-1",
        "run_trust": "verified",
        "tier_status": "pass",
        "mlflow_run": "run-abc",
    }
    fields.update(overrides)
    return SuiteOutcome(**fields)  # type: ignore[arg-type]


def _passing_cert(**overrides: object) -> Certificate:
    return build_certificate(_passing_outcome(**overrides))


def _fs_pack(root: Path, **overrides: object) -> CapabilityPack:
    """A read+write filesystem pack, uncertified unless a certificate is passed in."""
    return CapabilityPack.build(
        name="fs-tools",
        version="1.0.0",
        tools=(FileReadTool(root), FileWriteTool(root)),
        **overrides,  # type: ignore[arg-type]
    )


# ----- SUCCESS: publish → install → tools usable ---------------------------- #


def test_install_succeeds_with_passing_cert_and_tools_are_usable(tmp_path: Path) -> None:
    (tmp_path / "hello.txt").write_text("marketplace!", encoding="utf-8")

    registry = MarketplaceRegistry()
    cert = _passing_cert()
    pack = _fs_pack(tmp_path).certified(cert)
    registry.publish(pack)

    assert can_install(pack)
    assert install_blockers(pack) == []

    agent_tools = ToolRegistry()
    receipt = registry.install("fs-tools", agent_tools, actor="agent-7")

    # The tools are now registered and usable via the SDK's gated invoke path.
    assert set(agent_tools.names()) == {"file_read", "file_write"}
    ctx = InvocationContext.for_run(actor="agent-7", granted_scopes={"fs:read"})
    result = invoke_tool(agent_tools.get("file_read"), {"path": "hello.txt"}, ctx)
    assert result["ok"] is True
    value = result["value"]
    assert isinstance(value, dict)
    assert value["content"] == "marketplace!"

    # The install is auditable: who / what / when.
    assert receipt.actor == "agent-7"
    assert receipt.coordinate == "fs-tools@1.0.0"
    assert receipt.tools_installed == ("file_read", "file_write")
    assert receipt.trust_level == "verified"
    assert receipt.skills_installed == ()
    assert isinstance(receipt.at, datetime)
    assert registry.install_log() == [receipt]


# ----- SUCCESS: a pack that also ships skills installs into both registries -- #


def _skill(name: str, tmp_path: Path) -> Skill:
    return Skill(
        name=name,
        description=f"what {name} does and when",
        path=tmp_path / name / "SKILL.md",
        directory=tmp_path / name,
        version="1",
    )


def test_install_registers_skills_and_tools_when_pack_ships_both(tmp_path: Path) -> None:
    class _Agent:
        def __init__(self) -> None:
            self.tool_registry = ToolRegistry()
            self.skill_registry = SkillRegistry()

    pack = CapabilityPack.build(
        name="fs-plus-skill",
        version="1.0.0",
        tools=(FileReadTool(tmp_path),),
        skills=(_skill("refactor", tmp_path),),
    ).certified(_passing_cert())

    agent = _Agent()
    receipt = install(pack, agent, actor="agent-7")

    assert agent.tool_registry.names() == ("file_read",)
    assert agent.skill_registry.names() == ["refactor"]
    assert receipt.tools_installed == ("file_read",)
    assert receipt.skills_installed == ("refactor",)


def test_install_refused_when_target_cannot_host_skills(tmp_path: Path) -> None:
    # A certified pack shipping skills, but the target is a bare ToolRegistry with nowhere
    # to put them → refuse (fail-closed) rather than silently drop the skills.
    pack = CapabilityPack.build(
        name="skill-only",
        version="1.0.0",
        tools=(FileReadTool(tmp_path),),
        skills=(_skill("refactor", tmp_path),),
    ).certified(_passing_cert())

    bare = ToolRegistry()
    with pytest.raises(TypeError, match=r"no \.skill_registry"):
        install(pack, bare, actor="agent-7")
    # The gate passed, but the target rejection still left nothing registered.
    assert len(bare) == 0


# ----- REFUSED: no certificate ---------------------------------------------- #


def test_install_refused_without_cert(tmp_path: Path) -> None:
    pack = _fs_pack(tmp_path)  # uncertified
    assert not can_install(pack)
    assert install_blockers(pack) == ["uncertified: the pack carries no evaluation certificate"]

    agent_tools = ToolRegistry()
    with pytest.raises(InstallRefused) as exc:
        install(pack, agent_tools, actor="agent-7")
    assert "uncertified" in str(exc.value)
    assert exc.value.blockers == ("uncertified: the pack carries no evaluation certificate",)
    # Fail-closed: nothing was registered.
    assert len(agent_tools) == 0


# ----- REFUSED: low-trust certificate --------------------------------------- #


def test_install_refused_with_low_trust_cert(tmp_path: Path) -> None:
    # A reliability-confirmed run maps to trust 'reliable' — below 'verified'.
    cert = _passing_cert(run_trust="reliability_confirmed")
    assert cert.trust_level == "reliable"
    pack = _fs_pack(tmp_path).certified(cert)

    blockers = install_blockers(pack)
    assert any("trust_level is 'reliable'" in b for b in blockers)

    agent_tools = ToolRegistry()
    with pytest.raises(InstallRefused):
        install(pack, agent_tools, actor="agent-7")
    assert len(agent_tools) == 0


# ----- REFUSED: failing (tier-failed) certificate --------------------------- #


def test_install_refused_with_failing_cert(tmp_path: Path) -> None:
    # verified trust but the tier FAILED → verdict 'not-deployable'.
    cert = _passing_cert(tier_status="fail")
    assert cert.trust_level == "verified"
    assert cert.verdict == "not-deployable"
    pack = _fs_pack(tmp_path).certified(cert)

    blockers = install_blockers(pack)
    assert any("did not pass its tier" in b for b in blockers)

    agent_tools = ToolRegistry()
    with pytest.raises(InstallRefused):
        install(pack, agent_tools, actor="agent-7")
    assert len(agent_tools) == 0


# ----- REFUSED: manifest exceeds what the certificate covers ---------------- #


def test_install_refused_when_manifest_exceeds_cert_coverage(tmp_path: Path) -> None:
    # A passing cert, but its certified surface only covers file_read — the pack ships
    # file_read AND file_write. The over-scope must be refused (fail-closed).
    cert = _passing_cert()
    read_only_surface = PackManifest(grants=(FileReadTool(tmp_path).capabilities.grant,))
    pack = _fs_pack(tmp_path).certified(cert, surface=read_only_surface)

    blockers = install_blockers(pack)
    assert any("file_write" in b and "not covered" in b for b in blockers)

    agent_tools = ToolRegistry()
    with pytest.raises(InstallRefused) as exc:
        install(pack, agent_tools, actor="agent-7")
    assert "file_write" in str(exc.value)
    assert len(agent_tools) == 0


# ----- REFUSED: a scope beyond the certified scopes ------------------------- #


def test_install_refused_when_declared_scope_exceeds_certified(tmp_path: Path) -> None:
    cert = _passing_cert()
    # Certified surface names file_read/file_write but certifies file_write with NO scopes,
    # while the tool declares 'fs:write' — an uncertified scope.
    read_grant = FileReadTool(tmp_path).capabilities.grant
    write_grant = FileWriteTool(tmp_path).capabilities.grant
    narrowed_write = write_grant.model_copy(update={"scopes": ()})
    surface = PackManifest(grants=(read_grant, narrowed_write))
    pack = _fs_pack(tmp_path).certified(cert, surface=surface)

    blockers = install_blockers(pack)
    assert any("fs:write" in b and "beyond the certified scopes" in b for b in blockers)
    with pytest.raises(InstallRefused):
        install(pack, ToolRegistry(), actor="agent-7")


# ----- pack model + registry ------------------------------------------------ #


def test_pack_manifest_is_derived_from_tools(tmp_path: Path) -> None:
    pack = _fs_pack(tmp_path)
    assert pack.manifest.tool_names == ("file_read", "file_write")
    assert pack.manifest.scopes == {"fs:read", "fs:write"}
    assert pack.coordinate == "fs-tools@1.0.0"


def test_pack_manifest_must_match_tools(tmp_path: Path) -> None:
    # Hand-constructing a pack whose manifest disagrees with its tools is refused.
    tools = (FileReadTool(tmp_path),)
    wrong_manifest = PackManifest(grants=(FileWriteTool(tmp_path).capabilities.grant,))
    with pytest.raises(ValueError, match="does not match its tools"):
        CapabilityPack(name="x", version="1", tools=tools, manifest=wrong_manifest)


def test_registry_publish_list_get_and_immutable_versions(tmp_path: Path) -> None:
    registry = MarketplaceRegistry()
    v1 = _fs_pack(tmp_path).certified(_passing_cert())
    registry.publish(v1)

    # Republishing the same coordinate is refused (immutable versions).
    with pytest.raises(PackAlreadyPublished):
        registry.publish(_fs_pack(tmp_path).certified(_passing_cert()))

    # A new version publishes fine; get() with no version returns the latest.
    v2 = CapabilityPack.build(
        name="fs-tools", version="2.0.0", tools=(FileReadTool(tmp_path),)
    ).certified(_passing_cert())
    registry.publish(v2)

    assert registry.get("fs-tools").version == "2.0.0"
    assert registry.get("fs-tools", version="1.0.0") is v1
    assert registry.versions("fs-tools") == ["1.0.0", "2.0.0"]
    assert len(registry.list()) == 2

    with pytest.raises(PackNotFound):
        registry.get("nope")
    with pytest.raises(PackNotFound):
        registry.get("fs-tools", version="9.9.9")


def test_install_into_agent_like_object(tmp_path: Path) -> None:
    class _Agent:
        def __init__(self) -> None:
            self.tool_registry = ToolRegistry()

    agent = _Agent()
    pack = _fs_pack(tmp_path).certified(_passing_cert())
    receipt = install(pack, agent, actor="agent-9", at=datetime(2026, 7, 22, tzinfo=UTC))
    assert set(agent.tool_registry.names()) == {"file_read", "file_write"}
    assert receipt.at == datetime(2026, 7, 22, tzinfo=UTC)
