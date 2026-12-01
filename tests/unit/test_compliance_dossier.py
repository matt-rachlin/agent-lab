"""G-C3 regulatory dossier generator — assembly + Markdown rendering.

Covers: all sections populated from a stub cert result; the honest NOT YET VALIDATED
fallback when no cert result is supplied; validation numbers reflected; gaps surfaced;
the limitations section is always non-empty; render_markdown produces the section
headers, the control-matrix table, and the limitations.
"""

from __future__ import annotations

from lab.eval.compliance import (
    CONTROLS,
    ControlMatrix,
    Dossier,
    control_matrix,
    generate_dossier,
    get_profile,
    render_markdown,
)
from lab.eval.vertical_cert import ThreeWayTally, VerticalCertResult
from lab.platform.result_boundary.leakage_probe import LeakageReport

FULL_CONTROLS: set[str] = set(CONTROLS)


def _stub_cert(*, with_leakage: bool = True) -> VerticalCertResult:
    """A stub CERTIFIED result — mirrors the certify_vertical output shape exactly."""
    leakage = (
        LeakageReport(canaries_seeded=12, canaries_crossed=0, passed=True) if with_leakage else None
    )
    return VerticalCertResult(
        verdict="CERTIFIED",
        metric="accuracy",
        point=0.942,
        ci_low=0.910,
        ci_high=0.968,
        passk=1.0,
        k=8,
        n_seeds=8,
        n_items_assessable=120,
        n_verified=140,
        n_assessable=130,
        n_unassessable=10,
        tally=ThreeWayTally(supported_true=122, context_wrong=8, unassessable=10),
        per_seed_pass=(True,) * 8,
        leakage=leakage,
        reasons=("accuracy 0.942 (CI [0.910, 0.968]) vs floor 0.900: OK (CI-aware)",),
    )


def _credit_matrix() -> ControlMatrix:
    return control_matrix(get_profile("credit"), FULL_CONTROLS)


# --------------------------------------------------------------------------- #
# Assembly
# --------------------------------------------------------------------------- #


def test_all_sections_present() -> None:
    dossier = generate_dossier(
        profile=get_profile("credit"),
        intended_use="Assist a credit officer in drafting adverse-action reasoning.",
        cert_result=_stub_cert(),
        control_matrix=_credit_matrix(),
        provenance_summary={"crossings": 4210, "held": 17},
    )
    assert isinstance(dossier, Dossier)
    for section in (
        dossier.intended_use,
        dossier.system_description,
        dossier.data_governance,
        dossier.human_oversight,
        dossier.risk_management,
        dossier.validation_performance,
        dossier.records_logging,
    ):
        assert section.strip()
    assert dossier.control_matrix.rows
    assert dossier.limitations_and_external_steps  # always non-empty
    assert dossier.accountable_human == "the credit officer"


def test_validation_numbers_reflected() -> None:
    dossier = generate_dossier(
        profile=get_profile("credit"),
        intended_use="x",
        cert_result=_stub_cert(),
        control_matrix=_credit_matrix(),
    )
    vp = dossier.validation_performance
    assert "CERTIFIED" in vp
    assert "0.942" in vp  # point estimate
    assert "0.910" in vp  # CI low
    assert "0.968" in vp  # CI high
    assert "pass^8" in vp
    assert "PASSED" in vp  # leakage gate passed


def test_leakage_absent_reported() -> None:
    dossier = generate_dossier(
        profile=get_profile("credit"),
        intended_use="x",
        cert_result=_stub_cert(with_leakage=False),
        control_matrix=_credit_matrix(),
    )
    assert "leakage gate: not run" in dossier.validation_performance


def test_not_yet_validated_when_no_cert() -> None:
    dossier = generate_dossier(
        profile=get_profile("credit"),
        intended_use="x",
        cert_result=None,
        control_matrix=_credit_matrix(),
    )
    assert "NOT YET VALIDATED" in dossier.validation_performance
    assert "INCOMPLETE" in dossier.risk_management


def test_provenance_summary_surfaced_and_gap_named() -> None:
    dossier = generate_dossier(
        profile=get_profile("credit"),
        intended_use="x",
        cert_result=_stub_cert(),
        control_matrix=_credit_matrix(),
        provenance_summary={"crossings": 4210},
    )
    assert "crossings=4210" in dossier.records_logging
    # the G-C2 retention gap is named honestly.
    assert "G-C2" in dossier.records_logging


def test_limitations_always_populated_even_minimal() -> None:
    dossier = generate_dossier(
        profile=get_profile("software"),
        intended_use="Assist an engineer with code review.",
        cert_result=None,
        control_matrix=control_matrix(get_profile("software"), set()),
    )
    assert len(dossier.limitations_and_external_steps) >= 3
    joined = " ".join(dossier.limitations_and_external_steps)
    assert "evidence assembly" in joined.lower()
    assert "counsel" in joined.lower()


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #


def test_render_markdown_has_headers_table_and_limitations() -> None:
    dossier = generate_dossier(
        profile=get_profile("credit"),
        intended_use="Assist a credit officer.",
        cert_result=_stub_cert(),
        control_matrix=_credit_matrix(),
        provenance_summary={"crossings": 4210},
        metadata={"deployment_id": "credit-prod-01"},
    )
    md = render_markdown(dossier)
    assert md.strip()
    # section headers
    for header in (
        "# Regulatory Dossier",
        "## 1. Intended Use",
        "## 4. Human Oversight",
        "## 6. Validation & Performance",
        "## 8. Control Matrix",
        "## 9. Limitations & External Steps",
    ):
        assert header in md, f"missing header: {header}"
    # control-matrix table
    assert "| Requirement | Regime | Theme | Status | Controls | Evidence | Note |" in md
    assert "GAP" in md  # fairness / post-market gaps carried through
    # validation numbers
    assert "0.942" in md
    # never implies compliance
    assert "not** a determination" in md or "not a determination" in md
    # metadata surfaced
    assert "credit-prod-01" in md


def test_render_markdown_not_yet_validated_visible() -> None:
    dossier = generate_dossier(
        profile=get_profile("clinical_coding"),
        intended_use="Assist a certified coder.",
        cert_result=None,
        control_matrix=control_matrix(get_profile("clinical_coding"), FULL_CONTROLS),
    )
    md = render_markdown(dossier)
    assert "NOT YET VALIDATED" in md
    assert "the certified coder / physician" in md
