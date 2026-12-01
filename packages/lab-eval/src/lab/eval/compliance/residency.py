"""G-C8 — the data-residency + zero-egress attestation (compliance/governance layer).

Turns the Privileged Core's boundary + containment into a signed **residency +
zero-egress attestation** (``regulatory-compliance-readiness`` §3 G-C8). Cross-border
and sensitive-data verticals must attest, for a TPRM / DPA / GLBA / state-privacy
review, *where the data lives*, *where the orchestration runs*, *what may leave the
enclave*, and *that egress is denied*.

The attestation is assembled from configuration the factory already carries:

* the **boundary config** — the data region and the orchestrator locus (local vs
  cloud), plus the boundary's crossing policy (what may cross: structured,
  de-identified results only — ADR-066 G1 / the result-minimization boundary);
* the **container spec summary** — the ADR-039 network egress posture
  (``network.default`` deny/allow + any allowlisted hosts) and the runtime/image;
* the **provenance-log reference** — the append-only record of exactly what crossed,
  which anchors the attestation to auditable evidence.

Optionally the attestation is **signed** (ed25519, reusing
:mod:`lab.platform.signing`) over a deterministic
:meth:`~ResidencyAttestation.canonical_summary`; the summary is
:meth:`~ResidencyAttestation.verify`-able against the public key.

**Honesty (§3).** This attests the *configuration* as recorded — it is **not** a legal
guarantee of data residency, nor proof that no data ever left the region. Verifying the
config matches the running deployment, and its legal sufficiency under GDPR / GLBA /
state privacy, is the deployer's and its counsel's determination.

Pure library — stdlib + pydantic; signing via :mod:`lab.platform.signing` (cryptography).
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from lab.platform.signing import sign as _sign
from lab.platform.signing import verify as _verify

__all__ = [
    "BoundaryConfig",
    "ContainerSpecSummary",
    "ResidencyAttestation",
    "attest_residency",
    "render_attestation",
]

Locus = Literal["local", "cloud"]

# The default statement of what may cross the result-minimization boundary — the
# structured/de-identified-only invariant (spec of record: the boundary emits only
# schema-shaped fields + opaque token ids, never raw values).
_DEFAULT_CROSSING_POLICY = (
    "Only structured, schema-shaped, de-identified results (allowlisted field keys and "
    "opaque token ids, never raw values) may cross the result-minimization boundary; "
    "raw and sensitive inputs remain inside the local enclave."
)

# The standing honesty disclaimer — always rendered.
_CONFIG_DISCLAIMER = (
    "This attestation certifies the DEPLOYMENT CONFIGURATION (data region, orchestrator "
    "locus, container egress policy, and boundary crossing policy) as recorded — it is "
    "NOT a legal guarantee of data residency, nor proof that no data left the region. "
    "Verifying that this configuration matches the running deployment, and its legal "
    "sufficiency under GDPR / GLBA / state-privacy law, is the deployer's and its "
    "counsel's determination."
)


class BoundaryConfig(BaseModel):
    """The boundary-side inputs the attestation is built over: where data lives, where
    orchestration runs, and the boundary's crossing policy."""

    model_config = ConfigDict(frozen=True)

    data_region: str = Field(..., min_length=1, description="e.g. 'us-east-1', 'eu-west'.")
    orchestrator_locus: Locus
    crossing_policy: str = Field(default=_DEFAULT_CROSSING_POLICY, min_length=1)


class ContainerSpecSummary(BaseModel):
    """The ADR-039 container-spec egress posture the attestation reads (a summary of a
    :class:`lab.platform.container_spec.ContainerSpec` — network default + allowlist,
    runtime and image)."""

    model_config = ConfigDict(frozen=True)

    network_default: Literal["deny", "allow"]
    allowed_hosts: tuple[str, ...] = ()
    runtime: str = ""
    image: str = ""


