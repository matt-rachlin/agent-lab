"""G-C5 — the explainability / adverse-action artifact (compliance/governance layer).

A **verified, per-decision reason set** (``regulatory-compliance-readiness`` §3 G-C5).
ECOA / Reg B (12 CFR 1002.9) requires that a consumer denied credit (or given other
adverse action) receive the **specific principal reasons** for the decision — and the
statutory duty stands even though the CFPB rescinded its 2022/2024 AI adverse-action
circulars (§1.1). The EU AI Act transparency obligation is the same shape: *why this
output*.

This module assembles that reason set from the factory's grounded evidence — the
tri-state :class:`~lab.platform.domain_verify.base.VerifierResult` a domain verifier
returns. The load-bearing discipline is **cite-or-abstain**, inherited from the
verifier SDK:

* a principal reason is emitted **only** from a *grounded* verifier result — one that
  ``supported``\\ s or ``refute``\\ s the factor **with cited** :class:`Evidence`;
* a reason is **never invented**: an ``ABSTAIN`` (``supported=None``) result, or any
  result without a cited span, is flagged for **human completion** rather than turned
  into a reason. The accountable human completes or removes it before issuance.

**Honesty (§3).** This ASSEMBLES the principal reasons from verified evidence. The
*legal sufficiency* of an adverse-action notice under ECOA / Reg B — whether these are
the right reasons, correctly and specifically stated — is the lender's and its
counsel's determination, not this system's. A notice carrying unresolved
human-completion items is a DRAFT and is not ready for issuance.

Pure library — stdlib + pydantic only; it consumes only the ``VerifierResult`` /
``Evidence`` type shapes, it does not run any verifier.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from lab.platform.domain_verify.base import Evidence, VerifierResult

__all__ = [
    "AdverseActionNotice",
    "IncompleteReason",
    "ReasonCode",
    "build_adverse_action",
    "render_notice",
]


# The standing honesty disclaimer — always rendered so a notice can never be mistaken
# for a determination that its reasons are legally sufficient.
_LEGAL_SUFFICIENCY_DISCLAIMER = (
    "This notice ASSEMBLES the principal reasons from verified evidence; the legal "
    "sufficiency of an adverse-action notice under ECOA / Reg B (12 CFR 1002.9) — that "
    "these are the correct, specific principal reasons — is the lender's and its "
    "counsel's determination, not this system's."
)


class ReasonCode(BaseModel):
    """One principal reason for the adverse action, grounded in cited evidence.

    ``rank`` is 1-based (1 = the strongest principal reason). ``code`` is the catalog
    key the reason resolves to; ``statement`` is the human-readable reason a consumer
    reads. ``evidence`` is the **required** grounding pointer (the cited source/span
    that supports the reason — cite-or-abstain means this can never be absent).
    ``verifier_supported`` records the underlying tri-state verdict (``True`` = the
    sources settled the factor in favour of the claim, ``False`` = refuted); both are
    *grounded*, which is what qualifies the factor to be cited.
    """

    model_config = ConfigDict(frozen=True)

    rank: int = Field(..., ge=1)
    code: str = Field(..., min_length=1)
    statement: str = Field(..., min_length=1)
    evidence: Evidence
    verifier_supported: bool
    confidence: float | None = None


class IncompleteReason(BaseModel):
    """A factor that could NOT be turned into a principal reason and is flagged for
    human completion. It is never emitted as a :class:`ReasonCode` — inventing a reason
    without a grounding span would violate cite-or-abstain."""

    model_config = ConfigDict(frozen=True)

    code: str = Field(..., min_length=1)
    why: str = Field(..., min_length=1, description="Why the factor could not be grounded.")
    verifier_reason: str = ""


class AdverseActionNotice(BaseModel):
    """A verified, per-decision adverse-action explanation artifact (§3 G-C5)."""

    model_config = ConfigDict(frozen=True)

    decision_id: str = Field(..., min_length=1)
    outcome: str = Field(..., min_length=1, description="e.g. 'denied' / 'adverse'.")
    principal_reasons: tuple[ReasonCode, ...] = ()
    incomplete_reasons: tuple[IncompleteReason, ...] = ()
    model_id: str = Field(..., min_length=1)
    model_version: str = Field(..., min_length=1)
    issued_at: datetime
    accountable_human: str = Field(..., min_length=1)

    @property
    def is_complete(self) -> bool:
        """True only when at least one grounded principal reason exists and no factor
        is left flagged for human completion — i.e. the notice is ready for issuance."""
        return not self.incomplete_reasons and bool(self.principal_reasons)


# --------------------------------------------------------------------------- #
# Grounding helpers
# --------------------------------------------------------------------------- #


def _is_grounded(result: VerifierResult) -> bool:
    """A result grounds a reason iff it settled the factor (``supported`` is not the
    ABSTAIN ``None``) AND carries at least one cited :class:`Evidence`."""
    return result.supported is not None and len(result.evidence) > 0


def _pick_evidence(result: VerifierResult) -> Evidence:
    """The evidence that carries the reason code, else the first cited evidence."""
    for ev in result.evidence:
        if isinstance(ev.detail.get("reason_code"), str):
            return ev
    return result.evidence[0]


def _resolve_code(result: VerifierResult) -> str:
    """Resolve the catalog reason code for a result.

    Preference order: an explicit ``reason_code`` in an evidence ``detail`` bag, then
    the evidence ``source`` id, then the verifier's own ``reason`` text (used only to
    label an ungrounded factor). Always a non-empty string.
    """
    for ev in result.evidence:
        rc = ev.detail.get("reason_code")
        if isinstance(rc, str) and rc:
            return rc
    for ev in result.evidence:
        if ev.source:
            return ev.source
    return result.reason.strip() or "UNSPECIFIED"


def _resolve_statement(code: str, result: VerifierResult, catalog: Mapping[str, str]) -> str:
    """The consumer-facing statement: the catalog entry for ``code`` if present, else
    the verifier's own ``reason``, else the code itself (never empty)."""
    stmt = catalog.get(code)
    if stmt:
        return stmt
    if result.reason.strip():
        return result.reason.strip()
    return code


