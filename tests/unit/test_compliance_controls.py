"""G-C4 control-mapping framework — the per-deployment control matrix.

Covers: mapped-but-absent controls downgrade to GAP; a fuller control set yields more
SATISFIED rows; the honest PARTIAL/GAP for fairness / post-market monitoring / immutable
retention is present regardless of which controls are supplied; summary counts are
internally consistent.
"""

from __future__ import annotations

from lab.eval.compliance import (
    CONTROLS,
    MAPPINGS,
    PROFILES,
    REQUIREMENTS,
    BaselineStatus,
    ControlMatrix,
    MatrixRow,
    RequirementTheme,
    control_matrix,
    get_profile,
)

# The full set of built architecture controls.
FULL_CONTROLS: set[str] = set(CONTROLS)


def _row_by_req(matrix: ControlMatrix, req_id: str) -> MatrixRow:
    for row in matrix.rows:
        if row.requirement.id == req_id:
            return row
    raise AssertionError(f"requirement {req_id} not in matrix")


# --------------------------------------------------------------------------- #
# Registry integrity
# --------------------------------------------------------------------------- #


def test_every_profile_requirement_resolves() -> None:
    for profile in PROFILES.values():
        for req_id in profile.applicable_requirement_ids:
            assert req_id in REQUIREMENTS, f"{profile.vertical}: unknown requirement {req_id}"
            assert req_id in MAPPINGS, f"{profile.vertical}: unmapped requirement {req_id}"


def test_every_mapping_references_real_controls() -> None:
    for mapping in MAPPINGS.values():
        for cid in mapping.control_ids:
            assert cid in CONTROLS, f"mapping {mapping.requirement_id} -> unknown control {cid}"


# --------------------------------------------------------------------------- #
# GAP on a mapped-but-absent control
# --------------------------------------------------------------------------- #


def test_absent_mapped_control_downgrades_to_gap() -> None:
    """Omitting certify_vertical makes SR 11-7 validation (which requires it) a GAP."""
    credit = get_profile("credit")
    partial = FULL_CONTROLS - {"certify_vertical"}
    matrix = control_matrix(credit, partial)

    row = _row_by_req(matrix, "SR_11_7.VALIDATION")
    # baseline is SATISFIED, but a required control is absent -> effective GAP.
    assert MAPPINGS["SR_11_7.VALIDATION"].baseline_status == BaselineStatus.SATISFIED
    assert row.status == BaselineStatus.GAP
    assert "certify_vertical" in row.note
    # the present control's evidence is still surfaced (pre_registration -> prereg),
    # but certify_vertical's is not (it is absent).
    assert "cert_result" not in row.evidence_kinds


def test_summary_counts_match_rows() -> None:
    credit = get_profile("credit")
    matrix = control_matrix(credit, FULL_CONTROLS)
    counts = {"satisfied": 0, "partial": 0, "gap": 0, "na": 0}
    key = {
        BaselineStatus.SATISFIED: "satisfied",
        BaselineStatus.PARTIAL: "partial",
        BaselineStatus.GAP: "gap",
        BaselineStatus.NOT_APPLICABLE: "na",
    }
    for row in matrix.rows:
        counts[key[row.status]] += 1
    assert matrix.summary == counts
    assert sum(matrix.summary.values()) == len(matrix.rows)


# --------------------------------------------------------------------------- #
# Fuller control set -> more SATISFIED
# --------------------------------------------------------------------------- #


def test_full_control_set_has_more_satisfied_than_partial_set() -> None:
    credit = get_profile("credit")
    partial = FULL_CONTROLS - {"certify_vertical", "human_escalation_gate"}
    full_matrix = control_matrix(credit, FULL_CONTROLS)
    partial_matrix = control_matrix(credit, partial)
    assert full_matrix.summary["satisfied"] > partial_matrix.summary["satisfied"]
    # dropping controls only ever moves rows into GAP, never out of it.
    assert full_matrix.summary["gap"] < partial_matrix.summary["gap"]


def test_no_controls_present_yields_no_satisfied() -> None:
    credit = get_profile("credit")
    matrix = control_matrix(credit, set())
    assert matrix.summary["satisfied"] == 0
    # every baseline-SATISFIED/PARTIAL row is now a GAP.
    for row in matrix.rows:
        if row.mapped_controls:
            assert row.status == BaselineStatus.GAP


# --------------------------------------------------------------------------- #
# Honest PARTIAL/GAP — present regardless of the control set
# --------------------------------------------------------------------------- #


def test_fairness_is_gap_even_with_all_controls() -> None:
    """Fairness (G-C1) is unbuilt: a GAP no matter how many controls are present."""
    credit = get_profile("credit")
    matrix = control_matrix(credit, FULL_CONTROLS)
    fairness_rows = [r for r in matrix.rows if r.requirement.theme == RequirementTheme.FAIRNESS]
    assert fairness_rows, "credit profile must carry fairness requirements"
    for row in fairness_rows:
        assert row.status == BaselineStatus.GAP
        assert not row.mapped_controls  # unbuilt: nothing maps to it


def test_post_market_monitoring_is_gap_even_with_all_controls() -> None:
    credit = get_profile("credit")
    matrix = control_matrix(credit, FULL_CONTROLS)
    pm_rows = [
        r for r in matrix.rows if r.requirement.theme == RequirementTheme.POST_MARKET_MONITORING
    ]
    assert pm_rows
    for row in pm_rows:
        assert row.status == BaselineStatus.GAP


def test_immutable_retention_is_gap_even_with_all_controls() -> None:
    """SEC 17a-4 immutable WORM retention (G-C2) is unbuilt -> GAP with all controls."""
    # credit doesn't carry SEC_17A4; assert on the mapping directly + on a profile
    # that would surface a retention theme (clinical_coding carries FDA Part 11).
    assert MAPPINGS["SEC_17A4.RETENTION"].baseline_status == BaselineStatus.GAP

    clinical = get_profile("clinical_coding")
    matrix = control_matrix(clinical, FULL_CONTROLS)
    part11 = _row_by_req(matrix, "FDA_PART11.ERECORDS")
    # Part 11 audit-trail is PARTIAL (audit trail HAVE, immutability not) even with
    # every control present — presence never *upgrades* an honest baseline.
    assert part11.status == BaselineStatus.PARTIAL


def test_credit_profile_shape() -> None:
    credit = get_profile("credit")
    assert credit.accountable_human == "the credit officer"
    assert "adverse-action" in credit.killer_obligation
    matrix = control_matrix(credit, FULL_CONTROLS)
    # human oversight + validation are SATISFIED with the full control set.
    assert _row_by_req(matrix, "SR_11_7.VALIDATION").status == BaselineStatus.SATISFIED
    assert _row_by_req(matrix, "EU_AI_ACT.ART_14").status == BaselineStatus.SATISFIED
