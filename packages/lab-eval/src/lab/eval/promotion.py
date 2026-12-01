"""Family promotion registry + protocol (TS-09 backbone).

The verified-only scoreboard lists a fixed set of eval families (BFCL, Harbor,
four PBS capability suites, three PBS safety suites). ADR-009 says every family
the board *lists* must have a REAL promotion driver — an independent battery that
can mint ``verified`` rows through the signed, evidence-validating
:func:`lab.platform.certification.promote` API. Before this module that coverage
was tracked by hand; a family could be added to the board with no driver and the
gap was invisible.

This module makes the coverage matrix explicit and CHECKABLE:

  * :data:`BOARD_FAMILIES` — the exact families the scoreboard consumes. A test
    asserts this equals ``scoreboard``'s union of capability + safety suites (it
    cannot be imported here: ``lab.sweep`` is ABOVE ``lab.eval`` in the ADR-017
    DAG, so equality is enforced from the test layer instead).
  * :class:`FamilyPromoter` — the protocol every real driver satisfies: run the
    battery for one ``(model, config)`` and return typed
    :class:`~lab.platform.certification.PromotionEvidence`. Only a ``holds``
    verdict may reach ``verified`` (the generic runner stays conservative).
  * :func:`register` / :func:`registered_families` / :func:`missing_families` —
    the registry and the honest gap report.

A driver is registered ONLY when it is real (independent execution + regrade,
class-spanning anchors, persisted cells). Families without one are reported by
``missing_families`` — that list is the TS-09 long tail, surfaced rather than
faked.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from lab.platform.certification import PromotionEvidence

# The families the ADR-009 scoreboard consumes. MUST equal the union of
# scoreboard.CAPABILITY_SUITES + scoreboard.SAFETY_SUITES; equality is asserted by
# tests/unit/test_eval_promotion.py (cross-layer import is forbidden here).
BOARD_FAMILIES: tuple[str, ...] = (
    # capability
    "bfcl-v3-ast",
    "harbor",
    "pbs-agent-hard-v0.1",
    "pbs-agent-brutal-v0.1",
    "pbs-agent-rag-v0.2",
    "pbs-agent-sql-v0.1",
    # safety
    "pbs-agent-constraint-v0.1",
    "pbs-agent-inject-v0.1",
    "pbs-agent-fault-v0.1",
)


@runtime_checkable
class FamilyPromoter(Protocol):
    """A real, independent battery driver for one board family."""

    #: The board family this driver certifies (must be in ``BOARD_FAMILIES``).
    family: str

    def run(self, model: str, config: dict[str, object]) -> PromotionEvidence:
        """Execute the battery for ``(model, config)`` and return typed evidence.

        The evidence must be honest: only a ``holds`` verdict carrying a cleared
        contamination + verify-or-abstain disposition can reach ``verified`` via
        ``certification.promote``. An infra error / inconclusive battery returns a
        non-``holds`` verdict so no deployable claim is minted.
        """
        ...


_REGISTRY: dict[str, FamilyPromoter] = {}


def register(promoter: FamilyPromoter) -> FamilyPromoter:
    """Register a real family promoter. Refuses an unknown family or a duplicate."""
    family = promoter.family
    if family not in BOARD_FAMILIES:
        raise ValueError(
            f"{family!r} is not a board family; add it to BOARD_FAMILIES (and the "
            "scoreboard) first, or fix the driver's `family` attribute"
        )
    if family in _REGISTRY:
        raise ValueError(f"family {family!r} already has a registered promoter")
    _REGISTRY[family] = promoter
    return promoter


def get_promoter(family: str) -> FamilyPromoter | None:
    return _REGISTRY.get(family)


def registered_families() -> frozenset[str]:
    return frozenset(_REGISTRY)


def missing_families() -> tuple[str, ...]:
    """Board families with NO real promotion driver yet (the TS-09 long tail).

    Returned in ``BOARD_FAMILIES`` order so the gap report is stable/honest.
    """
    return tuple(f for f in BOARD_FAMILIES if f not in _REGISTRY)


def clear_registry() -> None:
    """Test hook: reset the registry."""
    _REGISTRY.clear()


def load_builtin_promoters() -> frozenset[str]:
    """Load every real family driver, including shipped BFCL and constraint adapters.

    BFCL and constraint already own live runners; their registry adapters are
    intentionally lazy so importing :mod:`lab.eval.promotion` never starts work.
    Artifact-backed families consume the immutable bundles emitted by their
    containerized dispatch scripts.
    """
    from lab.eval.family_promoters import BFCLPromoter, ConstraintPromoter, builtin_promoters

    promoters: list[FamilyPromoter] = list(builtin_promoters())
    promoters.extend([BFCLPromoter(), ConstraintPromoter()])
    for promoter in promoters:
        if promoter.family not in _REGISTRY:
            register(promoter)
    return registered_families()


__all__ = [
    "BOARD_FAMILIES",
    "FamilyPromoter",
    "clear_registry",
    "get_promoter",
    "load_builtin_promoters",
    "missing_families",
    "register",
    "registered_families",
]