def _ungrounded_why(result: VerifierResult) -> str:
    if result.supported is None:
        return (
            "verifier ABSTAINED (supported=None): the sources do not settle this factor; "
            "a human must complete or remove it before issuance (cite-or-abstain)."
        )
    return (
        "verifier verdict carries no cited Evidence span; a reason cannot be grounded "
        "and must not be invented (cite-or-abstain)."
    )


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #


def build_adverse_action(
    *,
    decision_id: str,
    outcome: str,
    verifier_results: Sequence[VerifierResult],
    reason_catalog: Mapping[str, str],
    now: datetime,
    accountable_human: str,
    model_id: str,
    model_version: str,
) -> AdverseActionNotice:
    """Assemble an :class:`AdverseActionNotice` from grounded verifier results.

    Each supplied :class:`VerifierResult` is treated as a candidate adverse factor —
    the caller is responsible for passing the results that bear on this adverse
    decision. A factor becomes a :class:`ReasonCode` **only** when it is grounded
    (:func:`_is_grounded`): a settled tri-state verdict carrying at least one cited
    :class:`Evidence`. An ABSTAIN or evidence-less factor is recorded as an
    :class:`IncompleteReason` and flagged for human completion — it is never invented
    into a reason (cite-or-abstain).

    Principal reasons are ranked by the verifier's ``confidence`` (descending; an
    unstated confidence ranks last), ties preserving input order. ``reason_catalog``
    maps a resolved reason ``code`` to the consumer-facing statement (falling back to
    the verifier's own ``reason`` text). ``now`` is the issuance timestamp.
    """
    grounded: list[tuple[str, str, Evidence, bool, float | None]] = []
    incomplete: list[IncompleteReason] = []

    for result in verifier_results:
        code = _resolve_code(result)
        if _is_grounded(result):
            evidence = _pick_evidence(result)
            statement = _resolve_statement(code, result, reason_catalog)
            grounded.append((code, statement, evidence, bool(result.supported), result.confidence))
        else:
            incomplete.append(
                IncompleteReason(
                    code=code, why=_ungrounded_why(result), verifier_reason=result.reason
                )
            )

    # Rank by confidence (descending); an unstated confidence sorts last. Python's sort
    # is stable, so equal-confidence factors keep their input order.
    grounded.sort(key=lambda g: g[4] if g[4] is not None else float("-inf"), reverse=True)

    principal = tuple(
        ReasonCode(
            rank=i + 1,
            code=code,
            statement=statement,
            evidence=evidence,
            verifier_supported=supported,
            confidence=confidence,
        )
        for i, (code, statement, evidence, supported, confidence) in enumerate(grounded)
    )

    return AdverseActionNotice(
        decision_id=decision_id,
        outcome=outcome,
        principal_reasons=principal,
        incomplete_reasons=tuple(incomplete),
        model_id=model_id,
        model_version=model_version,
        issued_at=now,
        accountable_human=accountable_human,
    )


def render_notice(notice: AdverseActionNotice) -> str:
    """Render the consumer-facing adverse-action notice text.

    Lists the numbered principal reasons with their grounding basis, the accountable
    human of record, the model/version, and the standing legal-sufficiency disclaimer.
    If any factor is still flagged for human completion the notice is banner-marked a
    **DRAFT / NOT READY FOR ISSUANCE** and those items are listed under an internal
    (not-for-the-consumer) heading — the artifact is honest about not being ready.
    """
    lines: list[str] = []

    header = "ADVERSE ACTION NOTICE"
    if not notice.is_complete:
        header += " — DRAFT / NOT READY FOR ISSUANCE"
    lines.append(header)
    lines.append("")
    lines.append(f"Decision reference: {notice.decision_id}")
    lines.append(f"Outcome: {notice.outcome}")
    lines.append(f"Date: {notice.issued_at.date().isoformat()}")
    lines.append("")

    if notice.principal_reasons:
        lines.append("Principal reason(s) for this decision:")
        for r in notice.principal_reasons:
            lines.append(f"  {r.rank}. {r.statement}")
            basis = r.evidence.span or r.evidence.source
            lines.append(f"     (basis: {basis})")
    else:
        lines.append(
            "No grounded principal reason could be assembled from the verified evidence; "
            "the accountable human must supply the reasons before any notice issues."
        )
    lines.append("")

    if notice.incomplete_reasons:
        lines.append("REQUIRES HUMAN COMPLETION before issuance (internal, not for the consumer):")
        for ic in notice.incomplete_reasons:
            lines.append(f"  - [{ic.code}] {ic.why}")
        lines.append("")

    lines.append(f"Accountable human of record: {notice.accountable_human}")
    lines.append(f"Model: {notice.model_id} (version {notice.model_version})")
    lines.append("")
    lines.append(_LEGAL_SUFFICIENCY_DISCLAIMER)

    return "\n".join(lines) + "\n"
