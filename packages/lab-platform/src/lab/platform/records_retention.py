"""G-C2: compliant recordkeeping over the result-boundary provenance log.

This is the recordkeeping/immutability closer for the Privileged Core compliance
layer (``docs/research/regulatory-compliance-readiness-2026-07-12.md`` §3, row
**G-C2**). It turns the append-only :class:`~lab.platform.result_boundary.provenance.ProvenanceLog`
into a *regulator-legible* store that satisfies the stable intersection of

* **EU AI Act Art. 12** — automatic logging retained for the operative period,
* **SEC 17a-4** — WORM (write-once-read-many), non-rewritable, non-erasable,
* **BSA / SAR** — 5-year supporting-document retention,
* **21 CFR Part 11** — attributable e-records + an audit trail of the store itself,
* **SOX / PCAOB AS 1215** — workpaper retention.

The four controls this module adds on top of the existing provenance log:

1. **Immutability / WORM + tamper-evidence** — :class:`WormProvenanceSink` is a
   :class:`~lab.platform.result_boundary.provenance.ProvenanceSink` whose every
   appended record is hash-chained to the prior one (content hash + prev hash →
   this hash, mirroring :func:`lab.platform.control._action_row_hash`). Any
   post-hoc edit breaks the chain; :meth:`WormProvenanceSink.verify_chain`
   reports the first break index. No update/delete API is exposed.
2. **Retention schedule** — :class:`RetentionPolicy` maps each
   :class:`RecordClass` to a duration + a legal-basis note and computes each
   record's ``retain_until`` from *the record's own creation timestamp* (never
   wall-clock; see :meth:`RetentionPolicy.retain_until`).
3. **Legal hold** — :class:`LegalHold` freezes matching records from any
   retention purge until released; a held record survives even past retention.
4. **Retention enforcement + e-discovery** — :meth:`WormProvenanceSink.purge_expired`
   disposes only records past retention AND not under hold, tombstoning them so
   the surviving hash chain still verifies, and returns an auditable
   :class:`PurgeReport`. :meth:`WormProvenanceSink.export` produces an
   :class:`ExportBundle` (by time-range / class / matter) with the chain
   verification (and optional Ed25519 signature) attached, so the export is
   provably complete and untampered.

Every mutating operation (append / place-hold / release-hold / purge) is itself
logged as an :class:`AuditEvent` (Part 11 audit trail), attributable to an actor.

Reuse: the chain primitive is ``hashlib.sha256`` over a canonical JSON encoding,
matching the existing audit chains in :mod:`lab.platform.control` /
:mod:`lab.platform.trust`. The optional export attestation reuses
:mod:`lab.platform.signing` (Ed25519) rather than a new signing scheme.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from lab.platform import signing
from lab.platform.result_boundary.provenance import ProvenanceRecord, ProvenanceSink

# One Julian year in days — retention schedules are expressed in years; using a
# fixed day count keeps ``retain_until`` deterministic for fixed test timestamps
# (regulatory tolerances are far coarser than the leap-day rounding this incurs).
_DAYS_PER_YEAR = 365.25


class RecordClass(StrEnum):
    """A recordkeeping class; each maps to a retention rule in a policy.

    The examples in the G-C2 row: a boundary crossing, a suspicious-activity
    report, an audit workpaper. Investment-research records carry their own
    (shorter) FINRA/SEC schedule.
    """

    PROVENANCE_CROSSING = "provenance_crossing"
    SAR = "sar"
    AUDIT_WORKPAPER = "audit_workpaper"
    INVESTMENT_RESEARCH = "investment_research"


class RetentionRule(BaseModel):
    """Retention schedule for one :class:`RecordClass`."""

    model_config = ConfigDict(frozen=True)

    record_class: RecordClass
    retention_years: float = Field(..., gt=0, description="Minimum retention in years.")
    legal_basis: str = Field(..., min_length=1, description="The regime the duration derives from.")


class RetentionPolicy:
    """A retention schedule: :class:`RecordClass` → :class:`RetentionRule`.

    ``retain_until`` computes a record's disposal-eligibility date from the
    record's own creation timestamp plus the class's minimum retention. It does
    *not* read wall-clock — the caller supplies ``now`` only to
    :meth:`WormProvenanceSink.purge_expired`, per the lab convention that
    ``Date.now``-style calls stay out of library logic.
    """

    def __init__(
        self,
        rules: Iterable[RetentionRule],
        *,
        default_rule: RetentionRule | None = None,
    ) -> None:
        self._rules: dict[RecordClass, RetentionRule] = {r.record_class: r for r in rules}
        self._default_rule = default_rule

    @classmethod
    def default(cls) -> RetentionPolicy:
        """The stable-intersection default schedule (see module docstring)."""
        return cls(
            [
                RetentionRule(
                    record_class=RecordClass.PROVENANCE_CROSSING,
                    retention_years=6.0,
                    legal_basis="SEC 17a-4(b) books-and-records (6yr) — the WORM floor above "
                    "EU AI Act Art. 12's 6-month minimum for high-risk logs.",
                ),
                RetentionRule(
                    record_class=RecordClass.SAR,
                    retention_years=5.0,
                    legal_basis="31 CFR 1020.320(c) — SAR + supporting documentation, 5 years.",
                ),
                RetentionRule(
                    record_class=RecordClass.AUDIT_WORKPAPER,
                    retention_years=7.0,
                    legal_basis="SOX §802 / PCAOB AS 1215 — audit workpapers, 7 years.",
                ),
                RetentionRule(
                    record_class=RecordClass.INVESTMENT_RESEARCH,
                    retention_years=3.0,
                    legal_basis="SEC 17a-4 / FINRA 2241 — research records, 3 years.",
                ),
            ]
        )

    def rule_for(self, record_class: RecordClass) -> RetentionRule:
        """The rule for ``record_class`` (or the policy default). Raises if neither."""
        rule = self._rules.get(record_class)
        if rule is not None:
            return rule
        if self._default_rule is not None:
            return self._default_rule
        raise KeyError(f"no retention rule for record class {record_class.value!r}")

    def retain_until(self, record: ProvenanceRecord, record_class: RecordClass) -> datetime:
        """The disposal-eligibility instant = ``record`` creation + class retention.

        Independent of the current time by construction; ``now`` is *not* a
        parameter here (it would be unused) — retention enforcement takes it in
        :meth:`WormProvenanceSink.purge_expired`.
        """
        created = datetime.fromisoformat(record.ts)
        rule = self.rule_for(record_class)
        return created + timedelta(days=rule.retention_years * _DAYS_PER_YEAR)


class LegalHold:
    """A litigation/investigation hold freezing every record matching ``predicate``.

    Not a frozen model because ``predicate`` is a callable and ``active`` toggles
    on release. A released hold is retained (deactivated, not deleted) so
    e-discovery :meth:`WormProvenanceSink.export` can still resolve its matter.
    """

    def __init__(self, matter_id: str, predicate: Callable[[ProvenanceRecord], bool]) -> None:
        if not matter_id:
            raise ValueError("matter_id must be non-empty")
        self.matter_id = matter_id
        self.predicate = predicate
        self.active = True

    def matches(self, record: ProvenanceRecord) -> bool:
        return self.predicate(record)


class _ChainEntry(BaseModel):
    """One hash-chained slot in the WORM store (an internal, frozen wrapper).

    ``record`` is ``None`` once the slot is tombstoned by a retention purge — the
    payload is destroyed but the ``entry_hash`` commitment is retained so the
    surviving chain still links and verifies (compliant disposal, not deletion).
    """

    model_config = ConfigDict(frozen=True)

    index: int
    record: ProvenanceRecord | None
    record_class: RecordClass
    prev_hash: str | None
    entry_hash: str
    purged: bool = False
    purged_at: str | None = None
    purge_reason: str | None = None


class ChainVerification(BaseModel):
    """Result of :meth:`WormProvenanceSink.verify_chain`."""

    model_config = ConfigDict(frozen=True)

    intact: bool
    first_break_index: int | None
    n_records: int
    n_purged: int
    tip_hash: str | None
    reason: str = ""


class AuditEvent(BaseModel):
    """A Part 11 audit-trail entry: attributable record of a store operation."""

    model_config = ConfigDict(frozen=True)

    ts: str
    actor: str
    action: Literal["append", "place_hold", "release_hold", "purge"]
    detail: str = ""


class PurgeOutcome(BaseModel):
    """Per-record disposition from a :meth:`WormProvenanceSink.purge_expired` run."""

    model_config = ConfigDict(frozen=True)

    index: int
    crossing_id: str
    record_class: RecordClass
    action: Literal["purged", "retained_within_retention", "retained_legal_hold"]
    retain_until: str
    held_by: str | None = None


class PurgeReport(BaseModel):
    """Auditable outcome of a purge run — what was disposed, what was kept, why."""

    model_config = ConfigDict(frozen=True)

    now: str
    purged: list[PurgeOutcome] = Field(default_factory=list)
    retained: list[PurgeOutcome] = Field(default_factory=list)


class ExportQuery(BaseModel):
    """E-discovery selection criteria (all optional; unset ⇒ unconstrained)."""

    model_config = ConfigDict(frozen=True)

    start_ts: str | None = None
    end_ts: str | None = None
    record_class: RecordClass | None = None
    matter_id: str | None = None


class ExportBundle(BaseModel):
    """A produced e-discovery export with a completeness + integrity attestation."""

    model_config = ConfigDict(frozen=True)

    generated_at: str
    query: ExportQuery
    records: list[ProvenanceRecord] = Field(default_factory=list)
    record_classes: list[RecordClass] = Field(default_factory=list)
    verification: ChainVerification
    signature: str | None = Field(
        default=None, description="Ed25519 hex signature over the attestation (optional)."
    )


def _canonical(obj: object) -> str:
    """Canonical JSON: sorted keys, tight separators — stable across processes."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def _entry_hash(prev_hash: str | None, record: ProvenanceRecord) -> str:
    """Bind a record to its predecessor's hash (sha256, mirrors control.py)."""
    payload = _canonical({"prev": prev_hash, "record": record.model_dump(mode="json")})
    return hashlib.sha256(payload.encode()).hexdigest()


