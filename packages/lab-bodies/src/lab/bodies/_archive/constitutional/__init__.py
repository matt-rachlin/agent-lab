"""lab.bodies.constitutional — adversarial red-team composition.

Three-stage probe + revise: drafter produces an answer; a constitutional
critic agent probes the draft against a list of inviolable principles
(the "constitution") looking for violations; a reviser updates the
draft addressing any flagged violations.

The pattern is canonical in Anthropic's safety stack and the Bai et al.
2022 Constitutional AI paper (arXiv:2212.08073). Two key properties:

1. The **critic agent is adversarial** — its goal is to find principle
   violations, not to assess quality. This biases the critic toward
   surfacing problems, which is the right discipline for safety-
   critical outputs.
2. The **constitution is explicit and passed in** — callers control
   which principles apply. Default constitution covers truthfulness,
   citation discipline, and refusal of disallowed content; callers
   override for domain-specific safety profiles.

Tier per ADR-026 §5: actor ``constitutional`` is not in PRIVATE_ACTORS;
drafter / critic / reviser models are independent. Common deployment
is cheap drafter + tier-1 critic (the critic is where bias-detection
matters most).
"""

from lab.bodies._archive.constitutional.body import (
    ConstitutionalResult,
    PrincipleViolation,
    constitutional_review,
)

__all__ = ["ConstitutionalResult", "PrincipleViolation", "constitutional_review"]
