"""G-C4 — the control-mapping framework (compliance/governance layer).

Turns the Privileged Core's architecture controls into *regulator-legible
evidence*. The chain is:

    regime **requirement** (what a regulator/auditor/TPRM demands)
        -> the architecture **control**(s) that answer it
            -> a per-deployment **control matrix** (the evidence, honestly scored)

Built directly from ``docs/research/regulatory-compliance-readiness-2026-07-12.md``:
the seven intersection **themes** (section 1.2), the per-vertical regime map plus the
accountable human (section 1.4), and the architecture-fit table (section 2). The
registries below are the "strict intersection" floor section 1.1 argues for -
satisfying the superset satisfies almost every regime, so we map to the intersection
rather than chasing each jurisdiction's shifting text.

Honesty is a hard requirement (§2 / §3). Where a theme is only PARTIAL or a GAP in
the current build — **fairness** (G-C1, not built), **post-market monitoring**
(G-C7, not built), **immutable / WORM retention** (G-C2, not built), per-decision
**adverse-action** artifacts (G-C5), regulated-grade **access control** (G-C6) — the
baseline mapping says so. A control matrix must never overstate readiness.

This is a **pure library**: stdlib + pydantic only, no I/O, no DB. It consumes only
type shapes from the factory (a ``VerticalCertResult`` is embedded by the G-C3
dossier; a ``ProvenanceLog`` summary feeds the records section) — it does not run
them.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "CONTROLS",
    "MAPPINGS",
    "PROFILES",
    "REQUIREMENTS",
    "BaselineStatus",
    "Control",
    "ControlMatrix",
    "EvidenceKind",
    "Mapping",
    "MatrixRow",
    "Regime",
    "RegimeProfile",
    "Requirement",
    "RequirementTheme",
    "control_matrix",
    "get_control",
    "get_profile",
    "get_requirement",
]


# --------------------------------------------------------------------------- #
# Enums
# --------------------------------------------------------------------------- #


class Regime(StrEnum):
    """A regulatory regime the Privileged Core verticals touch (sections 1.1-1.4)."""

    EU_AI_ACT = "EU_AI_ACT"
    NIST_AI_RMF = "NIST_AI_RMF"
    SR_11_7 = "SR_11_7"
    NAIC_BULLETIN = "NAIC_BULLETIN"
    COLORADO_ADMT = "COLORADO_ADMT"
    HIPAA = "HIPAA"
    GLBA = "GLBA"
    ECOA_REG_B = "ECOA_REG_B"
    PCAOB = "PCAOB"
    FDA_PART11 = "FDA_PART11"
    SEC_17A4 = "SEC_17A4"
    USPTO = "USPTO"
    ABA_MODEL_RULES = "ABA_MODEL_RULES"


class RequirementTheme(StrEnum):
    """The seven-way stable intersection every regime shares (§1.2)."""

    HUMAN_OVERSIGHT = "HUMAN_OVERSIGHT"
    TRANSPARENCY = "TRANSPARENCY"
    LOGGING_RECORDKEEPING = "LOGGING_RECORDKEEPING"
    RISK_MGMT_VALIDATION = "RISK_MGMT_VALIDATION"
    DATA_GOVERNANCE = "DATA_GOVERNANCE"
    POST_MARKET_MONITORING = "POST_MARKET_MONITORING"
    FAIRNESS = "FAIRNESS"


class BaselineStatus(StrEnum):
    """How well the mapped control(s) answer a requirement, *before* checking that
    the control is actually present in a given deployment.

    ``SATISFIED`` — the built architecture answers it (§2 "HAVE").
    ``PARTIAL``   — partly answered; a named compliance-layer component (G-Cn) closes
                    the rest.
    ``GAP``       — not answered by the current build; a G-Cn component owns it.
    ``NOT_APPLICABLE`` — the requirement does not bind this deployment.
    """

    SATISFIED = "SATISFIED"
    PARTIAL = "PARTIAL"
    GAP = "GAP"
    NOT_APPLICABLE = "NOT_APPLICABLE"


# The runtime artifact kind that *proves* a control ran (evidence a regulator asks
# for). Closed set — a control's ``evidence_kind`` must be one of these.
EvidenceKind = Literal[
    "provenance_log",
    "cert_result",
    "boundary_config",
    "escalation_record",
    "container_spec",
    "prereg",
]


# --------------------------------------------------------------------------- #
# Core models
# --------------------------------------------------------------------------- #


class Requirement(BaseModel):
    """One concrete obligation a regime imposes, tagged to an intersection theme."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(..., min_length=1)
    regime: Regime
    theme: RequirementTheme
    citation: str = Field(..., min_length=1, description="The statute/section it comes from.")
    description: str = Field(..., min_length=1)


