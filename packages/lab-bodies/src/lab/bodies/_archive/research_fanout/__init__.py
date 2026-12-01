"""lab.bodies.research_fanout — N parallel researchers + merge + verifier.

EXP-026's design pattern realized as a deployable. Fans out N research
sub-calls in parallel (concurrent.futures), merges their grounded
citations with per-researcher provenance, flags inter-researcher
disagreement, then runs a single verifier audit over the merged set.

Three-stage pipeline:
    [parallel_researchers]  (1 logical stage; N concurrent sub-calls)
        → [merge]            (pure-logic aggregation + disagreement detection)
        → [verifier]         (constrained read-only audit)

Tier per ADR-026:
- researcher_models: list of `model_litellm_id`s, each classified by
  `lab.platform.model_tier`. The body's tier is max(stage tiers).
- verifier_model: classified independently.
- Actor: `research_fanout` (NOT in PRIVATE_ACTORS).

This is the **first fan-out + reduce composition** the lab deploys. It
exercises a topology beyond linear pipelines while staying inside the
ADR-014 §7 "no peer / cyclic" floor.
"""

from lab.bodies._archive.research_fanout.fanout_body import (
    FanoutAnswer,
    fanout_answer,
)

__all__ = ["FanoutAnswer", "fanout_answer"]
