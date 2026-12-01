"""The vault — the run-scoped token↔value map that never leaves the local tier.

Spec of record §5.2 + N3. The vault holds ``token → value`` keyed by ``run_id``,
in local storage. De-tokenization (:meth:`Vault.resolve`) happens **only** on the
local tier — a value is never placed in a :class:`~lab.platform.result_boundary.envelope.Crossing`.

Two properties this module guarantees:

- **Deterministic tokens within a run (N3).** The same ``(entity_type, value)``
  always maps to the same token id within a run, so the orchestrator can reason
  over structure (``expected == found`` iff the same token). Opaque across runs:
  a fresh :class:`Vault` for a different ``run_id`` allocates its own indices.
- **A clear persistence seam.** :class:`VaultSink` is the abstract storage
  interface; the default :class:`InMemoryVaultSink` keeps everything in process
  memory (destroyed at run end). A pipeline with a ``vault_retention: matter``
  policy plugs a local-only durable sink here without touching the boundary.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from lab.platform.result_boundary.envelope import Token


class VaultMiss(KeyError):
    """A referenced token has no value in the vault (§8 → ``status: error``)."""


class VaultSink(ABC):
    """The persistence seam for a vault. All methods are run-scoped.

    Implementations must be local-only (no network) and must preserve N3:
    :meth:`token_for_value` returns the previously-allocated token id for a
    repeated ``(run_id, entity_type, value)`` so :meth:`Vault.store` is
    deterministic within a run.
    """

    @abstractmethod
    def value_for_token(self, run_id: str, token_id: str) -> str | None:
        """Return the value behind ``token_id`` in ``run_id``, or ``None``."""

    @abstractmethod
    def token_for_value(self, run_id: str, entity_type: str, value: str) -> str | None:
        """Return the token id previously assigned to ``value`` (N3), or ``None``."""

    @abstractmethod
    def put(self, run_id: str, entity_type: str, token_id: str, value: str) -> None:
        """Persist both directions of a ``token_id ↔ value`` mapping."""

    @abstractmethod
    def next_index(self, run_id: str, entity_type: str) -> int:
        """Allocate and return the next 1-based running index for ``entity_type``."""

    @abstractmethod
    def values(self, run_id: str) -> tuple[str, ...]:
        """All vaulted values for ``run_id`` (local-only; used by the wiring check)."""


class InMemoryVaultSink(VaultSink):
    """Default in-memory sink. Everything is destroyed when the object is dropped."""

    def __init__(self) -> None:
        # (run_id, token_id) -> value
        self._by_token: dict[tuple[str, str], str] = {}
        # (run_id, entity_type, value) -> token_id
        self._by_value: dict[tuple[str, str, str], str] = {}
        # (run_id, entity_type) -> last index handed out
        self._counters: dict[tuple[str, str], int] = {}

    def value_for_token(self, run_id: str, token_id: str) -> str | None:
        return self._by_token.get((run_id, token_id))

    def token_for_value(self, run_id: str, entity_type: str, value: str) -> str | None:
        return self._by_value.get((run_id, entity_type, value))

    def put(self, run_id: str, entity_type: str, token_id: str, value: str) -> None:
        self._by_token[(run_id, token_id)] = value
        self._by_value[(run_id, entity_type, value)] = token_id

    def next_index(self, run_id: str, entity_type: str) -> int:
        key = (run_id, entity_type)
        nxt = self._counters.get(key, 0) + 1
        self._counters[key] = nxt
        return nxt

    def values(self, run_id: str) -> tuple[str, ...]:
        return tuple(v for (r, _tok), v in self._by_token.items() if r == run_id)


class Vault:
    """A run-scoped token↔value map (§5.2). One instance per ``run_id``."""

    def __init__(self, run_id: str, *, sink: VaultSink | None = None) -> None:
        if not run_id:
            raise ValueError("Vault requires a non-empty run_id")
        self.run_id = run_id
        self._sink: VaultSink = sink if sink is not None else InMemoryVaultSink()

    def store(self, value: str, entity_type: str = "TOK") -> Token:
        """Vault ``value`` under ``entity_type`` and return its opaque token.

        Deterministic within the run (N3): a repeated ``value`` of the same
        ``entity_type`` returns the identical :class:`Token`.
        """
        existing = self._sink.token_for_value(self.run_id, entity_type, value)
        if existing is not None:
            return Token(id=existing)
        idx = self._sink.next_index(self.run_id, entity_type)
        token_id = f"{entity_type}_{idx}"
        self._sink.put(self.run_id, entity_type, token_id, value)
        return Token(id=token_id)

    def resolve(self, token: Token | str) -> str:
        """Local-only de-tokenization. Raises :class:`VaultMiss` if absent (§8)."""
        token_id = token.id if isinstance(token, Token) else token
        value = self._sink.value_for_token(self.run_id, token_id)
        if value is None:
            raise VaultMiss(token_id)
        return value

    def try_resolve(self, token: Token | str) -> str | None:
        """Like :meth:`resolve` but returns ``None`` instead of raising."""
        token_id = token.id if isinstance(token, Token) else token
        return self._sink.value_for_token(self.run_id, token_id)

    def contains(self, token: Token | str) -> bool:
        """Whether ``token`` resolves in this run's vault."""
        return self.try_resolve(token) is not None

    def values(self) -> tuple[str, ...]:
        """All vaulted values for this run (local-only; drives the wiring check)."""
        return self._sink.values(self.run_id)


__all__ = ["InMemoryVaultSink", "Vault", "VaultMiss", "VaultSink"]