def _attestation_message(generated_at: str, verification: ChainVerification) -> str:
    """The signed message binding an export to its chain state (sign/verify share this)."""
    return _canonical(
        {
            "generated_at": generated_at,
            "tip_hash": verification.tip_hash,
            "intact": verification.intact,
            "first_break_index": verification.first_break_index,
            "n_records": verification.n_records,
            "n_purged": verification.n_purged,
        }
    )


def verify_export_signature(public_pem: bytes, bundle: ExportBundle) -> bool:
    """Verify an :class:`ExportBundle`'s attestation signature (reuses signing.verify)."""
    if bundle.signature is None:
        return False
    message = _attestation_message(bundle.generated_at, bundle.verification)
    return signing.verify(public_pem, message, bundle.signature)


class WormProvenanceSink(ProvenanceSink):
    """Append-only, tamper-evident, retention-governed provenance sink (WORM).

    Implements the :class:`~lab.platform.result_boundary.provenance.ProvenanceSink`
    Protocol, so it drops into ``CrossContext.for_run(..., provenance=ProvenanceLog(sink))``
    in place of the in-memory / JSONL sinks. It exposes **no** update or delete
    method; the only disposal path is :meth:`purge_expired`, gated by retention +
    legal hold and fully audit-logged.
    """

    def __init__(
        self,
        policy: RetentionPolicy | None = None,
        *,
        default_record_class: RecordClass = RecordClass.PROVENANCE_CROSSING,
    ) -> None:
        self._policy = policy if policy is not None else RetentionPolicy.default()
        self._default_record_class = default_record_class
        self._entries: list[_ChainEntry] = []
        self._holds: dict[str, LegalHold] = {}
        self._audit: list[AuditEvent] = []

    # -- WORM append (ProvenanceSink Protocol + QueryableSink) --------------

    def append(self, record: ProvenanceRecord) -> None:
        """Append one record under the sink's default record class (Protocol method)."""
        self.append_classified(record, self._default_record_class)

    def append_classified(self, record: ProvenanceRecord, record_class: RecordClass) -> None:
        """Append one record, hash-chained to the tip, tagged with a record class."""
        prev_hash = self._entries[-1].entry_hash if self._entries else None
        entry_hash = _entry_hash(prev_hash, record)
        self._entries.append(
            _ChainEntry(
                index=len(self._entries),
                record=record,
                record_class=record_class,
                prev_hash=prev_hash,
                entry_hash=entry_hash,
            )
        )
        self._log_audit(record.ts, record.agent, "append", f"crossing {record.crossing_id}")

    def records(self) -> tuple[ProvenanceRecord, ...]:
        """Live (non-purged) records — satisfies the ``QueryableSink`` Protocol."""
        return tuple(e.record for e in self._entries if e.record is not None)

    def entries(self) -> tuple[_ChainEntry, ...]:
        """All chain slots incl. tombstones (read-only view for audit/inspection)."""
        return tuple(self._entries)

    def audit_trail(self) -> tuple[AuditEvent, ...]:
        """The Part 11 audit trail of store operations, in order."""
        return tuple(self._audit)

    # -- tamper-evidence ---------------------------------------------------

    def verify_chain(self) -> ChainVerification:
        """Recompute the hash chain; report intactness + the first break index.

        A break is either a **linkage** mismatch (an entry's ``prev_hash`` no
        longer equals its predecessor's ``entry_hash``) or a **content** mismatch
        (a live entry's recomputed hash no longer equals its stored
        ``entry_hash`` — i.e. the payload was edited). Tombstoned (purged) slots
        keep their commitment and are checked for linkage only.
        """
        prev: str | None = None
        n_purged = sum(1 for e in self._entries if e.purged)
        for i, entry in enumerate(self._entries):
            if entry.prev_hash != prev:
                return ChainVerification(
                    intact=False,
                    first_break_index=i,
                    n_records=len(self._entries),
                    n_purged=n_purged,
                    tip_hash=None,
                    reason=f"linkage break at index {i}: "
                    f"prev_hash {entry.prev_hash!r} != expected {prev!r}",
                )
            if not entry.purged:
                assert entry.record is not None  # invariant: live ⇒ payload present
                recomputed = _entry_hash(entry.prev_hash, entry.record)
                if recomputed != entry.entry_hash:
                    return ChainVerification(
                        intact=False,
                        first_break_index=i,
                        n_records=len(self._entries),
                        n_purged=n_purged,
                        tip_hash=None,
                        reason=f"content tampered at index {i}: recomputed hash != stored",
                    )
            prev = entry.entry_hash
        return ChainVerification(
            intact=True,
            first_break_index=None,
            n_records=len(self._entries),
            n_purged=n_purged,
            tip_hash=self._entries[-1].entry_hash if self._entries else None,
        )

    # -- legal hold --------------------------------------------------------

    def place_hold(self, hold: LegalHold, *, actor: str, now: datetime) -> None:
        """Place (or re-activate) a legal hold; freezes matching records from purge."""
        hold.active = True
        self._holds[hold.matter_id] = hold
        n = sum(1 for e in self._entries if e.record is not None and hold.matches(e.record))
        self._log_audit(now.isoformat(), actor, "place_hold", f"{hold.matter_id}: {n} match")

    def release_hold(self, matter_id: str, *, actor: str, now: datetime) -> None:
        """Release a hold; its records become purge-eligible again once past retention."""
        hold = self._holds.get(matter_id)
        if hold is None:
            raise KeyError(f"no legal hold for matter {matter_id!r}")
        hold.active = False
        self._log_audit(now.isoformat(), actor, "release_hold", matter_id)

    def _active_hold_for(self, record: ProvenanceRecord) -> LegalHold | None:
        for hold in self._holds.values():
            if hold.active and hold.matches(record):
                return hold
        return None

    # -- retention enforcement --------------------------------------------

    def purge_expired(self, now: datetime, *, actor: str) -> PurgeReport:
        """Dispose records past retention AND not under legal hold; audit the run.

        Disposal tombstones the slot (drops the payload, keeps the hash
        commitment) so :meth:`verify_chain` still passes over the survivors.
        Never silent: every live record's disposition (purged /
        retained-within-retention / retained-legal-hold) is in the report.
        """
        purged: list[PurgeOutcome] = []
        retained: list[PurgeOutcome] = []
        for i, entry in enumerate(self._entries):
            if entry.purged or entry.record is None:
                continue
            record = entry.record
            expiry = self._policy.retain_until(record, entry.record_class)
            hold = self._active_hold_for(record)
            if hold is not None:
                retained.append(
                    PurgeOutcome(
                        index=i,
                        crossing_id=record.crossing_id,
                        record_class=entry.record_class,
                        action="retained_legal_hold",
                        retain_until=expiry.isoformat(),
                        held_by=hold.matter_id,
                    )
                )
                continue
            if now >= expiry:
                self._entries[i] = entry.model_copy(
                    update={
                        "record": None,
                        "purged": True,
                        "purged_at": now.isoformat(),
                        "purge_reason": f"retention expired {expiry.isoformat()}",
                    }
                )
                purged.append(
                    PurgeOutcome(
                        index=i,
                        crossing_id=record.crossing_id,
                        record_class=entry.record_class,
                        action="purged",
                        retain_until=expiry.isoformat(),
                    )
                )
            else:
                retained.append(
                    PurgeOutcome(
                        index=i,
                        crossing_id=record.crossing_id,
                        record_class=entry.record_class,
                        action="retained_within_retention",
                        retain_until=expiry.isoformat(),
                    )
                )
        self._log_audit(
            now.isoformat(),
            actor,
            "purge",
            f"{len(purged)} purged, {len(retained)} retained",
        )
        return PurgeReport(now=now.isoformat(), purged=purged, retained=retained)

    # -- e-discovery export ------------------------------------------------

    def export(
        self,
        query: ExportQuery,
        *,
        now: datetime,
        signing_key: bytes | None = None,
    ) -> ExportBundle:
        """Retrieve records by time-range / class / matter with a chain attestation.

        The bundle carries the store's :meth:`verify_chain` result so the export
        is provably complete + untampered. If ``signing_key`` (an Ed25519 private
        PEM) is supplied, the attestation is signed via
        :func:`lab.platform.signing.sign` and verifiable with
        :func:`verify_export_signature`.
        """
        hold = self._holds.get(query.matter_id) if query.matter_id is not None else None
        start = datetime.fromisoformat(query.start_ts) if query.start_ts else None
        end = datetime.fromisoformat(query.end_ts) if query.end_ts else None

        records: list[ProvenanceRecord] = []
        classes: list[RecordClass] = []
        for entry in self._entries:
            record = entry.record
            if record is None:
                continue
            if query.record_class is not None and entry.record_class != query.record_class:
                continue
            if query.matter_id is not None and (hold is None or not hold.matches(record)):
                continue
            ts = datetime.fromisoformat(record.ts)
            if start is not None and ts < start:
                continue
            if end is not None and ts > end:
                continue
            records.append(record)
            classes.append(entry.record_class)

        verification = self.verify_chain()
        signature: str | None = None
        if signing_key is not None:
            signature = signing.sign(
                signing_key, _attestation_message(now.isoformat(), verification)
            )
        return ExportBundle(
            generated_at=now.isoformat(),
            query=query,
            records=records,
            record_classes=classes,
            verification=verification,
            signature=signature,
        )

    # -- internal ----------------------------------------------------------

    def _log_audit(
        self,
        ts: str,
        actor: str,
        action: Literal["append", "place_hold", "release_hold", "purge"],
        detail: str,
    ) -> None:
        self._audit.append(AuditEvent(ts=ts, actor=actor, action=action, detail=detail))


__all__ = [
    "AuditEvent",
    "ChainVerification",
    "ExportBundle",
    "ExportQuery",
    "LegalHold",
    "PurgeOutcome",
    "PurgeReport",
    "RecordClass",
    "RetentionPolicy",
    "RetentionRule",
    "WormProvenanceSink",
    "verify_export_signature",
]
