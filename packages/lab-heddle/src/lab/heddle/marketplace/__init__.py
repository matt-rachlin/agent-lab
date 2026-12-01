"""Capability-pack marketplace — installable, eval-GATED capability packs (roadmap §31).

The differentiator over an ungated plugin system (OpenClaw ships plugins) is the
**evaluation certificate**: a :class:`~lab.heddle.marketplace.pack.CapabilityPack` is a
named, versioned bundle of :class:`~lab.heddle.toolsdk.tool.Tool` s carrying a declared
capability manifest AND the ADR-009/008 :class:`~lab.heddle.bundle.manifest.Certificate`
that evaluated it. Installing a pack into an agent is *gated* on that certificate
(:mod:`lab.heddle.marketplace.gate`) — an uncertified, failing, low-trust, or over-scoped
pack cannot be installed, exactly as the ASB deploy gate (:mod:`lab.heddle.bundle.gate`)
gates a deploy.

Layering (ADR-017 DAG): this package sits on :mod:`lab.heddle.toolsdk` (the runtime tool
surface + registry) and :mod:`lab.heddle.bundle` (the Certificate / ToolGrant models), and
on :mod:`lab.platform` only for the fail-soft install audit. It imports nothing upward.

* :class:`CapabilityPack` / :class:`PackManifest` — the pack model + its capability surface.
* :class:`MarketplaceRegistry` — publish / list / get, immutable versions.
* :func:`install` / :class:`InstallReceipt` — the gated install + its auditable record.
* :func:`install_blockers` / :func:`can_install` — the pure eval-gate.
"""

from __future__ import annotations

from lab.heddle.marketplace.errors import (
    InstallRefused,
    MarketplaceError,
    PackAlreadyPublished,
    PackNotFound,
)
from lab.heddle.marketplace.gate import (
    FAILING_VERDICTS,
    REQUIRED_TRUST,
    can_install,
    install_blockers,
)
from lab.heddle.marketplace.install import (
    InstallReceipt,
    SupportsToolRegistry,
    install,
    install_all,
)
from lab.heddle.marketplace.pack import (
    REVERSIBILITY_RANK,
    CapabilityPack,
    PackManifest,
)
from lab.heddle.marketplace.registry import MarketplaceRegistry

__all__ = [
    "FAILING_VERDICTS",
    "REQUIRED_TRUST",
    "REVERSIBILITY_RANK",
    "CapabilityPack",
    "InstallReceipt",
    "InstallRefused",
    "MarketplaceError",
    "MarketplaceRegistry",
    "PackAlreadyPublished",
    "PackManifest",
    "PackNotFound",
    "SupportsToolRegistry",
    "can_install",
    "install",
    "install_all",
    "install_blockers",
]
