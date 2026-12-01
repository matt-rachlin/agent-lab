"""Self-registering cert: ADR-008 evidence-gated trust-ladder promotion.

Certifies that an unverified / under-evidenced run cannot be promoted to a
deployable trust rung (``verified`` / ``finding``). Real path:
:func:`lab.platform.certification.promote` / ``refusal_reasons``. See
``scripts/certify_trust_ladder.py`` for the method + falsifiability.
"""

from __future__ import annotations

from pathlib import Path

from lab.platform.cert_registry import Certifier, register_cert

register_cert(
    Certifier(
        name="trust-ladder-evidence-gate",
        domain="trust",
        cadence="ci",
        summary="an unverified/under-evidenced run cannot be promoted to a deployable "
        "trust rung (ADR-008); full evidence flips it to allowed (non-vacuity control).",
        command=["python", "scripts/certify_trust_ladder.py"],
        artifact=Path("analysis/trust-ladder-cert.json"),
        falsifiability_ref="packages/lab-platform/tests/test_trust_ladder_cert.py::"
        "test_cert_is_falsifiable_when_the_evidence_gate_is_removed",
    )
)
