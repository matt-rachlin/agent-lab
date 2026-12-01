"""Body verification metadata (ADR-014 amendment 2026-06-18, Q5 followup).

ADR-014's 2026-06-18 amendment promotes ``verifier_stage`` to required-by-default
for any composition body that emits a claim. Bodies opt out explicitly via a
``verification`` declaration. This module defines the canonical shape; the
per-body declarations live in
:mod:`lab.bodies._verification_registry`.

Metadata-only — runtime gating (refusal to ship a body without a verifier
stage when ``verification == REQUIRED``) is deferred to a follow-up dispatch
per the amendment's "Migration follow-up" note.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field, model_validator


class BodyVerification(StrEnum):
    """ADR-014 amendment 2026-06-18 verification posture for a body.

    - ``REQUIRED``: body emits a claim; ``verifier_stage`` runs by default.
    - ``OPTIONAL``: body may emit a claim but verification is caller-elected
      (e.g. cheap pure-logic routers; ambiguous claim surfaces).
    - ``NONE``: body emits probes/scaffolding, not claims — verification does
      not apply. Per ADR-008, bodies declared ``NONE`` cannot reach
      ``result_trust=verified``; this is the enforcement mechanism.
    """

    REQUIRED = "required"
    OPTIONAL = "optional"
    NONE = "none"


class BodyMetadata(BaseModel):
    """Per-body metadata shape (ADR-014 amendment 2026-06-18).

    ``name`` matches the body's package directory under
    ``packages/lab-bodies/src/lab/bodies/<name>/``. ``verification`` defaults
    to ``REQUIRED`` per the amendment. ``verification_rationale`` is required
    whenever ``verification`` is not ``REQUIRED`` (the amendment's "one-line
    Why" rule).
    """

    name: str = Field(..., description="Body package directory name.")
    verification: BodyVerification = Field(
        default=BodyVerification.REQUIRED,
        description="ADR-014 verification posture for the body.",
    )
    verification_rationale: str | None = Field(
        default=None,
        description="One-line Why for non-REQUIRED postures (amendment §2).",
    )

    @model_validator(mode="after")
    def _rationale_required_when_not_required(self) -> BodyMetadata:
        if self.verification is not BodyVerification.REQUIRED and not (
            self.verification_rationale and self.verification_rationale.strip()
        ):
            msg = (
                f"BodyMetadata({self.name!r}): verification={self.verification.value!r} "
                "requires a non-empty verification_rationale (ADR-014 amendment §2)."
            )
            raise ValueError(msg)
        return self


__all__ = ["BodyMetadata", "BodyVerification"]
