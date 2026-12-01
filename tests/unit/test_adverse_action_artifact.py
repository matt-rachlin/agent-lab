"""G-C5 adverse-action artifact — cite-or-abstain reason assembly + rendering.

Covers: principal reasons are assembled only from grounded verifier results and each
carries an Evidence span; an ABSTAIN (ungrounded) factor is flagged for human
completion and never invented into a reason; a refuted-with-evidence factor still
grounds a reason; ranking is by verifier confidence; render_notice is non-empty and
surfaces the honesty disclaimer + a DRAFT banner when incomplete.
"""

from __future__ import annotations

from datetime import UTC, datetime

from lab.eval.compliance.adverse_action import (
    AdverseActionNotice,
    build_adverse_action,
    render_notice,
)
from lab.platform.domain_verify.base import Evidence, VerifierResult

_NOW = datetime(2026, 7, 12, 15, 30, tzinfo=UTC)

_CATALOG: dict[str, str] = {
    "DTI_TOO_HIGH": "Debt-to-income ratio exceeds the program maximum.",
    "INSUFFICIENT_INCOME": "Verified income does not meet the required minimum.",
    "DELINQUENCY": "A recent delinquency was found on the credit file.",
}


def _refute(code: str, reason: str, *, span: str, confidence: float) -> VerifierResult:
    """A grounded, refuting verifier result (factor settled against the applicant)."""
    return VerifierResult.refute(
        reason,
        evidence=[Evidence(source=f"credit_file#{code}", span=span, detail={"reason_code": code})],
        confidence=confidence,
    )


def _support(code: str, reason: str, *, span: str, confidence: float) -> VerifierResult:
    """A grounded, supporting verifier result (an adverse factor confirmed present)."""
    return VerifierResult.support(
        reason,
        evidence=[Evidence(source=f"credit_file#{code}", span=span, detail={"reason_code": code})],
        confidence=confidence,
    )


def _build(results: list[VerifierResult]) -> AdverseActionNotice:
    return build_adverse_action(
        decision_id="dec-001",
        outcome="denied",
        verifier_results=results,
        reason_catalog=_CATALOG,
        now=_NOW,
        accountable_human="the credit officer",
        model_id="credit-underwriter",
        model_version="1.4.2",
    )


# --------------------------------------------------------------------------- #
# Grounded assembly
# --------------------------------------------------------------------------- #


def test_reasons_only_from_grounded_and_each_carries_evidence() -> None:
    notice = _build(
        [
            _refute(
                "INSUFFICIENT_INCOME",
                "income below minimum",
                span="income=$31k < $45k",
                confidence=0.95,
            ),
            _support(
                "DELINQUENCY", "delinquency present", span="30-day late 2026-02", confidence=0.80
            ),
        ]
    )
    assert len(notice.principal_reasons) == 2
    assert not notice.incomplete_reasons
    assert notice.is_complete
    for r in notice.principal_reasons:
        # every reason carries a grounding Evidence span — cite-or-abstain.
        assert r.evidence.span
        assert r.evidence.source
        assert r.statement.strip()
        assert r.code in _CATALOG
    # catalog statement is used
    codes = {r.code for r in notice.principal_reasons}
    assert codes == {"INSUFFICIENT_INCOME", "DELINQUENCY"}
    stmts = {r.statement for r in notice.principal_reasons}
    assert _CATALOG["INSUFFICIENT_INCOME"] in stmts


def test_ranked_by_confidence_descending() -> None:
    notice = _build(
        [
            _support("DELINQUENCY", "delinquency", span="late 2026-02", confidence=0.70),
            _refute("INSUFFICIENT_INCOME", "low income", span="income low", confidence=0.99),
            _refute("DTI_TOO_HIGH", "dti high", span="dti 55%", confidence=0.85),
        ]
    )
    ranks = [(r.rank, r.code, r.confidence) for r in notice.principal_reasons]
    assert [c for _, c, _ in ranks] == ["INSUFFICIENT_INCOME", "DTI_TOO_HIGH", "DELINQUENCY"]
    assert [rk for rk, _, _ in ranks] == [1, 2, 3]


def test_refuted_with_evidence_still_grounds_a_reason() -> None:
    notice = _build([_refute("DTI_TOO_HIGH", "dti over max", span="dti 55% > 43%", confidence=0.9)])
    assert len(notice.principal_reasons) == 1
    r = notice.principal_reasons[0]
    assert r.verifier_supported is False  # a refutation grounds an adverse reason
    assert r.evidence.span == "dti 55% > 43%"


# --------------------------------------------------------------------------- #
# Cite-or-abstain: ungrounded factors are flagged, never invented
# --------------------------------------------------------------------------- #


def test_abstain_is_flagged_for_human_completion_not_invented() -> None:
    abstain = VerifierResult.abstain(
        "sources do not settle employment length",
        evidence=[Evidence(source="app_form#EMPLOYMENT", detail={"reason_code": "EMPLOYMENT_LEN"})],
    )
    notice = _build(
        [
            _refute("INSUFFICIENT_INCOME", "low income", span="income low", confidence=0.9),
            abstain,
        ]
    )
    # the abstain never becomes a principal reason
    assert [r.code for r in notice.principal_reasons] == ["INSUFFICIENT_INCOME"]
    assert len(notice.incomplete_reasons) == 1
    ic = notice.incomplete_reasons[0]
    assert ic.code == "EMPLOYMENT_LEN"
    assert "ABSTAIN" in ic.why or "abstain" in ic.why.lower()
    # a notice with an unresolved factor is NOT complete
    assert not notice.is_complete


def test_evidenceless_verdict_is_flagged_not_grounded() -> None:
    # a refutation with no cited Evidence cannot ground a reason (cite-or-abstain).
    naked = VerifierResult(supported=False, confidence=0.9, evidence=[], reason="no-doc refute")
    notice = _build([naked])
    assert not notice.principal_reasons
    assert len(notice.incomplete_reasons) == 1
    assert not notice.is_complete


def test_no_grounded_reasons_yields_empty_principal_set() -> None:
    notice = _build([VerifierResult.abstain("undecidable")])
    assert notice.principal_reasons == ()
    assert len(notice.incomplete_reasons) == 1
    assert not notice.is_complete


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #


def test_render_notice_complete_is_nonempty_and_has_disclaimer() -> None:
    notice = _build(
        [_refute("INSUFFICIENT_INCOME", "low income", span="income=$31k < $45k", confidence=0.95)]
    )
    text = render_notice(notice)
    assert text.strip()
    assert "ADVERSE ACTION NOTICE" in text
    assert "DRAFT" not in text  # complete notice has no draft banner
    assert _CATALOG["INSUFFICIENT_INCOME"] in text
    assert "the credit officer" in text
    assert "credit-underwriter" in text
    assert "1.4.2" in text
    assert "income=$31k < $45k" in text  # grounding basis surfaced
    # honesty: legal sufficiency is counsel's determination
    assert "counsel" in text.lower()
    assert "2026-07-12" in text


def test_render_notice_incomplete_shows_draft_banner() -> None:
    notice = _build([VerifierResult.abstain("undecidable", evidence=[Evidence(source="x")])])
    text = render_notice(notice)
    assert "DRAFT / NOT READY FOR ISSUANCE" in text
    assert "REQUIRES HUMAN COMPLETION" in text
