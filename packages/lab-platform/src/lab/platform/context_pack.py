"""Canonical typed ``ContextPack`` — CF-05 (Context Fabric layers-to-shipped).

The lab has four incompatible "context" shapes today: ``lab.rag.index.Hit``,
``AgentMemory.render_context`` (a string), the council's ``task: str``, and
Heddle's loose JSON object. None carries *all* evidence classes plus token-budget
state with provenance and integrity. This module is the single versioned,
serializable schema that does.

Design contract (the invariants this layer exists to carry):

* **Discriminated evidence** — every item is one of
  ``kb_hit | working_memory | episodic_memory | tool_evidence``.
* **Stable identity** — every item and every pack has a stable id.
* **Provenance is mandatory** — an item without a ``producer`` is rejected.
* **Integrity digest** — each item stores ``sha256(content)``; a pack whose
  serialized content was mutated without updating the digest fails validation
  (tamper-evident).
* **Explicit token budget** — ``limit / reserved / used / remaining`` plus the
  tokenizer / model-context identity and an explicit list of truncation
  decisions. Negative or over-drawn budgets are rejected.
* **Versioned** — an unknown ``schema_version`` is rejected on load.
* **Deterministic rendering** — :meth:`ContextPack.render` orders items by
  ``(order, item_id)`` so two equal packs render byte-identically.

ADR-017 direction: this schema lives in ``lab.platform`` (above ``lab.rag``).
Adapters translate lower-layer objects *into* the pack; the schema module itself
imports nothing from ``lab.rag`` — :meth:`EvidenceItem.from_kb_hit` reads a
structural ``KbHitLike`` (any object exposing the needed attributes), so the
lightweight schema never pulls in lancedb/torch. Council/Heddle carriers
(CF-06/CF-07) and the Compositions evidence envelope import *these* types rather
than defining competing ones.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, model_validator

#: Current schema version. Bump on any breaking field change; loads of any
#: other version are rejected (see :meth:`ContextPack._check_version`).
SCHEMA_VERSION = "context-pack/v1"

#: The closed set of evidence kinds carried across council/pipeline calls.
EvidenceKind = Literal[
    "kb_hit",
    "working_memory",
    "episodic_memory",
    "tool_evidence",
]

#: Rough chars-per-token used only when a caller asks the module to *estimate*
#: an item's token cost. Callers that have a real tokenizer should pass
#: ``est_tokens`` explicitly.
DEFAULT_CHARS_PER_TOKEN = 4.0


def utc_now_iso() -> str:
    """Current UTC time as an ISO-8601 string (the timestamp field format)."""
    return datetime.now(UTC).isoformat()


def content_digest(content: str) -> str:
    """``sha256`` hex digest of ``content`` — the item integrity anchor."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def estimate_tokens(content: str, chars_per_token: float = DEFAULT_CHARS_PER_TOKEN) -> int:
    """Cheap chars/token estimate for callers without a real tokenizer."""
    if chars_per_token <= 0:
        raise ValueError("chars_per_token must be positive")
    return max(1, round(len(content) / chars_per_token)) if content else 0


@runtime_checkable
class KbHitLike(Protocol):
    """Structural view of ``lab.rag.index.Hit`` used by the kb_hit adapter.

    Declared structurally so ``lab.platform`` never imports ``lab.rag`` (keeps
    the schema module light and the ADR-017 DAG clean). A real ``Hit`` satisfies
    this Protocol.
    """

    chunk_id: str
    text: str
    source_url: str
    section_path: list[str]
    score: float
    authority: str
    retrieved_at: str


class Provenance(BaseModel):
    """Where an evidence item came from. ``producer`` is mandatory."""

    model_config = ConfigDict(frozen=True)

    #: The producing subsystem/agent, e.g. ``"kb_query"``, ``"agent_memory"``,
    #: ``"episodic_store"``, or a worker/body name. Required.
    producer: str = Field(..., min_length=1)
    #: The specific tool that produced it, if any (e.g. ``"kb_query"``).
    tool: str | None = None
    #: The model that produced/observed it, if any.
    model: str | None = None
    #: The run/session id this item was gathered under, if any.
    run_id: str | None = None
    #: When the item was retrieved/produced (ISO-8601 UTC).
    retrieved_at: str = Field(default_factory=utc_now_iso)
    #: When the underlying event was originally observed, if different.
    observed_at: str | None = None


class Span(BaseModel):
    """A citeable character/token/line span inside the source document."""

    model_config = ConfigDict(frozen=True)

    start: int = Field(..., ge=0)
    end: int = Field(..., ge=0)
    unit: Literal["char", "token", "line"] = "char"

    @model_validator(mode="after")
    def _check_order(self) -> Span:
        if self.end < self.start:
            raise ValueError(f"span end ({self.end}) < start ({self.start})")
        return self


