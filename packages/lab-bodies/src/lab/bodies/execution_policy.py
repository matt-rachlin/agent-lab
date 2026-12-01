"""Derive per-body execution policy from the verification registry (Codex EXPANSIONS).

The registry (:data:`lab.bodies._verification_registry.BODY_VERIFICATION`)
centralizes each body's verification *posture* but stops there. This module turns
that posture into the concrete execution-wrapper policy a runtime needs, so those
rules live in ONE place instead of being re-derived (and drifting) at each call
site:

* **claim envelope** — the metadata a body stamps onto every claim it emits
  (name, posture, whether a verifier stage must run, the trust ceiling);
* **verifier-stage insertion** — whether the composition harness must insert a
  verifier stage by default (REQUIRED) or leave it caller-elected (OPTIONAL);
* **trust eligibility** — the maximum ADR-008 ``result_trust`` this body can
  reach. Bodies declared ``NONE`` cannot reach ``verified`` (they emit probes /
  scaffolding, not claims), so their ceiling is ``validity_passed``.

Pure, dependency-light, no I/O — safe to import anywhere and to codegen from.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from lab.bodies._verification_registry import BODY_VERIFICATION
from lab.platform.body_metadata import BodyMetadata, BodyVerification

#: ADR-008: a body that emits no claims (posture NONE) can never be certified
#: ``verified``; the best it can ground is ``validity_passed``.
_NONE_TRUST_CEILING = "validity_passed"
_CLAIM_TRUST_CEILING = "verified"


@dataclass(frozen=True)
class ExecutionPolicy:
    """The execution-wrapper policy derived for one body."""

    name: str
    posture: BodyVerification
    #: Harness must insert a verifier stage by default (REQUIRED only).
    requires_verifier_stage: bool
    #: Verification is allowed but caller-elected (OPTIONAL only).
    verification_elective: bool
    #: Maximum ADR-008 result_trust this body can reach.
    max_trust: str
    rationale: str | None = None
    #: Extra kwargs merged into the emitted claim envelope.
    envelope_extra: dict[str, Any] = field(default_factory=dict)

    def claim_envelope(self, **claim_fields: Any) -> dict[str, Any]:
        """Wrap a body's raw claim fields in the metadata envelope derived here."""
        return {
            "body": self.name,
            "verification_posture": self.posture.value,
            "requires_verifier_stage": self.requires_verifier_stage,
            "max_trust": self.max_trust,
            **self.envelope_extra,
            **claim_fields,
        }


def _derive(meta: BodyMetadata) -> ExecutionPolicy:
    posture = meta.verification
    is_none = posture is BodyVerification.NONE
    return ExecutionPolicy(
        name=meta.name,
        posture=posture,
        requires_verifier_stage=posture is BodyVerification.REQUIRED,
        verification_elective=posture is BodyVerification.OPTIONAL,
        max_trust=_NONE_TRUST_CEILING if is_none else _CLAIM_TRUST_CEILING,
        rationale=meta.verification_rationale,
    )


def derive_execution_policy(body_name: str) -> ExecutionPolicy:
    """Execution policy for one body. Raises KeyError if the body is unregistered."""
    return _derive(BODY_VERIFICATION[body_name])


def all_execution_policies() -> dict[str, ExecutionPolicy]:
    """Execution policy for every registered body, keyed by name."""
    return {name: _derive(meta) for name, meta in BODY_VERIFICATION.items()}


__all__ = ["ExecutionPolicy", "all_execution_policies", "derive_execution_policy"]
