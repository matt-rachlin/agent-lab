"""The gated install path — register a pack's tools into a target, eval-gate first.

:func:`install` is the *only* sanctioned way to add a :class:`~lab.heddle.marketplace.pack.CapabilityPack`
to a running agent. It runs the pack through :func:`lab.heddle.marketplace.gate.install_blockers`
*before* any tool is registered, so a refused install leaves the target untouched
(fail-closed). On success it registers every tool into the target's
:class:`~lab.heddle.toolsdk.registry.ToolRegistry` — after which those tools are usable via
the SDK's gated :func:`lab.heddle.toolsdk.invoke.invoke_tool` path exactly like any other —
and returns an auditable :class:`InstallReceipt` (who / what / when).

The install is also recorded, best-effort, to the hash-chained agent action audit
(:func:`lab.platform.control.record_action`) when ``audit=True`` — mirroring the Tool SDK's
fail-soft audit posture so an audit outage never wedges an install.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol, runtime_checkable

from lab.heddle.marketplace.errors import InstallRefused
from lab.heddle.marketplace.gate import install_blockers
from lab.heddle.marketplace.pack import CapabilityPack
from lab.heddle.runs.skills import SkillRegistry
from lab.heddle.toolsdk.registry import ToolRegistry


@runtime_checkable
class SupportsToolRegistry(Protocol):
    """Anything a pack can install into — a tool registry, and optionally a skill one.

    A deployed agent exposes its runtime surfaces as ``tool_registry`` (the Wave-2 tool
    SDK's :class:`~lab.heddle.toolsdk.registry.ToolRegistry`) and, when it carries skills,
    ``skill_registry`` (the §7 :class:`~lab.heddle.runs.skills.SkillRegistry`).
    :func:`install` accepts either such an object or a bare :class:`ToolRegistry`, so
    ``into=agent`` and ``into=registry`` are both valid.

    Only ``tool_registry`` is part of the structural type — ``skill_registry`` is looked up
    at runtime (:func:`_resolve_skill_registry`) *only* when the pack ships skills, so a
    tool-only agent need not expose one. A pack that ships skills against a target with no
    ``skill_registry`` is refused, never silently dropping the skills.
    """

    @property
    def tool_registry(self) -> ToolRegistry: ...


@dataclass(frozen=True)
class InstallReceipt:
    """The auditable record of a successful install — who, what, when.

    ``blockers`` is always empty on a receipt (a non-empty gate result raises
    :class:`~lab.heddle.marketplace.errors.InstallRefused` instead); it is present so the
    receipt shares a shape with the gate's output for logging.
    """

    coordinate: str
    pack_name: str
    pack_version: str
    tools_installed: tuple[str, ...]
    skills_installed: tuple[str, ...]
    actor: str
    at: datetime
    trust_level: str
    certificate_row: str
    blockers: tuple[str, ...] = field(default=())


def _resolve_tool_registry(into: ToolRegistry | SupportsToolRegistry) -> ToolRegistry:
    if isinstance(into, ToolRegistry):
        return into
    registry = into.tool_registry
    if not isinstance(registry, ToolRegistry):
        raise TypeError(
            f"install target's .tool_registry is {type(registry).__name__}, not a ToolRegistry"
        )
    return registry


def _resolve_skill_registry(
    into: ToolRegistry | SupportsToolRegistry, pack: CapabilityPack
) -> SkillRegistry | None:
    """The target's skill registry when the pack ships skills — else ``None``.

    A pack with skills MUST have somewhere to put them: a bare :class:`ToolRegistry` target
    (or an object without a ``skill_registry``) is refused rather than silently dropping the
    skills. A pack with no skills needs no skill registry.
    """
    if not pack.skills:
        return None
    registry = getattr(into, "skill_registry", None)
    if registry is None:
        raise TypeError(
            f"pack {pack.coordinate!r} ships {len(pack.skills)} skill(s) but the install "
            "target exposes no .skill_registry — cannot honor the pack"
        )
    if not isinstance(registry, SkillRegistry):
        raise TypeError(
            f"install target's .skill_registry is {type(registry).__name__}, not a SkillRegistry"
        )
    return registry


def install(
    pack: CapabilityPack,
    into: ToolRegistry | SupportsToolRegistry,
    *,
    actor: str,
    at: datetime | None = None,
    audit: bool = False,
) -> InstallReceipt:
    """Install ``pack`` into ``into`` if it clears the eval-gate; else refuse.

    Raises :class:`~lab.heddle.marketplace.errors.InstallRefused` (nothing registered) when
    the pack is uncertified, low-trust, failing, or over-scope vs its certificate. On
    success every tool is registered into the target registry and an :class:`InstallReceipt`
    is returned. A duplicate tool name in the target surfaces as a
    :class:`ValueError` from :meth:`ToolRegistry.register` *after* the gate — the gate
    governs eval evidence, the registry governs name collisions.
    """
    blockers = install_blockers(pack)
    if blockers:
        _record(pack, actor, "refused", audit=audit)
        raise InstallRefused(tuple(blockers))

    # Resolve BOTH target registries before mutating either, so a skill-less target that
    # cannot host the pack's skills is refused before any tool is registered (fail-closed,
    # no partial install).
    tool_registry = _resolve_tool_registry(into)
    skill_registry = _resolve_skill_registry(into, pack)
    for tool in pack.tools:
        tool_registry.register(tool)
    if skill_registry is not None:
        for skill in pack.skills:
            skill_registry.register(skill)

    cert = pack.certificate
    assert cert is not None  # gate guarantees a certificate on the pass path
    _record(pack, actor, "installed", audit=audit)
    return InstallReceipt(
        coordinate=pack.coordinate,
        pack_name=pack.name,
        pack_version=pack.version,
        tools_installed=pack.tool_names,
        skills_installed=pack.skill_names,
        actor=actor,
        at=at if at is not None else datetime.now(UTC),
        trust_level=cert.trust_level,
        certificate_row=cert.scoreboard_row,
    )


def _record(pack: CapabilityPack, actor: str, outcome: str, *, audit: bool) -> None:
    """Best-effort, fail-soft audit of an install decision (off unless ``audit``)."""
    if not audit:
        return
    with contextlib.suppress(Exception):
        from lab.platform.control import record_action

        record_action(
            actor=actor,
            action="marketplace_install",
            args={
                "pack": pack.coordinate,
                "tools": list(pack.tool_names),
                "skills": list(pack.skill_names),
            },
            outcome=outcome,
        )


def install_all(
    packs: Iterable[CapabilityPack],
    into: ToolRegistry | SupportsToolRegistry,
    *,
    actor: str,
    audit: bool = False,
) -> list[InstallReceipt]:
    """Install several packs, all-or-nothing at the gate.

    Every pack is gated first; if any is refused, :class:`InstallRefused` is raised and
    *no* pack is registered. This keeps a multi-pack install from partially applying when a
    later pack fails its eval-gate.
    """
    materialized = list(packs)
    for pack in materialized:
        blockers = install_blockers(pack)
        if blockers:
            raise InstallRefused(tuple(blockers))
    return [install(pack, into, actor=actor, audit=audit) for pack in materialized]


__all__ = [
    "InstallReceipt",
    "SupportsToolRegistry",
    "install",
    "install_all",
]