class EvidenceItem(BaseModel):
    """One discriminated, provenance-bearing, tamper-evident evidence item."""

    model_config = ConfigDict(frozen=True)

    item_id: str = Field(..., min_length=1)
    kind: EvidenceKind
    content: str
    provenance: Provenance
    source_uri: str | None = None
    span: Span | None = None
    #: Trust state (e.g. a Trust-Spine ``result_trust`` value) if known.
    trust: str | None = None
    #: Source authority tier (e.g. ``"primary"`` / ``"secondary"``).
    authority: str | None = None
    #: Retrieval/rerank score or any ordering-relevant relevance number.
    score: float | None = None
    #: Explicit display order; ties broken by ``item_id`` for determinism.
    order: int = 0
    #: Estimated token cost of ``content`` under the pack's tokenizer.
    est_tokens: int = Field(..., ge=0)
    #: ``sha256(content)``. Must match ``content`` or validation fails.
    digest: str = Field(..., min_length=64, max_length=64)

    @model_validator(mode="after")
    def _check_digest(self) -> EvidenceItem:
        expected = content_digest(self.content)
        if self.digest != expected:
            raise ValueError(
                f"digest mismatch for item {self.item_id!r}: content has been "
                f"mutated (stored {self.digest[:12]}..., recomputed {expected[:12]}...)"
            )
        return self

    # ---- constructors / adapters ---- #

    @classmethod
    def create(
        cls,
        *,
        item_id: str,
        kind: EvidenceKind,
        content: str,
        producer: str,
        source_uri: str | None = None,
        span: Span | None = None,
        trust: str | None = None,
        authority: str | None = None,
        score: float | None = None,
        order: int = 0,
        est_tokens: int | None = None,
        tool: str | None = None,
        model: str | None = None,
        run_id: str | None = None,
        retrieved_at: str | None = None,
        observed_at: str | None = None,
        chars_per_token: float = DEFAULT_CHARS_PER_TOKEN,
    ) -> EvidenceItem:
        """Build an item, computing the digest (and, if omitted, token cost)."""
        prov = Provenance(
            producer=producer,
            tool=tool,
            model=model,
            run_id=run_id,
            retrieved_at=retrieved_at or utc_now_iso(),
            observed_at=observed_at,
        )
        return cls(
            item_id=item_id,
            kind=kind,
            content=content,
            provenance=prov,
            source_uri=source_uri,
            span=span,
            trust=trust,
            authority=authority,
            score=score,
            order=order,
            est_tokens=est_tokens
            if est_tokens is not None
            else estimate_tokens(content, chars_per_token),
            digest=content_digest(content),
        )

    @classmethod
    def from_kb_hit(
        cls,
        hit: KbHitLike,
        *,
        order: int = 0,
        run_id: str | None = None,
        chars_per_token: float = DEFAULT_CHARS_PER_TOKEN,
    ) -> EvidenceItem:
        """Adapt a ``lab.rag.index.Hit`` (structurally) into a ``kb_hit`` item.

        Preserves the citeable ``source_url`` + section path, the retrieval
        score, the source authority, and the ingestion timestamp — the
        provenance the raw ``Hit`` carries.
        """
        section = " / ".join(hit.section_path) if hit.section_path else None
        source_uri = hit.source_url
        if section:
            source_uri = f"{hit.source_url}#{section}"
        return cls.create(
            item_id=f"kb:{hit.chunk_id}",
            kind="kb_hit",
            content=hit.text,
            producer="kb_query",
            tool="kb_query",
            source_uri=source_uri,
            authority=hit.authority,
            score=hit.score,
            order=order,
            run_id=run_id,
            retrieved_at=hit.retrieved_at,
            chars_per_token=chars_per_token,
        )


class TruncationRecord(BaseModel):
    """One explicit truncation/drop decision made while assembling a pack."""

    model_config = ConfigDict(frozen=True)

    item_id: str = Field(..., min_length=1)
    reason: str = Field(..., min_length=1)
    #: Token cost the dropped item *would* have added.
    dropped_tokens: int = Field(..., ge=0)


