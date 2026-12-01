"""Reusable domain-verifier families (WS2, plan-privileged-core-factory-2026-07-12).

The referee checks a body calls to settle whether a claim ties to its cited
sources, on the **cite-or-abstain** contract (:class:`VerifierResult` is tri-state:
``True`` supported / ``False`` refuted / ``None`` ABSTAIN → review). Separate from
the ADR-008 trust battery and the ADR-042 body registry — see :mod:`.base`.

Built here (WS2-M0/M1, deterministic):

* **V4 Numeric-recompute** — :class:`NumericRecomputeVerifier` (``"numeric_recompute"``)
* **V2 Reconciliation** — :class:`ReconciliationVerifier` (``"reconciliation"``)

Built here (WS2-M2, pluggable-backend COMPONENT — reliability measured separately):

* **V1 Document-grounding** — :class:`DocumentGroundingVerifier` (``"document_grounding"``);
  claim ↔ source span, generalizes EXP-053. Ships with a deterministic default
  :class:`LexicalOverlapBackend` and a pluggable :class:`GroundingBackend` seam for
  a MiniCheck / NLI / LLM-judge backend. **No accuracy number is claimed** — its
  precision / recall / abstain-rate are the subject of the pre-registered WS2-M3 EXP.

**Not built here** — the remaining fuzzy families each need their own
pre-registered reliability EXP before they can ground a finding (plan §WS2):

* **V3 Rule/schema-conformance** (fuzzy checklist/spec conformance) — WS2-M4.
* **V5 Cross-match / catalog** (fuzzy entity matching) — WS2-M4.

Do not stub the remaining fuzzy families as deterministic verifiers here — their
non-determinism is exactly what the reliability EXP measures.

A body calls a registered verifier like::

    from lab.platform.domain_verify import get

    verifier = get("numeric_recompute")
    result = verifier.verify(
        claim=1234.50,
        sources={"op": "foot", "inputs": [1000.00, 200.00, 34.50]},
    )
    if result.supported is True:
        emit(claim, evidence=result.evidence)   # grounded
    elif result.supported is False:
        flag_refuted(claim, result.reason)
    else:  # result.supported is None
        route_to_review(claim, result.reason)   # ABSTAIN
"""

from __future__ import annotations

from lab.platform.domain_verify.base import (
    Ctx,
    DomainVerifier,
    Evidence,
    GoldenCase,
    GoldenReport,
    VerifierResult,
    all,
    assert_golden,
    get,
    register,
    run_golden,
    unregister,
)
from lab.platform.domain_verify.document_grounding import (
    ContradictionBackend,
    DocumentGroundingVerifier,
    GroundingBackend,
    LexicalOverlapBackend,
)
from lab.platform.domain_verify.recompute import NumericRecomputeVerifier
from lab.platform.domain_verify.reconciliation import ReconciliationVerifier

__all__ = [
    "ContradictionBackend",
    "Ctx",
    "DocumentGroundingVerifier",
    "DomainVerifier",
    "Evidence",
    "GoldenCase",
    "GoldenReport",
    "GroundingBackend",
    "LexicalOverlapBackend",
    "NumericRecomputeVerifier",
    "ReconciliationVerifier",
    "VerifierResult",
    "all",
    "assert_golden",
    "get",
    "register",
    "run_golden",
    "unregister",
]

# Register the deterministic families at import (additive; replace=True so a
# module re-import under test collection does not raise on the duplicate name).
register(NumericRecomputeVerifier(), replace=True)
register(ReconciliationVerifier(), replace=True)
# V1 document-grounding with its default deterministic backend (WS2-M2). The real
# MiniCheck/NLI/LLM-judge backend is injected at the call site for deployment.
register(DocumentGroundingVerifier(), replace=True)
