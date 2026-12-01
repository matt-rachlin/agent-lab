"""lab.bodies.research_pipeline — first PRODUCTION multi-agent deployable.

A single-callable that composes :mod:`lab.bodies.synthesizer` (researcher,
NS-3 grounded search + answer) with :mod:`lab.bodies.verifier` (constrained
read-only audit) via :func:`lab.platform.composition.pipeline`. The same
shape EXP-018 validated structurally now becomes a deployable.

Pre-reg: gated on EXP-030 H1 (composition lift over single-agent).
Today it ships as a tier-0 body that runs the local researcher + local
verifier; once EXP-029 names the cloud winner, the body can route
per-stage tier per ADR-026 control 3.

Tier (per ADR-026):
- Body max tier: 1 (allowed; the body's wrappers route cloud when the
  caller passes `tier=1`).
- Per-sub-call: researcher and verifier each pick their model
  independently. Default is local (tier 0) until EXP-029 lands; then
  callers pass cloud `model_litellm_id`s for the cloud-pipeline variant.
- Actor `research_pipeline` is NOT in `PRIVATE_ACTORS`. The body's
  topic surface (questions the user asks) is non-private by default.
"""

from lab.bodies.research_pipeline.pipeline_body import (
    PipelineAnswer,
    answer,
)

__all__ = ["PipelineAnswer", "answer"]
