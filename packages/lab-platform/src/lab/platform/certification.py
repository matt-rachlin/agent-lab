"""One ladder-correct, evidence-validating promotion API (TS-05, TS-07, TS-08).

Before this module every family driver reimplemented a security-sensitive trust
transaction: EXP-076 hand-coded a two-hop workaround around ``verify_candidate``'s
illegal ``validity_passed -> verified`` jump, and no driver checked that the
candidate actually carried the evidence ADR-004/008/042 require. This module
centralizes that transaction so a family driver supplies *typed evidence* and
gets a single atomic, ladder-correct promotion — or a refusal that leaves no
partial transition.

The three gates enforced here (in addition to the signing gate that
``trust.record_transition`` applies to the upper rungs):

  * **verify-or-abstain (TS-05):** a deployable (``verified``/``finding``)
    promotion needs a tri-state claim-verification disposition; ``refuted`` and a
    missing/``abstained`` disposition are non-deployable.
  * **contamination (TS-04):** an FT-adjacent candidate needs a *certifiable*
    contamination probe — clean, n>=100, stratified.
  * **ladder correctness (TS-08):** the promotion walks only legal
    ``trust.record_transition`` edges, inserting the intermediate hop when the
    candidate starts below the rung from which the target is legal, all on ONE
    connection so it commits atomically.

The verdict logic (``holds`` vs ``artefact-suspected``/``inconclusive``) still
lives in :mod:`lab.platform.verifier`; this module consumes its result. Only a
``holds`` verdict may target ``verified``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

import psycopg

from lab.platform.trust import TRUST_LEVELS, record_transition

VerificationOutcome = Literal["supported", "refuted", "abstained", "not_applicable"]

#: The ADR-004 amendment contamination floor. Mirrors
#: ``lab.eval.contamination.CERTIFIED_MIN_N`` but is defined here so lab-platform
#: does not import upward from lab-eval (ADR-017 package DAG). Keep the two in
#: sync; both are the same ADR-004 constant.
CERTIFIED_MIN_N = 100


class PromotionRefused(ValueError):
    """A promotion was refused because its evidence does not meet the bar. The
    refusal happens BEFORE any transition is written (no partial promotion)."""


@dataclass(frozen=True)
class ContaminationDisposition:
    """Whether a candidate's contamination exposure is cleared for certification.

    ``ft_adjacent`` mirrors the pre-registration FT-adjacency signal: when the
    candidate fine-tuned on a mix that may overlap its eval suite, a *certifiable*
    probe is required (clean, n>=CERTIFIED_MIN_N, stratified). A non-FT candidate
    needs no probe.
    """

    ft_adjacent: bool
    n_pairs: int | None = None
    stratified: bool = False
    contaminated: bool | None = None

    def blocking_reason(self) -> str | None:
        """Return why this disposition blocks certification, or None if clear."""
        if not self.ft_adjacent:
            return None
        if self.contaminated is None or self.n_pairs is None:
            return "FT-adjacent candidate has no contamination probe evidence"
        if self.contaminated:
            return "contamination probe flagged the candidate as contaminated"
        if self.n_pairs < CERTIFIED_MIN_N:
            return f"contamination probe underpowered (n={self.n_pairs} < {CERTIFIED_MIN_N})"
        if not self.stratified:
            return "contamination probe was not stratified"
        return None


@dataclass(frozen=True)
class VerificationDisposition:
    """Tri-state claim-verification result (ADR-042 verify-or-abstain).

    ``outcome`` is one of supported / refuted / abstained / not_applicable.
    ``not_applicable`` is for candidates with no verifier-checkable claim (the
    disposition is still explicit, never absent).
    """

    outcome: VerificationOutcome
    cited_evidence: bool = False

    def blocking_reason(self) -> str | None:
        if self.outcome == "supported":
            if not self.cited_evidence:
                return "verification is 'supported' but cites no evidence (ADR-042)"
            return None
        if self.outcome == "not_applicable":
            return None
        # refuted / abstained are non-deployable.
        return f"claim verification disposition is {self.outcome!r} (non-deployable)"


@dataclass(frozen=True)
class PromotionEvidence:
    """Everything a family driver must present to promote a run (TS-08).

    The generic :class:`lab.platform.verifier.BatteryResult` carried no suite id,
    config hash, or dispositions; this is the missing typed envelope.
    """

    run_id: str
    suite_id: str
    verdict: str  # 'holds' | 'artefact-suspected' | 'inconclusive'
    config_hash: str | None = None
    contamination: ContaminationDisposition = field(
        default_factory=lambda: ContaminationDisposition(ft_adjacent=False)
    )
    verification: VerificationDisposition = field(
        default_factory=lambda: VerificationDisposition(outcome="not_applicable")
    )
    battery: dict[str, Any] = field(default_factory=dict)

    def as_evidence_dict(self) -> dict[str, Any]:
        return {
            "suite_id": self.suite_id,
            "config_hash": self.config_hash,
            "verdict": self.verdict,
            "contamination": {
                "ft_adjacent": self.contamination.ft_adjacent,
                "n_pairs": self.contamination.n_pairs,
                "stratified": self.contamination.stratified,
                "contaminated": self.contamination.contaminated,
            },
            "verification": {
                "outcome": self.verification.outcome,
                "cited_evidence": self.verification.cited_evidence,
            },
            "battery": self.battery,
        }


def refusal_reasons(evidence: PromotionEvidence, *, target_level: str) -> list[str]:
    """All reasons ``evidence`` may NOT be promoted to ``target_level`` (empty = OK).

    Pure — no DB, no signing (that is ``record_transition``'s job). Only the
    deployable rungs (``verified``/``finding``) require the full evidence bar; a
    lower target only requires a sane verdict.
    """
    reasons: list[str] = []
    if target_level not in TRUST_LEVELS:
        return [f"unknown target trust level {target_level!r}"]
    deployable = target_level in ("verified", "finding")
    if deployable:
        if evidence.verdict != "holds":
            reasons.append(
                f"battery verdict is {evidence.verdict!r}; only 'holds' may reach {target_level!r}"
            )
        cont = evidence.contamination.blocking_reason()
        if cont:
            reasons.append(cont)
        verif = evidence.verification.blocking_reason()
        if verif:
            reasons.append(verif)
    return reasons


def _ladder_path(from_level: str | None, to_level: str) -> list[str]:
    """The sequence of intermediate levels to legally reach ``to_level``.

    Only ``verified`` needs a computed two-hop path from a low start; every other
    target is a single legal edge (validated by ``record_transition``). A start
    at/above the target yields an empty path (idempotent / no-op handled upstream).
    """
    order = {lvl: i for i, lvl in enumerate(TRUST_LEVELS)}
    start = order.get(from_level or "raw", 0)
    end = order[to_level]
    if to_level != "verified" or start >= end:
        return [to_level] if start < end else []
    # verified is legal only from reliability_confirmed or verification_attempted.
    if start < order["reliability_confirmed"]:
        return ["reliability_confirmed", "verified"]
    return ["verified"]


def promote(
    evidence: PromotionEvidence,
    *,
    target_level: str = "verified",
    actor: str = "system:family-driver",
    is_human: bool = False,
    signature: str | None = None,
    conn: psycopg.Connection | None = None,
) -> list[str]:
    """Promote ``evidence.run_id`` to ``target_level`` atomically, or refuse.

    Validates the evidence bar (``refusal_reasons``), then walks the legal ladder
    on a single connection so the whole promotion commits at once (TS-08). Upper
    rungs additionally pass through ``record_transition``'s signing gate (TS-07).
    Returns the list of levels actually written (empty if already at/above target).

    Raises :class:`PromotionRefused` on an evidence-bar failure, before any write.
    """
    problems = refusal_reasons(evidence, target_level=target_level)
    if problems:
        raise PromotionRefused(
            f"run {evidence.run_id!r} cannot be promoted to {target_level!r}: "
            + "; ".join(problems)
        )

    ev = evidence.as_evidence_dict()

    def _walk(c: psycopg.Connection) -> list[str]:
        with c.cursor() as cur:
            cur.execute(
                "SELECT trust_level FROM experiment_runs WHERE run_id = %s", (evidence.run_id,)
            )
            row = cur.fetchone()
        if row is None:
            raise PromotionRefused(f"run {evidence.run_id!r} not found")
        current = row[0]
        path = _ladder_path(current, target_level)
        written: list[str] = []
        for i, level in enumerate(path):
            is_target = i == len(path) - 1
            record_transition(
                evidence.run_id,
                level,
                actor=actor,
                is_human=is_human,
                evidence=ev if is_target else {"intermediate_of": target_level},
                reason=f"family-driver promotion via {evidence.suite_id}",
                # The signature authorizes the deployable target; intermediate
                # reliability_confirmed hop is not an upper rung and needs none.
                signature=signature if (is_target and level in ("verified", "finding")) else None,
                conn=c,
            )
            written.append(level)
        return written

    if conn is not None:
        return _walk(conn)
    from lab.core.pg_pool import pg_connection

    with pg_connection() as pooled:
        written = _walk(pooled)
        pooled.commit()
        return written


__all__ = [
    "ContaminationDisposition",
    "PromotionEvidence",
    "PromotionRefused",
    "VerificationDisposition",
    "VerificationOutcome",
    "promote",
    "refusal_reasons",
]
