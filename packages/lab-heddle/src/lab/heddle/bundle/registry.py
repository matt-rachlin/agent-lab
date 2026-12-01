"""Bundle lifecycle registry — the mutable state that the immutable manifest must not hold.

ADR-079 §2: an Agent-System Bundle manifest is immutable and content-addressed, so its
lifecycle *state* (declared → certified → deployed → retired) cannot live inside it —
certifying or deploying would change the digest and destroy identity. That state lives
here, in a registry **keyed by digest**.

This registry is where the charter's deploy-gap #3 ("prove the deployed digest is the
certified digest") is *enforced*, not merely described: the only path to ``deployed`` is a
legal transition from ``certified`` on a digest whose manifest clears the full
deployable-evidence bar (:meth:`AgentSystemBundle.deployability_blockers`). Certified digest
and deployed digest are therefore the same object by construction.

File-backed (one JSON record per digest under ``$HEDDLE_BUNDLE_ROOT`` /
``~/outputs/heddle/bundles``), mirroring the artifact store's content-addressed layout. A
Postgres-durable backing (matching crew/labjobs) is a follow-on; the state machine and its
guards are the load-bearing contract and are storage-agnostic.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from lab.heddle.bundle.manifest import AgentSystemBundle
from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from lab.heddle.bundle._store import BundleStore

#: Lifecycle states, ordered from declaration to end-of-life.
BundleState = Literal["declared", "certified", "deployed", "retired"]

DEFAULT_BUNDLE_ROOT = "~/outputs/heddle/bundles"

#: Legal forward transitions. Absence ⇒ illegal (e.g. deployed → certified is refused).
_LEGAL: dict[BundleState, frozenset[BundleState]] = {
    "declared": frozenset({"certified", "retired"}),
    "certified": frozenset({"deployed", "retired"}),
    "deployed": frozenset({"retired"}),
    "retired": frozenset(),
}


class RegistryError(RuntimeError):
    """An illegal or unguarded lifecycle transition, or an unknown digest."""


class Transition(BaseModel):
    """One recorded lifecycle transition (append-only history)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    to_state: BundleState
    at: datetime
    note: str = ""
    evidence: str | None = None


class BundleRecord(BaseModel):
    """A Bundle's registry record: the sealed manifest, its current state, and its history."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    digest: str
    manifest: AgentSystemBundle
    state: BundleState
    history: tuple[Transition, ...]


def _resolve_root(root: Path | str | None) -> Path:
    if root is not None:
        return Path(root).expanduser()
    return Path(os.environ.get("HEDDLE_BUNDLE_ROOT", DEFAULT_BUNDLE_ROOT)).expanduser()


def _guard(
    current: BundleState,
    to_state: BundleState,
    manifest: AgentSystemBundle,
    deploy_evaluator: Callable[[AgentSystemBundle], list[str]] | None = None,
) -> None:
    """Raise :class:`RegistryError` unless ``current → to_state`` is legal *and* guarded.

    ``deploy_evaluator`` is an opaque, caller-injected deploy-time check (a sibling
    like deployable-gate supplies it): on the ``deployed`` branch its returned
    strings are folded into the blocker list *after* the manifest's own blockers.
    This guard imports no scoreboard/gate machinery — it only calls the callable.
    """
    if to_state not in _LEGAL.get(current, frozenset()):
        raise RegistryError(f"illegal transition {current!r} → {to_state!r}")
    if to_state == "certified" and manifest.certificate is None:
        raise RegistryError(
            "cannot certify: the manifest carries no evaluation certificate (ADR-009/008)"
        )
    if to_state == "deployed":
        blockers = list(manifest.deployability_blockers())
        if deploy_evaluator is not None:
            for extra in deploy_evaluator(manifest):
                if extra not in blockers:
                    blockers.append(extra)
        if blockers:
            raise RegistryError(
                "cannot deploy: deployable-evidence bar not cleared — " + "; ".join(blockers)
            )


class BundleRegistry:
    """A lifecycle registry keyed by Bundle digest.

    The state machine + guards live here; *persistence* is delegated to a
    :class:`~lab.heddle.bundle._store.BundleStore` (file-backed by default, or the
    Postgres-durable :class:`~lab.heddle.bundle._pg_store.PgBundleStore` via
    :func:`pg_bundle_registry`). The default backend is unchanged from the original
    file layout, so existing callers see zero behavior change.
    """

    def __init__(
        self,
        root: Path | str | None = None,
        *,
        store: BundleStore | None = None,
        deploy_evaluator: Callable[[AgentSystemBundle], list[str]] | None = None,
    ) -> None:
        if store is None:
            # Lazy import breaks the registry ⇄ _store cycle (``_store`` imports the
            # types + guard from this module, so this module must not import it at top).
            from lab.heddle.bundle._store import FileBundleStore

            store = FileBundleStore(_resolve_root(root))
        self._store = store
        self._deploy_evaluator = deploy_evaluator

    def get(self, digest: str) -> BundleRecord | None:
        """The record for ``digest``, or ``None`` if it was never registered."""
        return self._store.get(digest)

    def list(self) -> list[BundleRecord]:
        """Every registered record (unordered)."""
        return self._store.list()

    def register(self, bundle: AgentSystemBundle, *, at: datetime | None = None) -> BundleRecord:
        """Register a sealed Bundle as ``declared`` (idempotent — returns any existing record)."""
        bundle.verify_digest()
        stamp = at if at is not None else datetime.now(UTC)
        record = BundleRecord(
            digest=bundle.address,
            manifest=bundle,
            state="declared",
            history=(Transition(to_state="declared", at=stamp),),
        )
        return self._store.insert_declared(record)

    def promote(
        self,
        digest: str,
        to_state: BundleState,
        *,
        at: datetime | None = None,
        note: str = "",
        evidence: str | None = None,
    ) -> BundleRecord:
        """Advance a registered Bundle to ``to_state`` if the transition is legal and guarded.

        The ``deployed`` guard is the deploy-gap-#3 enforcement point: it refuses unless the
        manifest clears every deployability blocker (plus any injected ``deploy_evaluator``
        checks), so a deployed digest is provably a fully-certified digest.
        """
        record = self.get(digest)
        if record is None:
            raise RegistryError(f"digest {digest!r} is not registered")
        _guard(record.state, to_state, record.manifest, self._deploy_evaluator)
        stamp = at if at is not None else datetime.now(UTC)
        transition = Transition(to_state=to_state, at=stamp, note=note, evidence=evidence)
        return self._store.advance(
            digest, from_state=record.state, to_state=to_state, transition=transition
        )


def pg_bundle_registry(
    *, deploy_evaluator: Callable[[AgentSystemBundle], list[str]] | None = None
) -> BundleRegistry:
    """A Postgres-durable :class:`BundleRegistry` (ensure_schema + ``PgBundleStore``).

    Self-provisions the ``030_bundle_registry`` schema against db ``lab`` and returns
    a registry whose persistence is Postgres — the crew/labjobs-style durable backing.
    """
    from lab.heddle.bundle._pg_store import PgBundleStore, ensure_schema

    ensure_schema()
    return BundleRegistry(store=PgBundleStore(), deploy_evaluator=deploy_evaluator)
