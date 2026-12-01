"""Refusals raised by the capability-pack marketplace.

Every one is a **hard, fail-closed refusal**: the marketplace decided a publish or
install must not proceed and nothing was mutated. They mirror the Tool SDK's gate-error
posture (:mod:`lab.heddle.toolsdk.errors`) — a raised marketplace error proves the
eval-gate was enforced, not merely advertised.
"""

from __future__ import annotations


class MarketplaceError(RuntimeError):
    """Base for every marketplace refusal."""


class PackAlreadyPublished(MarketplaceError):
    """A pack with the same ``(name, version)`` is already in the registry.

    Versions are immutable — republishing the same coordinate would let an evaluated
    pack be silently swapped for an unevaluated one under a name a consumer trusts.
    """


class PackNotFound(MarketplaceError):
    """No pack matches the requested ``name`` (and ``version``, when pinned)."""


class InstallRefused(MarketplaceError):
    """The eval-gate refused to install a pack; ``blockers`` names every reason.

    Raised *before* any tool is registered into the target, so a refused install
    leaves the target registry untouched (fail-closed). This is the differentiator
    over an ungated plugin system: an unevaluated, failing, low-trust, or
    over-scoped pack cannot be installed.
    """

    def __init__(self, blockers: tuple[str, ...]) -> None:
        self.blockers = blockers
        super().__init__(
            "install refused — the pack did not clear the eval-gate: " + "; ".join(blockers)
        )


__all__ = [
    "InstallRefused",
    "MarketplaceError",
    "PackAlreadyPublished",
    "PackNotFound",
]