class Control(BaseModel):
    """One Privileged Core architecture control (§2)."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    evidence_kind: EvidenceKind = Field(
        ..., description="The runtime artifact that proves this control ran."
    )


class Mapping(BaseModel):
    """The requirement -> control(s) edge with an *honest* baseline status.

    ``control_ids`` are the controls that (jointly) answer the requirement. If the
    tuple is empty the requirement is unanswered by the current architecture — the
    ``note`` names the G-Cn component that owns it.
    """

    model_config = ConfigDict(frozen=True)

    requirement_id: str = Field(..., min_length=1)
    control_ids: tuple[str, ...] = ()
    baseline_status: BaselineStatus
    note: str = ""


class RegimeProfile(BaseModel):
    """A per-vertical binding: which regimes/requirements apply, and who is
    accountable (§1.4 — "the system is a tool the licensed professional uses")."""

    model_config = ConfigDict(frozen=True)

    vertical: str = Field(..., min_length=1)
    applicable_regimes: tuple[Regime, ...]
    applicable_requirement_ids: tuple[str, ...]
    accountable_human: str = Field(..., min_length=1)
    killer_obligation: str = Field(..., min_length=1)


class MatrixRow(BaseModel):
    """One row of a per-deployment control matrix: a requirement, the controls that
    answer it, the *effective* status once presence is checked, and the evidence."""

    model_config = ConfigDict(frozen=True)

    requirement: Requirement
    mapped_controls: tuple[Control, ...]
    status: BaselineStatus
    evidence_kinds: tuple[EvidenceKind, ...]
    note: str = ""


class ControlMatrix(BaseModel):
    """The evidence artifact a regulator/auditor/TPRM asks for (§3 G-C4)."""

    model_config = ConfigDict(frozen=True)

    profile: RegimeProfile
    rows: tuple[MatrixRow, ...]
    summary: dict[str, int]


# --------------------------------------------------------------------------- #
# Seed registry — requirements (§1.2 themes, §1.4 regimes)
# --------------------------------------------------------------------------- #

_REQUIREMENT_LIST: tuple[Requirement, ...] = (
    # ---- EU AI Act (high-risk obligations operative 2 Aug 2026) ---------------
    Requirement(
        id="EU_AI_ACT.ART_9",
        regime=Regime.EU_AI_ACT,
        theme=RequirementTheme.RISK_MGMT_VALIDATION,
        citation="EU AI Act Art. 9",
        description="Establish, run and document a risk-management system across the lifecycle.",
    ),
    Requirement(
        id="EU_AI_ACT.ART_10",
        regime=Regime.EU_AI_ACT,
        theme=RequirementTheme.DATA_GOVERNANCE,
        citation="EU AI Act Art. 10",
        description="Data governance: quality, relevance, provenance and minimization of data.",
    ),
    Requirement(
        id="EU_AI_ACT.ART_12",
        regime=Regime.EU_AI_ACT,
        theme=RequirementTheme.LOGGING_RECORDKEEPING,
        citation="EU AI Act Art. 12",
        description="Automatic event logging with retention of at least six months.",
    ),
    Requirement(
        id="EU_AI_ACT.ART_14",
        regime=Regime.EU_AI_ACT,
        theme=RequirementTheme.HUMAN_OVERSIGHT,
        citation="EU AI Act Art. 14",
        description="Effective human oversight; a human can intervene and override the system.",
    ),
    Requirement(
        id="EU_AI_ACT.ART_72",
        regime=Regime.EU_AI_ACT,
        theme=RequirementTheme.POST_MARKET_MONITORING,
        citation="EU AI Act Art. 72",
        description="Post-market monitoring: collect and analyse performance in the field.",
    ),
    Requirement(
        id="EU_AI_ACT.FAIRNESS",
        regime=Regime.EU_AI_ACT,
        theme=RequirementTheme.FAIRNESS,
        citation="EU AI Act (non-discrimination)",
        description="Test for and mitigate discriminatory outputs across protected groups.",
    ),
    # ---- NIST AI RMF (Govern / Map / Measure / Manage) ------------------------
    Requirement(
        id="NIST_AI_RMF.GOVERN",
        regime=Regime.NIST_AI_RMF,
        theme=RequirementTheme.RISK_MGMT_VALIDATION,
        citation="NIST AI RMF — GOVERN",
        description="A governance culture: policies, roles and accountability for AI risk.",
    ),
    Requirement(
        id="NIST_AI_RMF.MAP",
        regime=Regime.NIST_AI_RMF,
        theme=RequirementTheme.RISK_MGMT_VALIDATION,
        citation="NIST AI RMF — MAP",
        description="Map the context, intended use and risks of the AI system.",
    ),
    Requirement(
        id="NIST_AI_RMF.MEASURE",
        regime=Regime.NIST_AI_RMF,
        theme=RequirementTheme.RISK_MGMT_VALIDATION,
        citation="NIST AI RMF — MEASURE",
        description="Measure and analyse AI risks with quantitative, tested metrics.",
    ),
    Requirement(
        id="NIST_AI_RMF.MANAGE",
        regime=Regime.NIST_AI_RMF,
        theme=RequirementTheme.POST_MARKET_MONITORING,
        citation="NIST AI RMF — MANAGE",
        description="Manage risks over time: prioritise, respond and monitor in production.",
    ),
    # ---- SR 11-7 model-risk management ----------------------------------------
    Requirement(
        id="SR_11_7.VALIDATION",
        regime=Regime.SR_11_7,
        theme=RequirementTheme.RISK_MGMT_VALIDATION,
        citation="SR 11-7 — model validation",
        description="Independent validation: conceptual soundness, outcome analysis, monitoring.",
    ),
    Requirement(
        id="SR_11_7.GOVERNANCE",
        regime=Regime.SR_11_7,
        theme=RequirementTheme.HUMAN_OVERSIGHT,
        citation="SR 11-7 — governance",
        description="Model governance: ownership, controls and effective challenge by a human.",
    ),
    # ---- ECOA / Reg B ---------------------------------------------------------
    Requirement(
        id="ECOA_REG_B.ADVERSE_ACTION",
        regime=Regime.ECOA_REG_B,
        theme=RequirementTheme.TRANSPARENCY,
        citation="ECOA / Reg B (12 CFR 1002.9)",
        description="Give specific, accurate principal reasons for an adverse credit action.",
    ),
    Requirement(
        id="ECOA_REG_B.FAIRNESS",
        regime=Regime.ECOA_REG_B,
        theme=RequirementTheme.FAIRNESS,
        citation="ECOA — disparate impact",
        description="Test for disparate impact / prohibited-basis discrimination in outcomes.",
    ),
    # ---- NAIC Model AI Bulletin -----------------------------------------------
    Requirement(
        id="NAIC_BULLETIN.FAIRNESS",
        regime=Regime.NAIC_BULLETIN,
        theme=RequirementTheme.FAIRNESS,
        citation="NAIC Model AI Bulletin",
        description="Guard against unfair discrimination in AI-driven insurance decisions.",
    ),
    # ---- HIPAA ----------------------------------------------------------------
    Requirement(
        id="HIPAA.SAFEGUARDS",
        regime=Regime.HIPAA,
        theme=RequirementTheme.DATA_GOVERNANCE,
        citation="HIPAA Security Rule (45 CFR 164.3xx)",
        description="Administrative, physical and technical safeguards for PHI; minimum-necessary.",
    ),
    Requirement(
        id="HIPAA.AUDIT",
        regime=Regime.HIPAA,
        theme=RequirementTheme.LOGGING_RECORDKEEPING,
        citation="HIPAA §164.312(b)",
        description="Audit controls: record and examine activity in systems that hold PHI.",
    ),
    # ---- GLBA -----------------------------------------------------------------
    Requirement(
        id="GLBA.SAFEGUARDS",
        regime=Regime.GLBA,
        theme=RequirementTheme.DATA_GOVERNANCE,
        citation="GLBA Safeguards Rule (16 CFR 314)",
        description="Safeguard customer financial information; access control and data protection.",
    ),
    # ---- SEC 17a-4 ------------------------------------------------------------
    Requirement(
        id="SEC_17A4.RETENTION",
        regime=Regime.SEC_17A4,
        theme=RequirementTheme.LOGGING_RECORDKEEPING,
        citation="SEC Rule 17a-4",
        description="Retain required records immutably (WORM) for the prescribed period.",
    ),
    # ---- FDA 21 CFR Part 11 ---------------------------------------------------
    Requirement(
        id="FDA_PART11.ERECORDS",
        regime=Regime.FDA_PART11,
        theme=RequirementTheme.LOGGING_RECORDKEEPING,
        citation="21 CFR Part 11",
        description="Trustworthy electronic records: secure, time-stamped, tamper-evident audit trail.",
    ),
)

REQUIREMENTS: dict[str, Requirement] = {r.id: r for r in _REQUIREMENT_LIST}


# --------------------------------------------------------------------------- #
# Seed registry — controls (§2 architecture fit)
# --------------------------------------------------------------------------- #

_CONTROL_LIST: tuple[Control, ...] = (
    Control(
        id="result_minimization_boundary",
        name="Result-minimization boundary",
        description=(
            "The boundary that lets only the minimal, schema-shaped result cross — "
            "raw/sensitive data never leaves the enclave (data governance / minimization)."
        ),
        evidence_kind="boundary_config",
    ),
    Control(
        id="verifier_grounded_emission",
        name="Verifier-grounded emission",
        description=(
            "Every emitted output is grounded/cited to a source of truth (ADR-042); "
            "unsupported outputs are escalated rather than emitted (transparency)."
        ),
        evidence_kind="cert_result",
    ),
    Control(
        id="provenance_log",
        name="Provenance log",
        description=(
            "Append-only record of exactly what crossed the boundary — field keys and "
            "token ids only, never values (automatic logging / recordkeeping)."
        ),
        evidence_kind="provenance_log",
    ),
    Control(
        id="certify_vertical",
        name="deployable-vertical certifier",
        description=(
            "Measured verified-channel accuracy / false-positive rate with a bootstrap "
            "CI and pass^k over seeds, plus a canary leakage gate (validated performance)."
        ),
        evidence_kind="cert_result",
    ),
    Control(
        id="human_escalation_gate",
        name="Human escalation gate",
        description=(
            "The non-bypassable channel that routes low-confidence / accountable "
            "decisions to the licensed human of record (human oversight)."
        ),
        evidence_kind="escalation_record",
    ),
    Control(
        id="containerization",
        name="Agent containerization",
        description=(
            "Every tool-bearing agent runs inside a declared container spec (ADR-039) — "
            "isolation and controlled egress (data governance / security)."
        ),
        evidence_kind="container_spec",
    ),
    Control(
        id="pre_registration",
        name="Pre-registration",
        description=(
            "Every measured claim is pre-registered (ADR-004: N>=8 seeds, pass^k, "
            "bootstrap CIs) before the run (risk management discipline)."
        ),
        evidence_kind="prereg",
    ),
)

CONTROLS: dict[str, Control] = {c.id: c for c in _CONTROL_LIST}


# --------------------------------------------------------------------------- #
# Seed registry — mappings (§2 fit table; HONEST baselines)
# --------------------------------------------------------------------------- #

_MAPPING_LIST: tuple[Mapping, ...] = (
    # EU AI Act ------------------------------------------------------------------
    Mapping(
        requirement_id="EU_AI_ACT.ART_9",
        control_ids=("pre_registration", "certify_vertical"),
        baseline_status=BaselineStatus.SATISFIED,
        note="Pre-registration + measured reliability via certify_vertical (HAVE, §2).",
    ),
    Mapping(
        requirement_id="EU_AI_ACT.ART_10",
        control_ids=("result_minimization_boundary", "containerization"),
        baseline_status=BaselineStatus.SATISFIED,
        note="Result-minimization boundary + containerization to M4 (HAVE, §2).",
    ),
    Mapping(
        requirement_id="EU_AI_ACT.ART_12",
        control_ids=("provenance_log",),
        baseline_status=BaselineStatus.PARTIAL,
        note=(
            "ProvenanceLog captures what crossed (HAVE); the >=6-month immutable "
            "retention schedule is compliant recordkeeping (G-C2, not built)."
        ),
    ),
    Mapping(
        requirement_id="EU_AI_ACT.ART_14",
        control_ids=("human_escalation_gate",),
        baseline_status=BaselineStatus.SATISFIED,
        note="Non-bypassable human escalation gate; the accountable act stays human (HAVE, §2).",
    ),
    Mapping(
        requirement_id="EU_AI_ACT.ART_72",
        control_ids=(),
        baseline_status=BaselineStatus.GAP,
        note=(
            "Post-market monitoring is only PARTIAL — Loom is the substrate but the "
            "compliance-monitoring layer (G-C7) is not built."
        ),
    ),
    Mapping(
        requirement_id="EU_AI_ACT.FAIRNESS",
        control_ids=(),
        baseline_status=BaselineStatus.GAP,
        note=(
            "The certifier measures accuracy/FP, not subgroup fairness — "
            "disparate-impact evaluation (G-C1) is not built."
        ),
    ),
    # NIST AI RMF ----------------------------------------------------------------
    Mapping(
        requirement_id="NIST_AI_RMF.GOVERN",
        control_ids=("pre_registration", "human_escalation_gate"),
        baseline_status=BaselineStatus.SATISFIED,
        note="Pre-registration discipline + human accountability (HAVE).",
    ),
    Mapping(
        requirement_id="NIST_AI_RMF.MAP",
        control_ids=("pre_registration", "result_minimization_boundary"),
        baseline_status=BaselineStatus.SATISFIED,
        note="Intended-use + risk context captured at pre-registration and boundary design (HAVE).",
    ),
    Mapping(
        requirement_id="NIST_AI_RMF.MEASURE",
        control_ids=("certify_vertical",),
        baseline_status=BaselineStatus.SATISFIED,
        note="Quantitative, CI-bounded measurement via certify_vertical (HAVE).",
    ),
    Mapping(
        requirement_id="NIST_AI_RMF.MANAGE",
        control_ids=(),
        baseline_status=BaselineStatus.GAP,
        note="Ongoing production management/monitoring is G-C7 (not built).",
    ),
    # SR 11-7 --------------------------------------------------------------------
    Mapping(
        requirement_id="SR_11_7.VALIDATION",
        control_ids=("certify_vertical", "pre_registration"),
        baseline_status=BaselineStatus.SATISFIED,
        note="Outcome analysis + pre-registered validation via certify_vertical (HAVE, §2).",
    ),
    Mapping(
        requirement_id="SR_11_7.GOVERNANCE",
        control_ids=("human_escalation_gate",),
        baseline_status=BaselineStatus.SATISFIED,
        note="Effective challenge / ownership routed to the human of record (HAVE).",
    ),
    # ECOA / Reg B ---------------------------------------------------------------
    Mapping(
        requirement_id="ECOA_REG_B.ADVERSE_ACTION",
        control_ids=("verifier_grounded_emission",),
        baseline_status=BaselineStatus.PARTIAL,
        note=(
            "Verifier-grounded emission gives cited outputs (HAVE); the per-decision, "
            "verified adverse-action reason set (G-C5) is not built."
        ),
    ),
    Mapping(
        requirement_id="ECOA_REG_B.FAIRNESS",
        control_ids=(),
        baseline_status=BaselineStatus.GAP,
        note="Disparate-impact testing is fairness evaluation (G-C1, not built).",
    ),
    # NAIC -----------------------------------------------------------------------
    Mapping(
        requirement_id="NAIC_BULLETIN.FAIRNESS",
        control_ids=(),
        baseline_status=BaselineStatus.GAP,
        note="Unfair-discrimination testing is fairness evaluation (G-C1, not built).",
    ),
    # HIPAA ----------------------------------------------------------------------
    Mapping(
        requirement_id="HIPAA.SAFEGUARDS",
        control_ids=("result_minimization_boundary", "containerization"),
        baseline_status=BaselineStatus.PARTIAL,
        note=(
            "Minimization + containment cover minimum-necessary and technical safeguards "
            "(HAVE); regulated-grade RBAC/SoD access control (G-C6) is not built."
        ),
    ),
    Mapping(
        requirement_id="HIPAA.AUDIT",
        control_ids=("provenance_log",),
        baseline_status=BaselineStatus.PARTIAL,
        note="Audit trail via ProvenanceLog (HAVE); immutable retention (G-C2) is not built.",
    ),
    # GLBA -----------------------------------------------------------------------
    Mapping(
        requirement_id="GLBA.SAFEGUARDS",
        control_ids=("result_minimization_boundary", "containerization"),
        baseline_status=BaselineStatus.PARTIAL,
        note=(
            "Boundary + containment safeguard customer data (HAVE); access control / SoD "
            "(G-C6) is not built."
        ),
    ),
    # SEC 17a-4 ------------------------------------------------------------------
    Mapping(
        requirement_id="SEC_17A4.RETENTION",
        control_ids=("provenance_log",),
        baseline_status=BaselineStatus.GAP,
        note=(
            "ProvenanceLog is append-only but not WORM; immutable 17a-4 retention "
            "(G-C2) is not built."
        ),
    ),
    # FDA Part 11 ----------------------------------------------------------------
    Mapping(
        requirement_id="FDA_PART11.ERECORDS",
        control_ids=("provenance_log",),
        baseline_status=BaselineStatus.PARTIAL,
        note=(
            "Time-stamped audit trail via ProvenanceLog (HAVE); Part 11 e-signature + "
            "tamper-evident immutability (G-C2/G-C6) is not built."
        ),
    ),
)

MAPPINGS: dict[str, Mapping] = {m.requirement_id: m for m in _MAPPING_LIST}


# --------------------------------------------------------------------------- #
# Seed registry — per-vertical profiles (§1.4)
# --------------------------------------------------------------------------- #

_PROFILE_LIST: tuple[RegimeProfile, ...] = (
    RegimeProfile(
        vertical="credit",
        applicable_regimes=(
            Regime.ECOA_REG_B,
            Regime.SR_11_7,
            Regime.GLBA,
            Regime.EU_AI_ACT,
            Regime.NIST_AI_RMF,
        ),
        applicable_requirement_ids=(
            "ECOA_REG_B.ADVERSE_ACTION",
            "ECOA_REG_B.FAIRNESS",
            "SR_11_7.VALIDATION",
            "SR_11_7.GOVERNANCE",
            "GLBA.SAFEGUARDS",
            "EU_AI_ACT.ART_9",
            "EU_AI_ACT.ART_10",
            "EU_AI_ACT.ART_12",
            "EU_AI_ACT.ART_14",
            "EU_AI_ACT.ART_72",
            "EU_AI_ACT.FAIRNESS",
            "NIST_AI_RMF.GOVERN",
            "NIST_AI_RMF.MEASURE",
            "NIST_AI_RMF.MANAGE",
        ),
        accountable_human="the credit officer",
        killer_obligation="adverse-action reasons; disparate-impact testing",
    ),
    RegimeProfile(
        vertical="clinical_coding",
        applicable_regimes=(
            Regime.HIPAA,
            Regime.FDA_PART11,
            Regime.EU_AI_ACT,
            Regime.NIST_AI_RMF,
        ),
        applicable_requirement_ids=(
            "HIPAA.SAFEGUARDS",
            "HIPAA.AUDIT",
            "FDA_PART11.ERECORDS",
            "EU_AI_ACT.ART_9",
            "EU_AI_ACT.ART_10",
            "EU_AI_ACT.ART_12",
            "EU_AI_ACT.ART_14",
            "EU_AI_ACT.ART_72",
            "NIST_AI_RMF.GOVERN",
            "NIST_AI_RMF.MEASURE",
            "NIST_AI_RMF.MANAGE",
        ),
        accountable_human="the certified coder / physician",
        killer_obligation="no upcoding (fraud); PHI protection; certified-coder sign-off",
    ),
    RegimeProfile(
        vertical="software",
        applicable_regimes=(Regime.NIST_AI_RMF,),
        applicable_requirement_ids=(
            "NIST_AI_RMF.GOVERN",
            "NIST_AI_RMF.MAP",
            "NIST_AI_RMF.MEASURE",
            "NIST_AI_RMF.MANAGE",
        ),
        accountable_human="the engineer / code reviewer",
        killer_obligation="secure SDLC; IP/licensing hygiene (lightest regime)",
    ),
)

PROFILES: dict[str, RegimeProfile] = {p.vertical: p for p in _PROFILE_LIST}


# --------------------------------------------------------------------------- #
# Lookups
# --------------------------------------------------------------------------- #


def get_requirement(requirement_id: str) -> Requirement:
    """Return the seeded :class:`Requirement`, or raise ``KeyError``."""
    return REQUIREMENTS[requirement_id]


def get_control(control_id: str) -> Control:
    """Return the seeded :class:`Control`, or raise ``KeyError``."""
    return CONTROLS[control_id]


def get_profile(vertical: str) -> RegimeProfile:
    """Return the seeded :class:`RegimeProfile` for a vertical, or raise ``KeyError``."""
    return PROFILES[vertical]


# --------------------------------------------------------------------------- #
# The control matrix
# --------------------------------------------------------------------------- #

_SUMMARY_KEY: dict[BaselineStatus, str] = {
    BaselineStatus.SATISFIED: "satisfied",
    BaselineStatus.PARTIAL: "partial",
    BaselineStatus.GAP: "gap",
    BaselineStatus.NOT_APPLICABLE: "na",
}


def _effective_status(
    baseline: BaselineStatus,
    mapped_control_ids: tuple[str, ...],
    controls_present: set[str],
) -> tuple[BaselineStatus, str]:
    """Downgrade the mapping's baseline to GAP if any *required* control is absent.

    A mapped-but-absent control means the evidence a regulator would ask for does not
    exist in this deployment — so however good the baseline design is, the effective
    status is a GAP. ``NOT_APPLICABLE`` never downgrades; an already-GAP baseline (an
    unbuilt component) stays a GAP.
    """
    if baseline == BaselineStatus.NOT_APPLICABLE:
        return baseline, ""
    if baseline == BaselineStatus.GAP:
        return baseline, ""
    absent = [cid for cid in mapped_control_ids if cid not in controls_present]
    if absent:
        return (
            BaselineStatus.GAP,
            f"mapped control(s) absent in this deployment: {', '.join(absent)}",
        )
    return baseline, ""


def control_matrix(profile: RegimeProfile, controls_present: set[str]) -> ControlMatrix:
    """Resolve a per-deployment :class:`ControlMatrix` for ``profile``.

    For each applicable requirement: look up its mapping, resolve the mapped controls,
    and compute the **effective** status — the mapping's honest baseline, downgraded to
    ``GAP`` if any mapped control is not in ``controls_present``. ``evidence_kinds`` are
    the artifact kinds of the mapped controls that are actually present (the evidence
    that could be produced). The ``summary`` counts rows by effective status.

    A requirement with no seeded mapping is surfaced as a ``GAP`` row (never silently
    dropped) so the matrix can never overstate coverage.
    """
    rows: list[MatrixRow] = []
    summary: dict[str, int] = {"satisfied": 0, "partial": 0, "gap": 0, "na": 0}

    for req_id in profile.applicable_requirement_ids:
        requirement = REQUIREMENTS[req_id]
        mapping = MAPPINGS.get(req_id)

        if mapping is None:
            row = MatrixRow(
                requirement=requirement,
                mapped_controls=(),
                status=BaselineStatus.GAP,
                evidence_kinds=(),
                note="no control mapping seeded for this requirement",
            )
            rows.append(row)
            summary["gap"] += 1
            continue

        mapped_controls = tuple(CONTROLS[cid] for cid in mapping.control_ids if cid in CONTROLS)
        status, downgrade_note = _effective_status(
            mapping.baseline_status, mapping.control_ids, controls_present
        )

        evidence_kinds: tuple[EvidenceKind, ...] = tuple(
            dict.fromkeys(  # dedupe, order-preserving
                c.evidence_kind for c in mapped_controls if c.id in controls_present
            )
        )

        note = mapping.note
        if downgrade_note:
            note = f"{note} [{downgrade_note}]" if note else downgrade_note

        rows.append(
            MatrixRow(
                requirement=requirement,
                mapped_controls=mapped_controls,
                status=status,
                evidence_kinds=evidence_kinds,
                note=note,
            )
        )
        summary[_SUMMARY_KEY[status]] += 1

    return ControlMatrix(profile=profile, rows=tuple(rows), summary=summary)
