"""Common composition evidence envelope — COMP-01 (ADR-014 §5, Decision O).

The SHIPPED bar for the Compositions layer requires a *single typed evidence
envelope preserved across every composition edge* so that composed systems can
be certified rather than trusted on faith. This module is that contract.

An :class:`Envelope` is the thing carried on every composition edge. It wraps
the edge ``content`` (the data flowing through), the ``actor`` that produced it,
an ordered ``lineage`` of the nodes it passed through, and a tuple of
:class:`EvidenceItem` records covering the **five evidence families** ADR-014 §5
names as the harness compositions need beyond single agents:

1. ``SOURCE_SPAN`` — exact ``(source_id, start, end)`` offsets a claim rests on;
2. ``TOOL_RECEIPT`` — an audit-bound record of one real tool call (mirrors
   :class:`lab.platform.agent_runtime.ToolReceipt`);
3. ``ACTOR_IDENTITY`` — who produced the content (attribution / distinctness);
4. ``VERDICT`` — an independent verifier's accept/reject on a claim;
5. ``POST_ACTION_STATE`` — the observed environment state *after* an action ran.

**The honesty invariant (Decision O).** Every evidence family, and the envelope
as a whole, distinguishes exactly three states:

- :attr:`EvidenceStatus.PRESENT` — the evidence exists and is attached;
- :attr:`EvidenceStatus.NOT_APPLICABLE` — the edge legitimately has no evidence
  of that family (a pure transform has no source span);
- :attr:`EvidenceStatus.UNAVAILABLE` — the evidence *should* exist but the
  current instrumentation cannot supply it; it carries a required ``reason``.

An **empty** evidence list is therefore never confused with *irrelevance*
(``not_applicable``) or *missing instrumentation* (``unavailable``), and it can
never read as ``verified``. :attr:`Envelope.verified` is ``True`` only when a
``VERDICT`` item is ``PRESENT`` and its ``valid`` is ``True``. Absence,
``not_applicable``, and ``unavailable`` all read as not-verified — absent
evidence cannot launder into a verified-looking final payload.

Pure in-process value objects — no GPU, no DB, no I/O. Immutable (frozen
pydantic models) and JSON round-trippable.
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum
from typing import Any, cast

from pydantic import BaseModel, ConfigDict, Field, model_validator

from lab.platform.agent_runtime import ToolReceipt


class EvidenceStatus(StrEnum):
    """Honest three-state status for an evidence item / family (Decision O).

    ``PRESENT`` and ``NOT_APPLICABLE`` and ``UNAVAILABLE`` are mutually
    exclusive and jointly exhaustive: an edge that has evidence, an edge that
    legitimately has none, and an edge whose evidence is missing-by-limitation
    are three different facts and must not collapse into one empty list.
    """

    PRESENT = "present"
    NOT_APPLICABLE = "not_applicable"
    UNAVAILABLE = "unavailable"


class EvidenceFamily(StrEnum):
    """The five ADR-014 §5 evidence families carried on every composition edge."""

    SOURCE_SPAN = "source_span"
    TOOL_RECEIPT = "tool_receipt"
    ACTOR_IDENTITY = "actor_identity"
    VERDICT = "verdict"
    POST_ACTION_STATE = "post_action_state"


ALL_FAMILIES: tuple[EvidenceFamily, ...] = tuple(EvidenceFamily)


# ---------------------------------------------------------------------------
# Per-family typed payloads (frozen == hashable, for dedup + round-trip).
# ---------------------------------------------------------------------------


class SourceSpan(BaseModel):
    """An exact offset range in a named source a claim is grounded on."""

    model_config = ConfigDict(frozen=True)

    source_id: str
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    quote: str = ""

    @model_validator(mode="after")
    def _ordered(self) -> SourceSpan:
        if self.end < self.start:
            msg = f"SourceSpan end ({self.end}) precedes start ({self.start})"
            raise ValueError(msg)
        return self

    def slice_of(self, text: str) -> str:
        """Return ``text[start:end]`` (the span's referent in ``text``)."""
        return text[self.start : self.end]

    def in_bounds(self, text: str) -> bool:
        """True iff the span lies within ``text`` (offsets are addressable)."""
        return 0 <= self.start <= self.end <= len(text)


class ToolReceiptEvidence(BaseModel):
    """Audit-bound record of one real tool call (mirror of runtime ToolReceipt)."""

    model_config = ConfigDict(frozen=True)

    call_id: str
    tool_name: str
    actor: str
    outcome: str
    audit_row_hash: str

    @classmethod
    def from_runtime(cls, receipt: ToolReceipt) -> ToolReceiptEvidence:
        """Adapt a :class:`lab.platform.agent_runtime.ToolReceipt`."""
        return cls(
            call_id=receipt.call_id,
            tool_name=receipt.tool_name,
            actor=receipt.actor,
            outcome=receipt.outcome,
            audit_row_hash=receipt.audit_row_hash,
        )


class ActorIdentity(BaseModel):
    """Who produced a piece of content (attribution + distinctness checks)."""

    model_config = ConfigDict(frozen=True)

    actor: str
    role: str = ""


class VerdictEvidence(BaseModel):
    """An independent verifier's accept/reject on a claim.

    ``verifier_actor`` is recorded so a composition can enforce that the
    verifier is a *distinct* actor from the producer (ADR-014 2026-06-17
    critic-distinct-from-proposer amendment).
    """

    model_config = ConfigDict(frozen=True)

    valid: bool
    reason: str = ""
    verifier_actor: str = ""


class PostActionState(BaseModel):
    """The observed environment state *after* an action executed.

    ``observed`` is ``False`` when the action was proposed but the post-state
    was not observed at this boundary — the honest GUI-proposal case
    (COMP-11). A ``PostActionState`` with ``observed=False`` must be carried as
    an ``UNAVAILABLE`` item, never ``PRESENT``.
    """

    model_config = ConfigDict(frozen=True)

    action_id: str
    observed: bool = False
    digest: str = ""
    detail: str = ""


_FAMILY_PAYLOAD_ATTR: dict[EvidenceFamily, str] = {
    EvidenceFamily.SOURCE_SPAN: "source_span",
    EvidenceFamily.TOOL_RECEIPT: "tool_receipt",
    EvidenceFamily.ACTOR_IDENTITY: "actor_identity",
    EvidenceFamily.VERDICT: "verdict",
    EvidenceFamily.POST_ACTION_STATE: "post_action_state",
}


class EvidenceItem(BaseModel):
    """One evidence record: a family, an honest status, and (if PRESENT) a payload.

    Exactly one payload field is set for a ``PRESENT`` item — the one matching
    :attr:`family`. ``NOT_APPLICABLE`` and ``UNAVAILABLE`` items carry no
    payload; ``UNAVAILABLE`` requires a non-empty ``reason``. These invariants
    are enforced at construction, so an ``EvidenceItem`` cannot lie about which
    of the three honest states it is in.
    """

    model_config = ConfigDict(frozen=True)

    family: EvidenceFamily
    status: EvidenceStatus
    actor: str = ""
    reason: str = ""
    source_span: SourceSpan | None = None
    tool_receipt: ToolReceiptEvidence | None = None
    actor_identity: ActorIdentity | None = None
    verdict: VerdictEvidence | None = None
    post_action_state: PostActionState | None = None

    @model_validator(mode="after")
    def _honest_state(self) -> EvidenceItem:
        payload_attr = _FAMILY_PAYLOAD_ATTR[self.family]
        set_payloads = [a for a in _FAMILY_PAYLOAD_ATTR.values() if getattr(self, a) is not None]
        if self.status is EvidenceStatus.PRESENT:
            if getattr(self, payload_attr) is None:
                msg = f"PRESENT {self.family.value} item requires its {payload_attr} payload"
                raise ValueError(msg)
            if set_payloads != [payload_attr]:
                msg = (
                    f"PRESENT {self.family.value} item must set only its own payload; "
                    f"found {set_payloads}"
                )
                raise ValueError(msg)
        else:
            if set_payloads:
                msg = (
                    f"{self.status.value} {self.family.value} item must carry no payload; "
                    f"found {set_payloads}"
                )
                raise ValueError(msg)
            if self.status is EvidenceStatus.UNAVAILABLE and not self.reason.strip():
                msg = f"UNAVAILABLE {self.family.value} item requires a non-empty reason"
                raise ValueError(msg)
        return self

    @property
    def payload(self) -> BaseModel | None:
        """The active typed payload, or ``None`` for non-PRESENT items."""
        attr = _FAMILY_PAYLOAD_ATTR[self.family]
        return cast("BaseModel | None", getattr(self, attr))

    # -- ergonomic constructors -------------------------------------------

    @classmethod
    def source(cls, span: SourceSpan, *, actor: str = "") -> EvidenceItem:
        return cls(
            family=EvidenceFamily.SOURCE_SPAN,
            status=EvidenceStatus.PRESENT,
            actor=actor,
            source_span=span,
        )

    @classmethod
    def receipt(cls, receipt: ToolReceiptEvidence, *, actor: str = "") -> EvidenceItem:
        return cls(
            family=EvidenceFamily.TOOL_RECEIPT,
            status=EvidenceStatus.PRESENT,
            actor=actor or receipt.actor,
            tool_receipt=receipt,
        )

    @classmethod
    def identity(cls, identity: ActorIdentity) -> EvidenceItem:
        return cls(
            family=EvidenceFamily.ACTOR_IDENTITY,
            status=EvidenceStatus.PRESENT,
            actor=identity.actor,
            actor_identity=identity,
        )

    @classmethod
    def verdict_present(cls, verdict: VerdictEvidence, *, actor: str = "") -> EvidenceItem:
        return cls(
            family=EvidenceFamily.VERDICT,
            status=EvidenceStatus.PRESENT,
            actor=actor or verdict.verifier_actor,
            verdict=verdict,
        )

    @classmethod
    def post_state(cls, state: PostActionState, *, actor: str = "") -> EvidenceItem:
        # An unobserved post-state is not PRESENT evidence — the caller must
        # route it through ``unavailable`` instead (guards COMP-11 honesty).
        if not state.observed:
            msg = "post_state() requires observed=True; use EvidenceItem.unavailable(...) otherwise"
            raise ValueError(msg)
        return cls(
            family=EvidenceFamily.POST_ACTION_STATE,
            status=EvidenceStatus.PRESENT,
            actor=actor,
            post_action_state=state,
        )

    @classmethod
    def not_applicable(
        cls, family: EvidenceFamily, *, actor: str = "", reason: str = ""
    ) -> EvidenceItem:
        return cls(
            family=family,
            status=EvidenceStatus.NOT_APPLICABLE,
            actor=actor,
            reason=reason,
        )

    @classmethod
    def unavailable(cls, family: EvidenceFamily, *, reason: str, actor: str = "") -> EvidenceItem:
        return cls(
            family=family,
            status=EvidenceStatus.UNAVAILABLE,
            actor=actor,
            reason=reason,
        )


class _Unset:
    """Sentinel so ``merge(content=None)`` is distinguishable from default."""

    _singleton: _Unset | None = None

    def __new__(cls) -> _Unset:
        if cls._singleton is None:
            cls._singleton = super().__new__(cls)
        return cls._singleton

    def __repr__(self) -> str:  # pragma: no cover - trivial
        return "<UNSET>"


_UNSET: Any = _Unset()


def _dedup(items: Iterable[EvidenceItem]) -> tuple[EvidenceItem, ...]:
    """Order-preserving dedup of identical evidence items."""
    seen: set[EvidenceItem] = set()
    out: list[EvidenceItem] = []
    for item in items:
        if item in seen:
            continue
        seen.add(item)
        out.append(item)
    return tuple(out)


class Envelope(BaseModel):
    """The typed evidence carrier threaded across every composition edge.

    Immutable: every mutator returns a new :class:`Envelope`. ``content`` is the
    edge payload; ``items`` is the deduplicated evidence; ``lineage`` is the
    ordered path of node actors this envelope has flowed through.
    """

    model_config = ConfigDict(frozen=True)

    content: Any = None
    actor: str = ""
    items: tuple[EvidenceItem, ...] = ()
    lineage: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _dedup_items(self) -> Envelope:
        deduped = _dedup(self.items)
        if deduped != self.items:
            object.__setattr__(self, "items", deduped)
        return self

    # -- construction helpers ---------------------------------------------

    @classmethod
    def of(
        cls,
        content: Any,
        *,
        actor: str = "",
        items: Iterable[EvidenceItem] = (),
    ) -> Envelope:
        """Seed an envelope for ``content`` produced by ``actor``.

        The producing actor is recorded both as ``actor`` and as the first
        ``lineage`` hop (attribution), plus an ``ACTOR_IDENTITY`` evidence item
        so downstream distinctness checks have a record to read.
        """
        seed: list[EvidenceItem] = list(items)
        lineage: tuple[str, ...] = ()
        if actor:
            seed.append(EvidenceItem.identity(ActorIdentity(actor=actor)))
            lineage = (actor,)
        return cls(content=content, actor=actor, items=tuple(seed), lineage=lineage)

    def with_content(self, content: Any) -> Envelope:
        """Return a copy carrying new ``content`` and the same evidence/lineage."""
        return self.model_copy(update={"content": content})

    def add(self, *items: EvidenceItem) -> Envelope:
        """Return a copy with ``items`` appended (deduplicated)."""
        return self.model_copy(update={"items": _dedup((*self.items, *items))})

    def extend_lineage(self, actor: str) -> Envelope:
        """Record that the envelope passed through ``actor`` (attribution)."""
        if not actor:
            return self
        return self.model_copy(update={"lineage": (*self.lineage, actor), "actor": actor})

    def merge(self, other: Envelope, *, content: Any = _UNSET) -> Envelope:
        """Fan-in merge: union the two envelopes' evidence + lineage.

        Evidence is deduplicated; lineage is concatenated in order (a merged
        node genuinely visited both parents). ``content`` defaults to this
        envelope's content unless overridden — the caller owns the reduce.
        """
        new_content = self.content if content is _UNSET else content
        return Envelope(
            content=new_content,
            actor=self.actor,
            items=_dedup((*self.items, *other.items)),
            lineage=(*self.lineage, *other.lineage),
        )

    # -- honest status queries --------------------------------------------

    def items_for(self, family: EvidenceFamily) -> tuple[EvidenceItem, ...]:
        return tuple(i for i in self.items if i.family is family)

    def family_status(self, family: EvidenceFamily) -> EvidenceStatus | None:
        """Aggregate honest status for ``family``.

        PRESENT dominates (any present evidence makes the family present);
        else UNAVAILABLE (an honest named gap) dominates NOT_APPLICABLE; a
        family with no items at all returns ``None`` (undeclared).
        """
        statuses = {i.status for i in self.items_for(family)}
        if not statuses:
            return None
        if EvidenceStatus.PRESENT in statuses:
            return EvidenceStatus.PRESENT
        if EvidenceStatus.UNAVAILABLE in statuses:
            return EvidenceStatus.UNAVAILABLE
        return EvidenceStatus.NOT_APPLICABLE

    @property
    def present_families(self) -> frozenset[EvidenceFamily]:
        return frozenset(f for f in ALL_FAMILIES if self.family_status(f) is EvidenceStatus.PRESENT)

    @property
    def verdicts(self) -> tuple[VerdictEvidence, ...]:
        out: list[VerdictEvidence] = []
        for item in self.items_for(EvidenceFamily.VERDICT):
            if item.status is EvidenceStatus.PRESENT and item.verdict is not None:
                out.append(item.verdict)
        return tuple(out)

    @property
    def verified(self) -> bool:
        """True iff a VERDICT item is PRESENT and ``valid`` (Decision O honesty).

        An empty evidence list, a ``not_applicable`` verdict, or an
        ``unavailable`` verdict all read as **not** verified.
        """
        return any(v.valid for v in self.verdicts)

    def verified_by_distinct_actor(self) -> bool:
        """``verified`` AND at least one accepting verdict's verifier differs
        from the content producer (critic-distinct-from-proposer, ADR-014)."""
        return any(
            v.valid and v.verifier_actor and v.verifier_actor != self.actor for v in self.verdicts
        )

    # -- serialization -----------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="python")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Envelope:
        return cls.model_validate(data)


#: A canonical empty envelope (no content, no evidence, no lineage).
EMPTY: Envelope = Envelope()


def as_envelope(value: Any, *, actor: str = "") -> Envelope:
    """Coerce ``value`` to an :class:`Envelope`.

    Already-enveloped values pass through unchanged (so a primitive can call
    this idempotently on edge inputs); a bare value is wrapped with
    :meth:`Envelope.of`. This is the adapter every primitive uses to accept
    both legacy raw payloads and envelope-carrying edges.
    """
    if isinstance(value, Envelope):
        return value
    return Envelope.of(value, actor=actor)


__all__ = [
    "ALL_FAMILIES",
    "EMPTY",
    "ActorIdentity",
    "Envelope",
    "EvidenceFamily",
    "EvidenceItem",
    "EvidenceStatus",
    "PostActionState",
    "SourceSpan",
    "ToolReceiptEvidence",
    "VerdictEvidence",
    "as_envelope",
]
