"""G-C8 residency + zero-egress attestation — assembly, signing, rendering.

Covers: a local-locus, egress-denied config yields the correct fields + a zero-egress
verdict + the de-identified-only crossing statement; an allowlisted host defeats
zero-egress; the signed variant verifies against the public key and fails against a
wrong key / when unsigned; render_attestation is non-empty and carries the
configuration-only disclaimer.
"""

from __future__ import annotations

from datetime import UTC, datetime

from lab.eval.compliance.residency import (
    BoundaryConfig,
    ContainerSpecSummary,
    ResidencyAttestation,
    attest_residency,
    render_attestation,
)
from lab.platform.signing import generate_keypair

_NOW = datetime(2026, 7, 12, 15, 30, tzinfo=UTC)


def _local_denied() -> ResidencyAttestation:
    return attest_residency(
        deployment_id="credit-prod-eu-01",
        boundary_config=BoundaryConfig(data_region="eu-west-1", orchestrator_locus="local"),
        container_spec_summary=ContainerSpecSummary(
            network_default="deny",
            allowed_hosts=(),
            runtime="runsc",
            image="localhost/lab-agent-sandbox:0.4",
        ),
        provenance_ref="provenance://credit-prod-eu-01/2026-07-12",
        now=_NOW,
    )


# --------------------------------------------------------------------------- #
# Assembly
# --------------------------------------------------------------------------- #


def test_local_denied_config_fields_and_zero_egress() -> None:
    att = _local_denied()
    assert att.deployment_id == "credit-prod-eu-01"
    assert att.data_region == "eu-west-1"
    assert att.orchestrator_locus == "local"
    assert att.egress_default == "deny"
    assert att.egress_allowed_hosts == ()
    assert att.zero_egress is True
    assert att.container_runtime == "runsc"
    assert att.provenance_ref.startswith("provenance://")
    # the crossing statement is the structured / de-identified-only invariant
    assert "de-identified" in att.crossing_statement
    assert "never raw values" in att.crossing_statement
    # unsigned by default
    assert att.signature is None
    assert att.is_signed is False


def test_allowlisted_host_defeats_zero_egress() -> None:
    att = attest_residency(
        deployment_id="d2",
        boundary_config=BoundaryConfig(data_region="us-east-1", orchestrator_locus="cloud"),
        container_spec_summary=ContainerSpecSummary(
            network_default="allow", allowed_hosts=("api.internal.example",)
        ),
        provenance_ref="provenance://d2",
        now=_NOW,
    )
    assert att.zero_egress is False
    assert "api.internal.example" in att.egress_policy
    assert att.orchestrator_locus == "cloud"


def test_custom_crossing_policy_carried_through() -> None:
    att = attest_residency(
        deployment_id="d3",
        boundary_config=BoundaryConfig(
            data_region="us-east-1",
            orchestrator_locus="local",
            crossing_policy="Only aggregate counts cross.",
        ),
        container_spec_summary=ContainerSpecSummary(network_default="deny"),
        provenance_ref="provenance://d3",
        now=_NOW,
    )
    assert att.crossing_statement == "Only aggregate counts cross."


# --------------------------------------------------------------------------- #
# Signing + verification
# --------------------------------------------------------------------------- #


def test_signed_variant_verifies() -> None:
    priv, pub = generate_keypair()
    att = attest_residency(
        deployment_id="credit-prod-eu-01",
        boundary_config=BoundaryConfig(data_region="eu-west-1", orchestrator_locus="local"),
        container_spec_summary=ContainerSpecSummary(network_default="deny", runtime="runsc"),
        provenance_ref="provenance://credit-prod-eu-01",
        now=_NOW,
        signing_key=priv,
    )
    assert att.is_signed
    assert att.signature is not None
    assert att.verify(pub) is True
    # a different key does not verify
    _, other_pub = generate_keypair()
    assert att.verify(other_pub) is False


def test_unsigned_attestation_does_not_verify() -> None:
    priv, pub = generate_keypair()
    del priv
    att = _local_denied()
    assert att.verify(pub) is False


def test_canonical_summary_is_signature_independent() -> None:
    priv, _pub = generate_keypair()
    unsigned = _local_denied()
    signed = attest_residency(
        deployment_id="credit-prod-eu-01",
        boundary_config=BoundaryConfig(data_region="eu-west-1", orchestrator_locus="local"),
        container_spec_summary=ContainerSpecSummary(
            network_default="deny",
            allowed_hosts=(),
            runtime="runsc",
            image="localhost/lab-agent-sandbox:0.4",
        ),
        provenance_ref="provenance://credit-prod-eu-01/2026-07-12",
        now=_NOW,
        signing_key=priv,
    )
    # the signed message excludes the signature field, so summaries match.
    assert unsigned.canonical_summary() == signed.canonical_summary()


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #


def test_render_attestation_nonempty_with_disclaimer() -> None:
    text = render_attestation(_local_denied())
    assert text.strip()
    assert "DATA-RESIDENCY & ZERO-EGRESS ATTESTATION" in text
    assert "eu-west-1" in text
    assert "Zero-egress: YES" in text
    assert "UNSIGNED" in text
    # honesty: configuration-only, counsel's determination
    assert "NOT a legal guarantee" in text
    assert "counsel" in text.lower()


def test_render_signed_shows_signature() -> None:
    priv, _pub = generate_keypair()
    att = attest_residency(
        deployment_id="d4",
        boundary_config=BoundaryConfig(data_region="us-east-1", orchestrator_locus="local"),
        container_spec_summary=ContainerSpecSummary(network_default="deny"),
        provenance_ref="provenance://d4",
        now=_NOW,
        signing_key=priv,
    )
    text = render_attestation(att)
    assert "Signature (ed25519):" in text
    assert "UNSIGNED" not in text
