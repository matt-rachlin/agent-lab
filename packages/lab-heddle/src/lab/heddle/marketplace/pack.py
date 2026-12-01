"""The ``CapabilityPack`` — a named, versioned, eval-gated bundle of tools + skills.

A pack is the marketplace unit: an installable capability. It binds

* a set of runtime :class:`~lab.heddle.toolsdk.tool.Tool` s (its actual invocable surface),
* an optional set of :class:`~lab.heddle.runs.skills.Skill` s (the EXISTING
  progressive-disclosure skill type — a pack makes those skills *shareable*, roadmap §31),
* a **declared capability manifest** (:class:`PackManifest` — the ADR-079
  :class:`~lab.heddle.bundle.manifest.ToolGrant` s the tools advertise), and
* an **evaluation certificate** (:class:`~lab.heddle.bundle.manifest.Certificate`) plus the
  :class:`PackManifest` that certificate actually *covers* (``certified_surface``).

A pack composes the lab's existing packaging primitives rather than replacing them:
:class:`~lab.heddle.toolsdk.tool.Tool` (Wave-2 tool SDK) for the invocable surface and
:class:`~lab.heddle.runs.skills.Skill` (§7 skills) for progressively-disclosed know-how.
The *new* thing the marketplace adds over both is the eval-gated install
(:mod:`lab.heddle.marketplace.gate`) — the certificate check that skills/tools registries
alone do not perform. Note this is deliberately NOT
:class:`lab.platform.context_pack.ContextPack`, which packages *evidence for one prompt*
(KB hits + token budget), a different concept entirely.

The two manifests are the load-bearing pair the install gate reasons over
(:mod:`lab.heddle.marketplace.gate`): the *declared* surface must never exceed the
*certified* surface. This mirrors ASB deploy-gap #3 (a deployed digest must be the
certified digest) and the R4 tool-leg equality discipline (declared bounds enforced) at
the granularity of a pack's tools.

The pack is content-*consistent* rather than content-addressed: :meth:`build` derives the
declared manifest from the tools themselves, so a pack can never mis-declare what its tools
can do. A hand-constructed pack whose manifest disagrees with its tools is refused at
construction — the manifest is not a free-text claim.
"""

from __future__ import annotations

from dataclasses import dataclass

from lab.heddle.bundle.manifest import Certificate, Reversibility, ToolGrant
from lab.heddle.runs.skills import Skill
from lab.heddle.toolsdk.tool import Tool
from pydantic import BaseModel, ConfigDict

#: Reversibility ordered safest → most dangerous, so a declared surface that out-claims the
#: certified surface's danger can be detected (mirrors ``bundle.capabilities`` severity).
REVERSIBILITY_RANK: dict[Reversibility, int] = {
    "reversible": 0,
    "compensable": 1,
    "irreversible": 2,
}