class ResidencyAttestation(BaseModel):
    """A residency + zero-egress attestation over a deployment's configuration (§3 G-C8)."""

    model_config = ConfigDict(frozen=True)

    deployment_id: str = Field(..., min_length=1)
    data_region: str = Field(..., min_length=1)
    orchestrator_locus: Locus
    egress_default: Literal["deny", "allow"]
    egress_allowed_hosts: tuple[str, ...] = ()
    container_runtime: str = ""
    container_image: str = ""
    crossing_statement: str = Field(..., min_length=1)
    provenance_ref: str = Field(..., min_length=1, description="Boundary provenance-log reference.")
    signed_at: datetime
    signature: str | None = None

    @property
    def zero_egress(self) -> bool:
        """True iff egress is default-deny with **no** allowlisted hosts — the
        zero-egress posture the attestation asserts for a sensitive-data enclave."""
        return self.egress_default == "deny" and not self.egress_allowed_hosts

    @property
    def egress_policy(self) -> str:
        """A one-line human-readable egress policy string (from the container config)."""
        if self.egress_allowed_hosts:
            hosts = ", ".join(self.egress_allowed_hosts)
            return f"{self.egress_default} (allowed hosts: {hosts})"
        return f"{self.egress_default} (0 allowed hosts)"

    @property
    def is_signed(self) -> bool:
        return self.signature is not None

    def canonical_summary(self) -> str:
        """The deterministic, signable/verifiable summary of the load-bearing fields.

        Excludes ``signature`` itself (it is the message that gets signed) so a signed
        and an unsigned attestation with identical configuration produce identical
        summaries.
        """
        parts = (
            f"deployment_id={self.deployment_id}",
            f"data_region={self.data_region}",
            f"orchestrator_locus={self.orchestrator_locus}",
            f"egress_default={self.egress_default}",
            f"egress_allowed_hosts={','.join(self.egress_allowed_hosts)}",
            f"zero_egress={self.zero_egress}",
            f"container_runtime={self.container_runtime}",
            f"container_image={self.container_image}",
            f"crossing_statement={self.crossing_statement}",
            f"provenance_ref={self.provenance_ref}",
            f"signed_at={self.signed_at.isoformat()}",
        )
        return "\n".join(parts)

    def verify(self, public_pem: bytes) -> bool:
        """Verify the attestation's signature against ``public_pem``. Returns ``False``
        for an unsigned attestation or a signature that does not match the summary."""
        if self.signature is None:
            return False
        return _verify(public_pem, self.canonical_summary(), self.signature)


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #


def attest_residency(
    *,
    deployment_id: str,
    boundary_config: BoundaryConfig,
    container_spec_summary: ContainerSpecSummary,
    provenance_ref: str,
    now: datetime,
    signing_key: bytes | None = None,
) -> ResidencyAttestation:
    """Assemble a :class:`ResidencyAttestation` from the boundary + container config.

    The data region and orchestrator locus come from ``boundary_config``; the egress
    posture (default deny/allow + any allowlisted hosts) and runtime/image come from
    ``container_spec_summary``; ``provenance_ref`` anchors it to the append-only
    provenance log. ``now`` is the attestation timestamp.

    If ``signing_key`` (an ed25519 private PEM) is supplied, the attestation is signed
    over its :meth:`~ResidencyAttestation.canonical_summary` and the hex signature is
    attached; otherwise it is returned UNSIGNED.
    """
    attestation = ResidencyAttestation(
        deployment_id=deployment_id,
        data_region=boundary_config.data_region,
        orchestrator_locus=boundary_config.orchestrator_locus,
        egress_default=container_spec_summary.network_default,
        egress_allowed_hosts=container_spec_summary.allowed_hosts,
        container_runtime=container_spec_summary.runtime,
        container_image=container_spec_summary.image,
        crossing_statement=boundary_config.crossing_policy,
        provenance_ref=provenance_ref,
        signed_at=now,
        signature=None,
    )
    if signing_key is None:
        return attestation
    signature = _sign(signing_key, attestation.canonical_summary())
    return attestation.model_copy(update={"signature": signature})


def render_attestation(att: ResidencyAttestation) -> str:
    """Render a TPRM / auditor-readable residency + zero-egress attestation.

    Surfaces the region, locus, egress policy, the zero-egress verdict, the container
    runtime/image, the crossing statement, the provenance reference, the signature (or
    a loud UNSIGNED marker), and the standing configuration-only disclaimer.
    """
    lines: list[str] = []
    lines.append("DATA-RESIDENCY & ZERO-EGRESS ATTESTATION")
    lines.append("")
    lines.append(f"Deployment: {att.deployment_id}")
    lines.append(f"Data region: {att.data_region}")
    lines.append(f"Orchestrator locus: {att.orchestrator_locus}")
    lines.append(f"Egress policy: {att.egress_policy}")
    lines.append(f"Zero-egress: {'YES' if att.zero_egress else 'NO'}")
    if att.container_runtime or att.container_image:
        lines.append(
            f"Container: image={att.container_image or 'n/a'}, "
            f"runtime={att.container_runtime or 'n/a'}"
        )
    lines.append("")
    lines.append("What may cross the boundary:")
    lines.append(f"  {att.crossing_statement}")
    lines.append("")
    lines.append(f"Provenance-log reference: {att.provenance_ref}")
    lines.append(f"Attested at: {att.signed_at.isoformat()}")
    if att.is_signed:
        lines.append(f"Signature (ed25519): {att.signature}")
    else:
        lines.append("Signature: UNSIGNED (no signing key supplied).")
    lines.append("")
    lines.append(_CONFIG_DISCLAIMER)

    return "\n".join(lines) + "\n"
