"""What a tool *declares* to the SDK: its Wave-0 capability plus its gate class.

The Wave-0 :class:`~lab.heddle.bundle.manifest.ToolGrant` already carries the
declaration a deployed Bundle reasons about — scopes, ``reversibility``, and
``cost_class``. The runtime invocation gate additionally needs the ADR-013
``side_effect`` class (:data:`lab.platform.authz.SideEffect`) to resolve a tier.
:class:`ToolCapabilities` composes both and **ties the two danger axes together**
so a tool cannot under-claim: a pure reader may not be ``irreversible``, and an
``irreversible`` effect must be gated at the ``irreversible`` tier. This is the
runtime mirror of :func:`lab.heddle.bundle.capabilities.reconcile`'s DANGER rule,
applied to the tool's *own* declaration rather than a Bundle's grant.
"""

from __future__ import annotations

from lab.heddle.bundle.manifest import Reversibility, ToolGrant
from pydantic import BaseModel, ConfigDict, model_validator

from lab.platform.authz import SideEffect

#: ADR-013 classes that mutate state and therefore must run contained (ADR-039).
SIDE_EFFECTING: frozenset[str] = frozenset({"write_local", "irreversible"})

#: ADR-013 classes that only observe — never a legitimate home for an
#: irreversible effect.
READ_ONLY_EFFECTS: frozenset[str] = frozenset({"read", "external_read"})


class ToolCapabilities(BaseModel):
    """A tool's authoritative, self-declared capability surface.

    ``grant`` is the exact type a Bundle carries in its manifest, so a tool's
    declaration can be compared for equality against a Bundle's
    :class:`~lab.heddle.bundle.manifest.ToolGrant` (the ground truth
    :func:`~lab.heddle.bundle.capabilities.reconcile` checks). ``side_effect`` is
    the ADR-013 gate class the runtime authorizer resolves to a tier.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    grant: ToolGrant
    side_effect: SideEffect

    @model_validator(mode="after")
    def _tie_danger_axes(self) -> ToolCapabilities:
        rev = self.grant.reversibility
        if self.side_effect in READ_ONLY_EFFECTS and rev != "reversible":
            raise ValueError(
                f"tool {self.grant.name!r} declares side_effect {self.side_effect!r} "
                f"(read-only) but reversibility {rev!r} — a pure reader is reversible; "
                "the declaration under-claims danger"
            )
        if rev == "irreversible" and self.side_effect != "irreversible":
            raise ValueError(
                f"tool {self.grant.name!r} declares reversibility 'irreversible' but "
                f"side_effect {self.side_effect!r} — an irreversible effect must be gated "
                "at the 'irreversible' tier; the declaration under-claims danger"
            )
        return self

    @property
    def name(self) -> str:
        return self.grant.name

    @property
    def scopes(self) -> frozenset[str]:
        """The full set of scopes this tool is ever permitted to use."""
        return frozenset(self.grant.scopes)

    @property
    def reversibility(self) -> Reversibility:
        return self.grant.reversibility

    @property
    def is_side_effecting(self) -> bool:
        """True iff invoking this tool mutates state (needs a container)."""
        return self.side_effect in SIDE_EFFECTING

    @property
    def is_irreversible(self) -> bool:
        """True iff the effect cannot be undone (always approval-gated)."""
        return self.grant.reversibility == "irreversible"
