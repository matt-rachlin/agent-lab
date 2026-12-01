"""Registered lab certifiers. Importing this package self-registers every cert.

Add a cert by registering it here (or in a submodule imported here). Each entry is a
falsifiable, real-path proof of one operational claim — see
docs/plans/plan-certify-lab-ops-2026-07-17.md for the standard and the backlog.
"""

from __future__ import annotations

from pathlib import Path

from lab.platform.cert_registry import Certifier, register_cert

_A = Path("analysis")
_LTS = _A / "layers-to-shipped-2026-07-16"

# --- Wave 0: the certs already built (2026-07-17) --------------------------------

register_cert(
    Certifier(
        name="rag-retrieval-correctness",
        domain="context",
        cadence="ci",
        summary="hybrid_query returns the full pool and both dense+sparse legs contribute "
        "(guards the lancedb to_arrow 10-row silent-gut).",
        command=["python", "scripts/certify_rag_retrieval.py"],
        artifact=_A / "rag-retrieval-cert.json",
        falsifiability_ref="packages/lab-rag/tests/test_retrieval_correctness_cert.py::"
        "test_cert_is_falsifiable_under_the_10_row_cap",
    )
)

register_cert(
    Certifier(
        name="adr039-containment",
        domain="runtime",
        cadence="scheduled",  # real podman + ephemeral network
        summary="a contained agent posture cannot egress (none/internal block; bridge is a "
        "positive control) and host secrets are isolated.",
        command=["python", "scripts/certify_containment.py"],
        artifact=_A / "containment-cert.json",
        falsifiability_ref="scripts/certify_containment.py (a bridge-joining spec emits "
        "--network podman -> contained_spec_not_leaky=False; proven in the commit message)",
    )
)

register_cert(
    Certifier(
        name="exec-fabric-matrix",
        domain="exec-fabric",
        cadence="scheduled",  # GPU + (with --paid) cloud spend
        summary="no-skip engine/tier matrix + tier gating + cross-tier equivalence on the "
        "real serving path.",
        command=["python", "scripts/certify_execution_fabric.py", "--stub", "--offline"],
        artifact=_LTS / "cert-exec-fabric.json",
        artifact_pass_key="enforcement_status",  # noqa: S106 — cert-criteria field name, not a secret
        artifact_pass_value="PASS",  # noqa: S106 — cert-criteria expected value, not a secret
        falsifiability_ref="scripts/certify_execution_fabric.py (5 real-code-path negative "
        "probes: uncertified/local-only/unknown-alias/frontier/fallback refusals)",
    )
)

register_cert(
    Certifier(
        name="compositions-enforcement",
        domain="trust",
        cadence="ci",
        summary="every composition primitive preserves the evidence envelope; verifier/"
        "authority/router negative probes refuse.",
        command=["python", "scripts/certify_compositions.py", "--stub"],
        artifact=_LTS / "certify-compositions.json",
        artifact_pass_key="enforcement_status",  # noqa: S106 — cert-criteria field name, not a secret
        artifact_pass_value="PASS",  # noqa: S106 — cert-criteria expected value, not a secret
        falsifiability_ref="scripts/certify_compositions.py (negative probes: stripped "
        "verifier/envelope, authority understatement, default-single router, fail-closed bodies)",
    )
)