class TokenBudget(BaseModel):
    """Explicit token-budget state carried with the pack.

    Invariant: ``reserved + used <= limit`` (never over-drawn). ``remaining`` is
    computed, never stored.
    """

    model_config = ConfigDict(frozen=True)

    limit: int = Field(..., gt=0)
    reserved: int = Field(default=0, ge=0)
    used: int = Field(default=0, ge=0)
    #: Identity of the tokenizer used to compute ``used`` (e.g. a model name or
    #: ``"chars/4-estimate"``). Required so a reader knows what the counts mean.
    tokenizer: str = Field(..., min_length=1)
    #: The model whose context window ``limit`` refers to, if applicable.
    model_context: str | None = None

    @model_validator(mode="after")
    def _check_not_overdrawn(self) -> TokenBudget:
        if self.reserved + self.used > self.limit:
            raise ValueError(
                f"budget over-drawn: reserved ({self.reserved}) + used "
                f"({self.used}) > limit ({self.limit})"
            )
        return self

    @property
    def remaining(self) -> int:
        """Tokens still available: ``limit - reserved - used``."""
        return self.limit - self.reserved - self.used


class ContextPack(BaseModel):
    """The canonical cross-layer context pack.

    Carries KB hits, working/episodic memory, and tool evidence as one typed,
    versioned, tamper-evident, budget-aware object across council and pipeline
    calls.
    """

    model_config = ConfigDict(frozen=True)

    schema_version: str = SCHEMA_VERSION
    pack_id: str = Field(..., min_length=1)
    created_at: str = Field(default_factory=utc_now_iso)
    items: list[EvidenceItem] = Field(default_factory=list)
    budget: TokenBudget
    truncations: list[TruncationRecord] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_version(self) -> ContextPack:
        if self.schema_version != SCHEMA_VERSION:
            raise ValueError(
                f"unknown ContextPack schema_version {self.schema_version!r} "
                f"(this build reads {SCHEMA_VERSION!r})"
            )
        return self

    @model_validator(mode="after")
    def _check_used_matches_items(self) -> ContextPack:
        item_tokens = sum(i.est_tokens for i in self.items)
        if item_tokens != self.budget.used:
            raise ValueError(
                f"budget.used ({self.budget.used}) != sum of kept item tokens "
                f"({item_tokens}); the pack's accounting is inconsistent"
            )
        return self

    # ---- deterministic views ---- #

    def ordered_items(self) -> list[EvidenceItem]:
        """Items sorted by ``(order, item_id)`` — deterministic and stable."""
        return sorted(self.items, key=lambda i: (i.order, i.item_id))

    def items_of_kind(self, kind: EvidenceKind) -> list[EvidenceItem]:
        """All items of one evidence kind, in deterministic order."""
        return [i for i in self.ordered_items() if i.kind == kind]

    def render(self) -> str:
        """Render the pack to a deterministic prompt block.

        Byte-identical for two packs with equal items (order-independent input).
        Each item is labelled with its kind + citeable source.
        """
        lines: list[str] = [f"# Context pack {self.pack_id} ({self.schema_version})"]
        for item in self.ordered_items():
            cite = item.source_uri or item.provenance.producer
            lines.append(f"\n## [{item.kind}] {cite}")
            if item.score is not None:
                lines.append(f"(score={item.score:.4f})")
            lines.append(item.content)
        return "\n".join(lines) + "\n"

    # ---- assembly with budget enforcement ---- #

    @classmethod
    def assemble(
        cls,
        *,
        pack_id: str,
        candidates: list[EvidenceItem],
        limit: int,
        tokenizer: str,
        reserved: int = 0,
        model_context: str | None = None,
    ) -> ContextPack:
        """Greedily fit ``candidates`` (in their given order) under ``limit``.

        Items that do not fit in the remaining budget are dropped and recorded
        as explicit :class:`TruncationRecord` entries — never silently cut. The
        resulting pack's ``budget.used`` exactly equals the kept items' tokens.
        """
        if reserved > limit:
            raise ValueError(f"reserved ({reserved}) exceeds limit ({limit})")
        usable = limit - reserved
        kept: list[EvidenceItem] = []
        truncations: list[TruncationRecord] = []
        used = 0
        for item in candidates:
            if used + item.est_tokens <= usable:
                kept.append(item)
                used += item.est_tokens
            else:
                truncations.append(
                    TruncationRecord(
                        item_id=item.item_id,
                        reason="budget_exceeded",
                        dropped_tokens=item.est_tokens,
                    )
                )
        budget = TokenBudget(
            limit=limit,
            reserved=reserved,
            used=used,
            tokenizer=tokenizer,
            model_context=model_context,
        )
        return cls(
            pack_id=pack_id,
            items=kept,
            budget=budget,
            truncations=truncations,
        )


__all__ = [
    "DEFAULT_CHARS_PER_TOKEN",
    "SCHEMA_VERSION",
    "ContextPack",
    "EvidenceItem",
    "EvidenceKind",
    "KbHitLike",
    "Provenance",
    "Span",
    "TokenBudget",
    "TruncationRecord",
    "content_digest",
    "estimate_tokens",
    "utc_now_iso",
]