class PackManifest(BaseModel):
    """A pack's capability surface: the tool grants it declares (or a certificate covers).

    Immutable and comparable — the same type describes both a pack's *declared* surface and
    the surface an evaluation *certified*, so the gate can check one against the other with a
    single :meth:`covers` call. ``grants`` are keyed by name; a duplicate name is a
    programming error (the tools registry refuses duplicates too) and is rejected here.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    grants: tuple[ToolGrant, ...] = ()

    def __init__(self, **data: object) -> None:
        super().__init__(**data)
        names = [g.name for g in self.grants]
        if len(names) != len(set(names)):
            dupes = sorted({n for n in names if names.count(n) > 1})
            raise ValueError(f"PackManifest has duplicate tool grants: {dupes}")

    @property
    def tool_names(self) -> tuple[str, ...]:
        return tuple(g.name for g in self.grants)

    @property
    def scopes(self) -> frozenset[str]:
        """Every scope any grant in this surface declares."""
        return frozenset(scope for g in self.grants for scope in g.scopes)

    def grant(self, name: str) -> ToolGrant | None:
        for g in self.grants:
            if g.name == name:
                return g
        return None

    def covers(self, declared: PackManifest) -> tuple[str, ...]:
        """Reasons ``declared`` is NOT within this (certified) surface — empty ⇒ covered.

        A declared grant is covered iff this surface grants a tool of the same name whose
        scopes are a superset of the declared scopes *and* whose certified reversibility is
        at least as dangerous as the declared one (an eval that only tested a reversible
        mode does not certify an irreversible one). Fail-closed: a declared tool the
        certificate never exercised is an over-scope, never a silent pass.
        """
        reasons: list[str] = []
        for d in declared.grants:
            c = self.grant(d.name)
            if c is None:
                reasons.append(
                    f"tool {d.name!r} is declared by the pack but not covered by its "
                    "certificate — the eval never exercised it"
                )
                continue
            extra_scopes = frozenset(d.scopes) - frozenset(c.scopes)
            if extra_scopes:
                reasons.append(
                    f"tool {d.name!r} declares scopes {sorted(extra_scopes)} beyond the "
                    f"certified scopes {sorted(c.scopes)} — the eval did not cover them"
                )
            if REVERSIBILITY_RANK[d.reversibility] > REVERSIBILITY_RANK[c.reversibility]:
                reasons.append(
                    f"tool {d.name!r} declares reversibility {d.reversibility!r}, more "
                    f"dangerous than the certified {c.reversibility!r} — uncertified danger"
                )
        return tuple(reasons)


@dataclass(frozen=True)
class CapabilityPack:
    """A named, versioned, installable bundle of tools carrying its own eval certificate.

    Construct with :meth:`build`, which derives the declared :attr:`manifest` from the
    tools so it can never misrepresent them. ``certificate`` / ``certified_surface`` are the
    evaluation evidence the install gate requires; both are ``None`` on a freshly-authored,
    not-yet-evaluated pack (which the gate will therefore refuse to install).
    """

    name: str
    version: str
    tools: tuple[Tool, ...]
    manifest: PackManifest
    skills: tuple[Skill, ...] = ()
    certificate: Certificate | None = None
    certified_surface: PackManifest | None = None

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("CapabilityPack.name must be non-empty")
        if not self.version.strip():
            raise ValueError("CapabilityPack.version must be non-empty")
        tool_names = [t.name for t in self.tools]
        if len(tool_names) != len(set(tool_names)):
            dupes = sorted({n for n in tool_names if tool_names.count(n) > 1})
            raise ValueError(f"pack {self.name!r} has duplicate tools: {dupes}")
        skill_names = [s.name for s in self.skills]
        if len(skill_names) != len(set(skill_names)):
            dupes = sorted({n for n in skill_names if skill_names.count(n) > 1})
            raise ValueError(f"pack {self.name!r} has duplicate skills: {dupes}")
        # The declared manifest is not a free-text claim: it MUST equal the tools' own
        # declared grants (same names, same grants). This closes the manifest-vs-tools
        # drift hole, leaving only the manifest-vs-certificate check for the gate.
        declared = tuple(t.capabilities.grant for t in self.tools)
        if self.manifest.grants != declared:
            raise ValueError(
                f"pack {self.name!r} manifest does not match its tools' declared grants — "
                "build the pack with CapabilityPack.build() so the manifest is derived"
            )

    @property
    def coordinate(self) -> str:
        """The ``name@version`` marketplace coordinate."""
        return f"{self.name}@{self.version}"

    @property
    def tool_names(self) -> tuple[str, ...]:
        return tuple(t.name for t in self.tools)

    @property
    def skill_names(self) -> tuple[str, ...]:
        return tuple(s.name for s in self.skills)

    @classmethod
    def build(
        cls,
        *,
        name: str,
        version: str,
        tools: tuple[Tool, ...] = (),
        skills: tuple[Skill, ...] = (),
        certificate: Certificate | None = None,
        certified_surface: PackManifest | None = None,
    ) -> CapabilityPack:
        """Build a pack, deriving the declared manifest from ``tools``."""
        manifest = PackManifest(grants=tuple(t.capabilities.grant for t in tools))
        return cls(
            name=name,
            version=version,
            tools=tuple(tools),
            manifest=manifest,
            skills=tuple(skills),
            certificate=certificate,
            certified_surface=certified_surface,
        )

    def certified(
        self, certificate: Certificate, *, surface: PackManifest | None = None
    ) -> CapabilityPack:
        """A copy carrying ``certificate`` covering ``surface`` (default: the full manifest).

        The default surface is the pack's own declared manifest — the honest case where the
        eval exercised exactly the tools the pack ships. Pass a narrower ``surface`` to model
        a certificate that only covered a subset (which the install gate then refuses as
        over-scope).
        """
        return CapabilityPack(
            name=self.name,
            version=self.version,
            tools=self.tools,
            manifest=self.manifest,
            skills=self.skills,
            certificate=certificate,
            certified_surface=surface if surface is not None else self.manifest,
        )


__all__ = [
    "REVERSIBILITY_RANK",
    "CapabilityPack",
    "PackManifest",
]
