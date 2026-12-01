"""Self-registering cert: ADR-004 pre-registration numeric gate.

Certifies that an under-powered EXP plan (N<8 seeds, or a significance claim
across >1 hypothesis with no multiplicity control) is REFUSED at the
commit/register boundary, while a well-powered plan passes. Real path:
:func:`lab.core.experiment.validate_plan` + the ``lint-exp-prereg`` hook. See
``scripts/certify_prereg_gate.py`` for the method, honest scope note, and
falsifiability.
"""

from __future__ import annotations

from pathlib import Path

from lab.platform.cert_registry import Certifier, register_cert

register_cert(
    Certifier(
        name="prereg-numeric-gate",
        domain="trust",
        cadence="ci",
        summary="an under-powered EXP plan (N<8 seeds / missing multiplicity control) is "
        "refused by the ADR-004 numeric gate; a well-powered plan passes (non-vacuity).",
        command=["python", "scripts/certify_prereg_gate.py"],
        artifact=Path("analysis/prereg-gate-cert.json"),
        falsifiability_ref="packages/lab-platform/tests/test_prereg_gate_cert.py::"
        "test_cert_is_falsifiable_when_the_seed_floor_is_removed",
    )
)
