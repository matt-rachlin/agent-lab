"""The marketplace registry — publish / list / get, and gated install.

A :class:`MarketplaceRegistry` is the shared shelf capability packs are published to and
installed from. It is intentionally storage-agnostic and in-memory here: the load-bearing
contract is *immutable versions* (a published ``name@version`` can never be swapped) plus
the *eval-gated install*, both of which are storage-independent. A Postgres-durable backing
(matching crew/labjobs and the ASB :class:`~lab.heddle.bundle.registry.BundleRegistry`) is a
follow-on; nothing here assumes memory beyond the ``_by_coordinate`` map.

``get`` resolves a pack by name (latest published version) or an exact ``name@version``;
``list`` returns every published pack. :meth:`MarketplaceRegistry.install` is a convenience
that installs a *registered* pack and appends the returned receipt to an audit log the
registry keeps (who installed what, when).
"""

from __future__ import annotations

from datetime import datetime

from lab.heddle.marketplace.errors import PackAlreadyPublished, PackNotFound
from lab.heddle.marketplace.install import (
    InstallReceipt,
    SupportsToolRegistry,
    install,
)
from lab.heddle.marketplace.pack import CapabilityPack
from lab.heddle.toolsdk.registry import ToolRegistry


class MarketplaceRegistry:
    """A publish/list/get shelf of :class:`CapabilityPack` s with immutable versions."""

    def __init__(self) -> None:
        # Keyed by "name@version"; insertion order is publish order (used for "latest").
        self._by_coordinate: dict[str, CapabilityPack] = {}
        self._install_log: list[InstallReceipt] = []

    def publish(self, pack: CapabilityPack) -> CapabilityPack:
        """Publish ``pack``; refuse if its ``name@version`` coordinate already exists.

        Publishing does NOT require a certificate — a pack may be published for discovery
        while its evaluation is pending — but :meth:`install` still refuses to install an
        uncertified pack. Immutability is at the coordinate level: republishing the same
        ``name@version`` is refused so a trusted coordinate can't be swapped.
        """
        if pack.coordinate in self._by_coordinate:
            raise PackAlreadyPublished(
                f"pack {pack.coordinate!r} is already published — versions are immutable"
            )
        self._by_coordinate[pack.coordinate] = pack
        return pack

    def get(self, name: str, *, version: str | None = None) -> CapabilityPack:
        """Resolve a pack by ``name`` (latest published version) or exact ``version``.

        Raises :class:`~lab.heddle.marketplace.errors.PackNotFound` when nothing matches.
        "Latest" is the most recently published version of ``name`` (publish order), not a
        semver comparison — the registry stays agnostic to a version scheme.
        """
        if version is not None:
            pack = self._by_coordinate.get(f"{name}@{version}")
            if pack is None:
                raise PackNotFound(f"no pack {name}@{version} is published")
            return pack
        matches = [p for p in self._by_coordinate.values() if p.name == name]
        if not matches:
            raise PackNotFound(f"no pack named {name!r} is published")
        return matches[-1]

    def versions(self, name: str) -> list[str]:
        """Published versions of ``name``, in publish order (empty if none)."""
        return [p.version for p in self._by_coordinate.values() if p.name == name]

    def install(
        self,
        name: str,
        into: ToolRegistry | SupportsToolRegistry,
        *,
        actor: str,
        version: str | None = None,
        at: datetime | None = None,
        audit: bool = False,
    ) -> InstallReceipt:
        """Install a *registered* pack into ``into``, eval-gated, and log the receipt.

        Resolves ``name`` (+ optional ``version``) via :meth:`get`, then delegates to the
        gated :func:`lab.heddle.marketplace.install.install`. On success the receipt is
        appended to :meth:`install_log`; on refusal nothing is logged and
        :class:`~lab.heddle.marketplace.errors.InstallRefused` propagates.
        """
        pack = self.get(name, version=version)
        receipt = install(pack, into, actor=actor, at=at, audit=audit)
        self._install_log.append(receipt)
        return receipt

    def install_log(self) -> list[InstallReceipt]:
        """The append-only log of successful installs through this registry."""
        return list(self._install_log)

    def list(self) -> list[CapabilityPack]:
        """Every published pack, in publish order."""
        return list(self._by_coordinate.values())

    def __contains__(self, coordinate: object) -> bool:
        return coordinate in self._by_coordinate

    def __len__(self) -> int:
        return len(self._by_coordinate)


__all__ = ["MarketplaceRegistry"]
