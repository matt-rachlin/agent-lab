"""Storage backend for the Bundle lifecycle registry (ADR-079 §2).

The registry's state machine and its guards are the load-bearing contract and are
storage-agnostic; this module is where the *persistence* lives behind a small
:class:`BundleStore` protocol. :class:`FileBundleStore` lifts the original
file-backed I/O verbatim (one JSON record per digest); :class:`PgBundleStore`
(in :mod:`lab.heddle.bundle._pg_store`) is the Postgres-durable sibling.

Types (``BundleRecord``, ``Transition``, ``BundleState``, ``RegistryError``) and the
transition guard stay single-sourced in :mod:`lab.heddle.bundle.registry`; this
module imports them, so ``registry`` must not import ``_store`` at module top
(``registry`` imports ``FileBundleStore`` lazily inside ``__init__``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from lab.heddle.bundle.registry import (
    BundleRecord,
    BundleState,
    RegistryError,
    Transition,
)


class BundleStore(Protocol):
    """The persistence surface the registry delegates to (file- or PG-backed)."""

    def get(self, digest: str) -> BundleRecord | None:
        """The record for ``digest``, or ``None`` if it was never registered."""
        ...

    def list(self) -> list[BundleRecord]:
        """Every registered record (unordered / storage-defined order)."""
        ...

    def insert_declared(self, record: BundleRecord) -> BundleRecord:
        """Insert a freshly-``declared`` record, idempotently.

        If a record for ``record.digest`` already exists, return it unchanged (no
        write) — this is the register-is-idempotent contract.
        """
        ...

    def advance(
        self,
        digest: str,
        *,
        from_state: BundleState,
        to_state: BundleState,
        transition: Transition,
    ) -> BundleRecord:
        """Atomically compare-and-advance ``digest`` from ``from_state`` to ``to_state``.

        Appends ``transition`` to the history. Raises :class:`RegistryError` if the
        stored state is not ``from_state`` (a concurrent modification lost the race).
        """
        ...


class FileBundleStore:
    """File-backed store: one JSON record per digest under ``root``.

    Lifts the registry's original ``_path``/``get``/``list``/``_write`` verbatim.
    ``root`` is an already-resolved path (the registry resolves via ``_resolve_root``).
    """

    def __init__(self, root: Path) -> None:
        self.root = root

    def _path(self, digest: str) -> Path:
        # Content-addressed: strip the ``sha256:`` scheme for a flat, filesystem-safe name.
        return self.root / f"{digest.split(':', 1)[-1]}.json"

    def get(self, digest: str) -> BundleRecord | None:
        path = self._path(digest)
        if not path.exists():
            return None
        return BundleRecord.model_validate_json(path.read_text(encoding="utf-8"))

    def list(self) -> list[BundleRecord]:
        if not self.root.exists():
            return []
        return [
            BundleRecord.model_validate_json(p.read_text(encoding="utf-8"))
            for p in sorted(self.root.glob("*.json"))
        ]

    def _write(self, record: BundleRecord) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self._path(record.digest).write_text(
            record.model_dump_json(by_alias=True, indent=2) + "\n", encoding="utf-8"
        )

    def insert_declared(self, record: BundleRecord) -> BundleRecord:
        existing = self.get(record.digest)
        if existing is not None:
            return existing
        self._write(record)
        return record

    def advance(
        self,
        digest: str,
        *,
        from_state: BundleState,
        to_state: BundleState,
        transition: Transition,
    ) -> BundleRecord:
        record = self.get(digest)
        if record is None or record.state != from_state:
            observed = None if record is None else record.state
            raise RegistryError(
                f"cannot advance {digest!r}: expected state {from_state!r}, "
                f"found {observed!r} (concurrent modification?)"
            )
        promoted = record.model_copy(
            update={"state": to_state, "history": (*record.history, transition)}
        )
        self._write(promoted)
        return promoted
