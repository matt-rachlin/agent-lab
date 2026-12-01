"""lab.bodies.voyager_skills — learned procedural memory.

Voyager-style self-authored skill library (Wang et al. 2023) backed by
the ADR-030 episodic memory store. Built-in curation closes the
well-known *skill-library sprawl without curation* failure mode:

* success-rate threshold retires unreliable skills after enough
  attempts,
* stale eviction prunes skills the agent stops retrieving, and
* memory_store's content-hash dedup folds identical re-proposals.

See :mod:`lab.bodies.voyager_skills.body` for the full surface.
"""

from lab.bodies.voyager_skills.body import (
    MIN_ATTEMPTS_FOR_CURATION,
    SKILL_TYPE,
    Skill,
    SkillExecutionResult,
    VoyagerConfig,
    evict_stale,
    evolve_skill,
    recall_skills,
    remember_skill,
    voyager_step,
)

__all__ = [
    "MIN_ATTEMPTS_FOR_CURATION",
    "SKILL_TYPE",
    "Skill",
    "SkillExecutionResult",
    "VoyagerConfig",
    "evict_stale",
    "evolve_skill",
    "recall_skills",
    "remember_skill",
    "voyager_step",
]
