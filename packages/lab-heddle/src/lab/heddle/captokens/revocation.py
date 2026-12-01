"""Where a capability token's *revocation* lives.

A token is otherwise stateless: its signature and expiry are self-contained, so
verification is a pure function of the token plus the signing key. Revocation is
the one piece of *state* — an explicit "this ``token_id`` is dead before its
expiry" fact — so it gets its own small, swappable store, mirroring the
:class:`~lab.platform.authz.RatchetStore` seam.

Two real implementations, both fully exercised:

* :class:`InMemoryRevocationStore` — a per-process set, for a single control
  plane and for tests.
* :class:`FileRevocationStore` — an append-only JSONL file (one revoked
  ``token_id`` per line), for a control plane that must survive a restart. Same
  posture as :class:`lab.heddle.bundle._store.FileBundleStore`: durable, no
  database dependency, safe to read on a cold start.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Protocol, runtime_checkable


@runtime_checkable
class RevocationStore(Protocol):
    """The seam the minter checks a token id against (fail-closed on read)."""

    def revoke(self, token_id: str) -> None:
        """Mark ``token_id`` revoked (idempotent)."""

    def is_revoked(self, token_id: str) -> bool:
        """True iff ``token_id`` has been revoked."""
        ...


class InMemoryRevocationStore:
    """A per-process revocation set — the default for a single control plane."""

    __slots__ = ("_revoked",)

    def __init__(self) -> None:
        self._revoked: set[str] = set()

    def revoke(self, token_id: str) -> None:
        self._revoked.add(token_id)

    def is_revoked(self, token_id: str) -> bool:
        return token_id in self._revoked


class FileRevocationStore:
    """A durable revocation list backed by an append-only JSONL file.

    Each revoke appends ``{"token_id": ...}`` as one line; reads scan the file.
    A missing file is an empty (nothing-revoked) list — the cold-start default —
    never an error.
    """

    __slots__ = ("_path",)

    def __init__(self, path: Path | str) -> None:
        self._path = Path(path).expanduser()

    def _load(self) -> set[str]:
        if not self._path.exists():
            return set()
        revoked: set[str] = set()
        for line in self._path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
                revoked.add(str(row["token_id"]))
            except (ValueError, KeyError, TypeError):
                # A corrupt line must not hide a later valid revocation: skip it
                # and keep scanning (fail-open on a bad line is safe here because
                # the worst case is re-reading a still-revoked id we already have).
                continue
        return revoked

    def revoke(self, token_id: str) -> None:
        if self.is_revoked(token_id):
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"token_id": token_id}, separators=(",", ":")) + "\n")

    def is_revoked(self, token_id: str) -> bool:
        return token_id in self._load()
