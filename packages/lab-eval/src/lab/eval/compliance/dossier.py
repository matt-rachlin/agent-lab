"""G-C3 — the regulatory dossier generator (compliance/governance layer).

The **highest-leverage** compliance component (§3): every regulated deployment needs
a dossier — the technical file / model card / validation report / intended-use +
human-oversight description / risk assessment. This module assembles one from the
artifacts the factory already produces:

* the per-vertical :class:`~lab.eval.compliance.controls.RegimeProfile` (who is
  accountable, which regimes bind);
* a :class:`~lab.eval.vertical_cert.VerticalCertResult` (the measured validation
  numbers) — or ``None`` when the system has not yet been validated;
* a :class:`~lab.eval.compliance.controls.ControlMatrix` (G-C4, embedded whole);
* an optional provenance summary (the records/logging evidence).

Two invariants, both about **honesty** (§3):

1. ``limitations_and_external_steps`` is **always** populated — it names the non-code
   needs the lab equips but cannot self-supply (SOC 2 / ISO 27001, per-vertical
   counsel of record, BAAs/DPAs) and states plainly that a generated dossier is
   *evidence assembly, not a determination of regulatory sufficiency*.
2. A dossier **never implies compliance is achieved.** ``NOT YET VALIDATED`` is
   surfaced loudly when no cert result is supplied, and every ``GAP``/``PARTIAL`` row
   of the embedded control matrix is carried through to the rendered document.

Pure library — stdlib + pydantic only.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from lab.eval.compliance.controls import ControlMatrix, RegimeProfile
from lab.eval.vertical_cert import VerticalCertResult

__all__ = [
    "Dossier",
    "generate_dossier",
    "render_markdown",
]


# The standing non-code / organizational needs (§3 "The non-code needs"). Always
# emitted so a dossier can never be mistaken for a compliance determination.
_STANDING_LIMITATIONS: tuple[str, ...] = (
    "This dossier is EVIDENCE ASSEMBLY, not a determination of regulatory "
    "sufficiency or a claim that compliance is achieved.",
    "Organizational certifications (SOC 2 Type II, ISO 27001) are external audit "
    "engagements the lab equips with evidence but cannot self-supply.",
    "Per-vertical, per-jurisdiction legal/compliance counsel of record is required; "
    "the regime map is a starting point, not legal advice, and the specifics move.",
    "Contracting posture must be in place: BAAs (HIPAA), DPAs (GDPR), a "
    "shared-responsibility model, and the explicit 'tool, not regulated actor' framing.",
    "The accountable-human invariant must be validated for this vertical (UPL / "
    "practice-of-medicine / investment-advice / auditor-independence as applicable).",
)


class Dossier(BaseModel):
    """The assembled regulatory dossier for one deployment (§3 G-C3)."""

    model_config = ConfigDict(frozen=True)

    vertical: str = Field(..., min_length=1)
    accountable_human: str = Field(..., min_length=1)
    intended_use: str = Field(..., min_length=1)
    system_description: str = Field(..., min_length=1)
    data_governance: str = Field(..., min_length=1)
    human_oversight: str = Field(..., min_length=1)
    risk_management: str = Field(..., min_length=1)
    validation_performance: str = Field(..., min_length=1)
    records_logging: str = Field(..., min_length=1)
    control_matrix: ControlMatrix
    limitations_and_external_steps: tuple[str, ...] = Field(..., min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)


# --------------------------------------------------------------------------- #
# Section builders
# --------------------------------------------------------------------------- #


def _fmt_opt(value: float | None, digits: int = 3) -> str:
    return f"{value:.{digits}f}" if value is not None else "n/a"


def _validation_section(cert_result: VerticalCertResult | None) -> str:
    """The validation-report section from a cert result (or the honest fallback)."""
    if cert_result is None:
        return (
            "NOT YET VALIDATED. No `deployable-vertical` certificate has been produced "
            "for this system. The verified-channel accuracy / false-positive rate, "
            "confidence interval, pass^k reliability, and canary leakage gate are all "
            "UNKNOWN. This system must not be deployed in a regulated setting on the "
            "strength of this dossier."
        )

    lines: list[str] = []
    lines.append(f"Certificate verdict: {cert_result.verdict}.")
    lines.append(
        f"Metric under gate: {cert_result.metric}. "
        f"Point estimate {cert_result.point:.3f} "
        f"(95%-style CI [{cert_result.ci_low:.3f}, {cert_result.ci_high:.3f}])."
    )
    lines.append(
        f"Verified-channel accuracy: {_fmt_opt(cert_result.verified_accuracy)}; "
        f"verified-channel false-positive rate: {_fmt_opt(cert_result.verified_fp)}."
    )
    lines.append(
        f"Reliability: pass^{cert_result.k} = {_fmt_opt(cert_result.passk)} "
        f"over {cert_result.n_seeds} seed(s)."
    )
    lines.append(
        f"Sample: {cert_result.n_items_assessable} labelled item(s) on the verified "
        f"channel; {cert_result.n_verified} verified emission(s), "
        f"{cert_result.n_assessable} assessable, {cert_result.n_unassessable} unassessable."
    )
    if cert_result.leakage is not None:
        leak = cert_result.leakage
        verdict = "PASSED" if leak.passed else "FAILED"
        lines.append(
            f"Canary leakage gate: {verdict} "
            f"({leak.canaries_crossed}/{leak.canaries_seeded} canaries crossed)."
        )
    else:
        lines.append("Canary leakage gate: not run in this certification.")
    if cert_result.reasons:
        lines.append("Gate detail: " + "; ".join(cert_result.reasons) + ".")
    return "\n".join(lines)


def _system_description(profile: RegimeProfile) -> str:
    regimes = ", ".join(r.value for r in profile.applicable_regimes)
    return (
        f"A Privileged Core vertical system for the '{profile.vertical}' domain. The "
        "system is a tool used by the accountable licensed human; it is NOT the "
        "regulated actor. It runs a verifier-grounded body (ADR-042) inside a "
        "containerized enclave (ADR-039) behind a result-minimization boundary: raw "
        "and sensitive inputs stay inside the enclave and only minimal, "
        "schema-shaped, source-grounded results cross. Low-confidence or accountable "
        f"decisions are escalated to {profile.accountable_human}. "
        f"Applicable regimes: {regimes}."
    )


def _data_governance(profile: RegimeProfile) -> str:
    return (
        "Data governance rests on the result-minimization boundary and "
        "containerization (ADR-039): inputs are processed inside an isolated enclave, "
        "raw values never leave, and the boundary emits only the minimal fields a "
        "downstream consumer needs. Every crossing is recorded (keys and token ids "
        "only, never values) in the provenance log. Data quality / provenance / "
        "minimization map to EU AI Act Art. 10 and the sectoral safeguards "
        f"(GLBA / HIPAA) that bind the '{profile.vertical}' vertical. Regulated-grade "
        "access control and segregation-of-duties (G-C6) are an open item — see the "
        "limitations section and the control matrix."
    )


def _human_oversight(profile: RegimeProfile) -> str:
    return (
        "Human oversight is architectural and non-bypassable. The accountable act is "
        f"reserved to {profile.accountable_human}, who owns the escalated decision. "
        "The escalation gate cannot be bypassed by the model (it is enforced like the "
        "authorization gate), which is the load-bearing control for EU AI Act Art. 14, "
        "SR 11-7 governance, and the vertical's licensing regime. The killer "
        f"obligation for this vertical: {profile.killer_obligation}."
    )


def _risk_management(profile: RegimeProfile, cert_result: VerticalCertResult | None) -> str:
    validated = cert_result is not None
    base = (
        "Risk management follows the lab's pre-registration discipline (ADR-004: N>=8 "
        "seeds, pass^k, bootstrap CIs) and the `deployable-vertical` certifier, which "
        "turns reliability into a measured, CI-bounded number with a fail-closed "
        "verdict. This maps to EU AI Act Art. 9, SR 11-7 validation, and NIST AI RMF "
        "MEASURE/MANAGE."
    )
    if validated:
        return base + " A certificate has been produced — see Validation & Performance."
    return (
        base + " NO certificate has yet been produced for this system; the risk assessment "
        "is INCOMPLETE until validation runs (see Validation & Performance)."
    )


def _records_logging(provenance_summary: dict[str, Any] | None) -> str:
    head = (
        "Automatic logging is provided by the append-only provenance log: every "
        "boundary crossing appends a record capturing the run id, agent, schema, field "
        "keys and token ids (never values), a content hash, and the crossed/held "
        "decision. This is the recordkeeping substrate for EU AI Act Art. 12, HIPAA "
        "audit controls, and FDA 21 CFR Part 11 audit trails."
    )
    if provenance_summary:
        rows = "; ".join(f"{k}={v}" for k, v in provenance_summary.items())
        summary = f" Provenance summary for this deployment: {rows}."
    else:
        summary = (
            " No provenance summary was supplied for this dossier; attach the run's "
            "provenance-log summary before submission."
        )
    tail = (
        " Compliant immutable / WORM retention with a retention schedule and legal-hold "
        "(SEC 17a-4, EU Art. 12 >=6-month, Part 11 tamper-evidence) is G-C2 and is NOT "
        "yet built — see the limitations section."
    )
    return head + summary + tail


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #


def generate_dossier(
    *,
    profile: RegimeProfile,
    intended_use: str,
    cert_result: VerticalCertResult | None,
    control_matrix: ControlMatrix,
    provenance_summary: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
) -> Dossier:
    """Assemble a :class:`Dossier` from the factory artifacts.

    ``validation_performance`` is derived from ``cert_result`` (verdict, verified
    accuracy / FP with CI, pass^k, and the canary leakage gate if it ran) — or the
    loud ``NOT YET VALIDATED`` fallback when ``cert_result`` is ``None``. The
    architecture-narrative sections are templated to ``profile``. ``control_matrix``
    (G-C4) is embedded whole so every GAP/PARTIAL is carried through.
    ``limitations_and_external_steps`` is always non-empty.
    """
    return Dossier(
        vertical=profile.vertical,
        accountable_human=profile.accountable_human,
        intended_use=intended_use,
        system_description=_system_description(profile),
        data_governance=_data_governance(profile),
        human_oversight=_human_oversight(profile),
        risk_management=_risk_management(profile, cert_result),
        validation_performance=_validation_section(cert_result),
        records_logging=_records_logging(provenance_summary),
        control_matrix=control_matrix,
        limitations_and_external_steps=_STANDING_LIMITATIONS,
        metadata=metadata or {},
    )


def _matrix_table(matrix: ControlMatrix) -> str:
    """Render the control matrix as a GitHub-flavoured Markdown table."""
    lines: list[str] = [
        "| Requirement | Regime | Theme | Status | Controls | Evidence | Note |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in matrix.rows:
        req = row.requirement
        controls = ", ".join(c.id for c in row.mapped_controls) or "—"
        evidence = ", ".join(row.evidence_kinds) or "—"
        note = row.note.replace("|", "\\|").replace("\n", " ") or "—"
        lines.append(
            f"| {req.citation} | {req.regime.value} | {req.theme.value} | "
            f"{row.status.value} | {controls} | {evidence} | {note} |"
        )
    return "\n".join(lines)


def render_markdown(dossier: Dossier) -> str:
    """Render a regulator / auditor / TPRM-readable Markdown document.

    Headed sections, the control matrix as a table, the validation numbers, and the
    always-present limitations. Everything the dossier carries is surfaced — no GAP is
    hidden and no compliance claim is implied.
    """
    m = dossier.control_matrix
    s = m.summary
    parts: list[str] = []

    parts.append(f"# Regulatory Dossier — {dossier.vertical}")
    parts.append(
        "> This document is evidence assembly, **not** a determination of regulatory "
        "sufficiency. Compliance is not implied by its existence."
    )
    parts.append(f"**Accountable human of record:** {dossier.accountable_human}")

    if dossier.metadata:
        meta = "  \n".join(f"- **{k}:** {v}" for k, v in dossier.metadata.items())
        parts.append("## Metadata\n" + meta)

    parts.append("## 1. Intended Use\n" + dossier.intended_use)
    parts.append("## 2. System Description\n" + dossier.system_description)
    parts.append("## 3. Data Governance\n" + dossier.data_governance)
    parts.append("## 4. Human Oversight\n" + dossier.human_oversight)
    parts.append("## 5. Risk Management\n" + dossier.risk_management)
    parts.append("## 6. Validation & Performance\n" + dossier.validation_performance)
    parts.append("## 7. Records & Logging\n" + dossier.records_logging)

    matrix_head = (
        "## 8. Control Matrix\n"
        f"Coverage: {s.get('satisfied', 0)} satisfied, {s.get('partial', 0)} partial, "
        f"{s.get('gap', 0)} gap, {s.get('na', 0)} not-applicable.\n"
    )
    parts.append(matrix_head + _matrix_table(m))

    lim = "\n".join(f"- {item}" for item in dossier.limitations_and_external_steps)
    parts.append("## 9. Limitations & External Steps\n" + lim)

    return "\n\n".join(parts) + "\n"
