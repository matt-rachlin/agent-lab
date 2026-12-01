# INACTIVE LAYER (external audit ARCH-4, 2026-07-13). This ~2.3k-line
# compliance/governance layer has ZERO live (non-test) importers and its
# governing ADR-068 is status=proposed ("ratified when the first regulated
# vertical exists" — none does). It is deliberate forward-scaffolding, not a
# wired dependency; nothing in the deployable path imports it. Do not treat its
# presence as an active control. Wire it (and ratify ADR-068) only when a real
# regulated vertical is built.
"""Compliance / governance layer (G-C, ``regulatory-compliance-readiness`` §3).

The regulator-legible evidence layer on top of the Privileged Core factory: it turns
the built architecture controls (boundary, verifier, certifier, provenance) into the
control matrices and dossiers a regulator / auditor / TPRM asks for — honestly, never
implying compliance is achieved.

* **G-C4** (:mod:`~lab.eval.compliance.controls`) — the control-mapping framework:
  regime requirements -> architecture controls -> a per-deployment control matrix.
* **G-C3** (:mod:`~lab.eval.compliance.dossier`) — the regulatory dossier generator.
* **G-C5** (:mod:`~lab.eval.compliance.adverse_action`) — adverse-action / reason-code
  artifacts, cite-or-abstain over grounded verifier results (never invents a reason).
* **G-C8** (:mod:`~lab.eval.compliance.residency`) — data-residency attestation over the
  boundary + container posture (signed; describes configuration, never claims compliance).
"""

from lab.eval.compliance.adverse_action import (
    AdverseActionNotice,
    IncompleteReason,
    ReasonCode,
    build_adverse_action,
    render_notice,
)
from lab.eval.compliance.controls import (
    CONTROLS,
    MAPPINGS,
    PROFILES,
    REQUIREMENTS,
    BaselineStatus,
    Control,
    ControlMatrix,
    EvidenceKind,
    Mapping,
    MatrixRow,
    Regime,
    RegimeProfile,
    Requirement,
    RequirementTheme,
    control_matrix,
    get_control,
    get_profile,
    get_requirement,
)
from lab.eval.compliance.dossier import (
    Dossier,
    generate_dossier,
    render_markdown,
)
from lab.eval.compliance.residency import (
    BoundaryConfig,
    ContainerSpecSummary,
    ResidencyAttestation,
    attest_residency,
    render_attestation,
)

__all__ = [
    "CONTROLS",
    "MAPPINGS",
    "PROFILES",
    "REQUIREMENTS",
    "AdverseActionNotice",
    "BaselineStatus",
    "BoundaryConfig",
    "ContainerSpecSummary",
    "Control",
    "ControlMatrix",
    "Dossier",
    "EvidenceKind",
    "IncompleteReason",
    "Mapping",
    "MatrixRow",
    "ReasonCode",
    "Regime",
    "RegimeProfile",
    "Requirement",
    "RequirementTheme",
    "ResidencyAttestation",
    "attest_residency",
    "build_adverse_action",
    "control_matrix",
    "generate_dossier",
    "get_control",
    "get_profile",
    "get_requirement",
    "render_attestation",
    "render_markdown",
    "render_notice",
]
