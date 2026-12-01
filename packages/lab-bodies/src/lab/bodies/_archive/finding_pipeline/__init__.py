"""lab.bodies.finding_pipeline — drafter → critic deployable.

Given a completed sweep slug, drafts an F-NNN markdown via
:mod:`lab.bodies.drafter` and then runs it through a deterministic
critic that verifies every numeric claim is grounded in the sweep's
analyze report and that the canonical trust-caveat block is present.

The critic stage is **pure-logic** (no LLM), so the body's tier is the
drafter's tier. Tier-1 drafter (cloud) → tier-1 body; tier-0 drafter
(local) → tier-0 body.

This is the second production multi-agent deployable (after
:mod:`lab.bodies.research_pipeline`) and the first whose stages are
heterogeneous: an LLM-driven drafter followed by a pure-logic critic.
The shape matches the EXP-018 §researcher-→-verifier pattern in spirit
— a generator stage and a constrained-audit stage — applied to a
different task class (F-NNN authoring) than the EXP-018 task class
(research with citations).
"""

from lab.bodies._archive.finding_pipeline.pipeline_body import (
    FindingReview,
    draft_and_review,
)

__all__ = ["FindingReview", "draft_and_review"]
