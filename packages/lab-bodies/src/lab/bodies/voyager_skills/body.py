"""Voyager-style learned procedural memory — Phase 2 of the 2026-06-18 plan.

Voyager (Wang et al. 2023) maintains a growing library of self-authored
skills. On a new task: retrieve relevant prior skills, compose them via
an LLM into a new skill, execute, and on success add the new skill back
to the library. The well-known failure mode is *skill-library sprawl
without retrieval/curation* — unbounded growth degrades planning. This
body bakes the curation policies in from day one:

* ``success_threshold`` — a skill with success rate below the threshold
  over ``>=3`` attempts is retired.
* ``eviction_age_days`` — stale skills (not retrieved in N days) are
  retired in bulk by reusing
  :func:`lab.platform.memory_store.evict_older_than`.
* dedup — same ``(name, code)`` is collapsed by the memory-store hash;
  ``remember`` returns the existing id.

Storage uses the ADR-030 episodic table under ``role="reflection"`` with
``metadata['type'] == 'voyager_skill'``. We do NOT create a parallel
table — every skill is a memory row.

Success/failure history is stored per-row in ``metadata.tested_on`` and
``metadata.failed_on`` lists. "Evolving" a skill means writing a new
row with bumped ``version`` and the merged history, then retiring the
old row; skills are otherwise immutable. This keeps memory_store's
contract (rows are append-only with soft-delete) intact.

We never execute generated skill code here — ``Skill.code`` is treated
as opaque text (Python source, pseudocode, or DSL). Callers that want
to run the code wire their own sandbox.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from lab.platform.memory_store import (
    EmbedFn,
    EpisodicEntry,
    evict_older_than,
    recall,
    remember,
    retire,
)

logger = logging.getLogger(__name__)

#: Marker stored in ``metadata['type']`` so a future episodic.* sweep can
#: distinguish skills from plain reflections.
SKILL_TYPE = "voyager_skill"

#: Minimum attempts before ``success_threshold`` can retire a skill.
#: Below this, no judgement is made (insufficient data).
MIN_ATTEMPTS_FOR_CURATION = 3


class Skill(BaseModel):
    """A single learned, self-authored skill.

    Fields:

    * ``name`` — short identifier (used for dedup alongside ``code``).
    * ``description`` — natural-language description; this is what the
      retrieval embedding is taken over (``content`` for the episodic row).
    * ``code`` — opaque text the LLM proposed. Python source or pseudocode;
      this body does not execute it.
    * ``tested_on`` — task ids where the skill worked end-to-end.
    * ``failed_on`` — task ids where the skill was attempted and failed.
    * ``version`` — bumped each time :func:`evolve_skill` writes a new row.
    """

    model_config = ConfigDict(frozen=False)

    name: str
    description: str
    code: str
    tested_on: list[str] = Field(default_factory=list)
    failed_on: list[str] = Field(default_factory=list)
    version: int = 1

    def success_rate(self) -> float:
        """Fraction of attempts that succeeded; ``0.0`` when never attempted."""
        attempts = len(self.tested_on) + len(self.failed_on)
        if attempts == 0:
            return 0.0
        return len(self.tested_on) / attempts

    def attempts(self) -> int:
        """Total attempt count (successes + failures)."""
        return len(self.tested_on) + len(self.failed_on)


class VoyagerConfig(BaseModel):
    """Curation knobs for the skill library.

    Defaults are the ones the agent-build plan calls out: cap recall at
    5 skills, retire below 80 % success once we have evidence, evict at
    30 days unused, dedup at cosine 0.9 (reserved for the embedding-dedup
    path memory_store will land in Phase 2).
    """

    max_skills_per_recall: int = 5
    success_threshold: float = 0.8
    eviction_age_days: int = 30
    dedup_threshold: float = 0.9


class SkillExecutionResult(BaseModel):
    """What :func:`voyager_step` returns to its caller.

    The body itself does NOT run ``proposed.code``. ``proposed`` is the
    LLM's output; ``recalled`` is the prior context the LLM was given;
    ``skill_id`` is the memory-store row id where the new skill was
    remembered (or the dedup hit). ``executed`` and ``success`` are
    placeholders for callers that wire their own sandbox runner.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    task: str
    recalled: list[Skill]
    proposed: Skill
    skill_id: int
    executed: bool = False
    success: bool | None = None


# --------------------------------------------------------------------------- #
# Internal helpers — serialise Skill <-> EpisodicEntry
# --------------------------------------------------------------------------- #


def _content_for(skill: Skill) -> str:
    """The text the embedder sees + dedup hash is taken over.

    Includes the description (so recall by task description works) plus
    the skill name (so two skills with identical names but different
    descriptions don't accidentally collide on embedding-dedup).
    """
    return f"{skill.name}: {skill.description}"


def _to_metadata(skill: Skill) -> dict[str, Any]:
    return {
        "type": SKILL_TYPE,
        "name": skill.name,
        "code": skill.code,
        "tested_on": list(skill.tested_on),
        "failed_on": list(skill.failed_on),
        "version": skill.version,
    }


def _from_entry(entry: EpisodicEntry) -> Skill | None:
    """Decode a memory_store row back into a :class:`Skill`.

    Returns ``None`` when the row isn't actually a skill (so callers that
    accidentally recall plain reflections silently skip them).
    """
    meta = entry.metadata or {}
    if meta.get("type") != SKILL_TYPE:
        return None
    desc = entry.content
    # The episodic row stores ``"<name>: <description>"``; strip the name
    # prefix back off if it's there so callers see the original description.
    name = str(meta.get("name", ""))
    if name and desc.startswith(f"{name}: "):
        desc = desc[len(name) + 2 :]
    return Skill(
        name=name,
        description=desc,
        code=str(meta.get("code", "")),
        tested_on=list(meta.get("tested_on", [])),
        failed_on=list(meta.get("failed_on", [])),
        version=int(meta.get("version", 1)),
    )


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #


def remember_skill(
    skill: Skill,
    *,
    agent: str,
    embed_fn: EmbedFn | None = None,
) -> int:
    """Persist ``skill`` to the episodic store and return its row id.

    Dedup: memory_store's content-hash dedup collapses an identical
    ``(name, description)`` for the same ``agent`` and role; the existing
    row id is returned and no new row is written. Two skills with the
    same name but different descriptions are stored as distinct rows.
    """
    entry = EpisodicEntry(
        agent=agent,
        role="reflection",
        content=_content_for(skill),
        metadata=_to_metadata(skill),
    )
    return remember(entry, embed_fn=embed_fn)


def recall_skills(
    task: str,
    *,
    agent: str,
    k: int = 5,
    embed_fn: EmbedFn | None = None,
) -> list[Skill]:
    """Return up to ``k`` skills most relevant to ``task``.

    Filters memory_store's ``reflection`` recall to only those rows
    tagged ``metadata.type == 'voyager_skill'``. The episodic store does
    similarity ranking (vector or text-LIKE soft-degrade); we just
    decode + filter the result.
    """
    entries = recall(
        agent,
        task,
        k=k,
        embed_fn=embed_fn,
        role_filter="reflection",
    )
    out: list[Skill] = []
    for entry in entries:
        skill = _from_entry(entry)
        if skill is not None:
            out.append(skill)
    return out


def _find_skill_row(
    skill_id: int,
    *,
    agent: str,
    embed_fn: EmbedFn | None = None,
) -> tuple[EpisodicEntry, Skill] | None:
    """Locate a skill row by ``episodic_id`` via a wide recall.

    memory_store doesn't expose a get-by-id helper; we cast a wide net
    (k=1000) and scan. Sufficient for the curation paths
    (:func:`evolve_skill`) where the caller already knows the id.
    """
    entries = recall(
        agent,
        "",
        k=1000,
        embed_fn=embed_fn,
        role_filter="reflection",
    )
    for entry in entries:
        if entry.episodic_id != skill_id:
            continue
        decoded = _from_entry(entry)
        if decoded is None:
            return None
        return entry, decoded
    return None


def evolve_skill(
    skill_id: int,
    *,
    success: bool,
    task_id: str,
    agent: str,
    config: VoyagerConfig | None = None,
    embed_fn: EmbedFn | None = None,
) -> Skill:
    """Record a success/failure for ``skill_id`` and write a new version.

    Behaviour:

    1. Locate the row, decode the :class:`Skill`, append ``task_id`` to
       the appropriate history bucket, bump ``version`` by 1.
    2. Retire the old row (soft-delete via memory_store).
    3. If the updated skill is below ``config.success_threshold`` and
       has at least :data:`MIN_ATTEMPTS_FOR_CURATION` attempts, return
       it without writing a new row — the skill is effectively retired.
    4. Otherwise write a new row for the bumped skill and return it.

    The returned Skill always reflects the updated counters even when
    no new row is written, so the caller can audit the decision.
    """
    cfg = config or VoyagerConfig()

    found = _find_skill_row(skill_id, agent=agent, embed_fn=embed_fn)
    if found is None:
        raise LookupError(f"voyager_skills: no skill row with id={skill_id}")
    _old_entry, skill = found

    if success:
        skill.tested_on.append(task_id)
    else:
        skill.failed_on.append(task_id)
    skill.version += 1

    retire(skill_id)

    # Curation: enough attempts AND below threshold → leave retired.
    if (
        skill.attempts() >= MIN_ATTEMPTS_FOR_CURATION
        and skill.success_rate() < cfg.success_threshold
    ):
        logger.info(
            "voyager_skills: retiring %r (%d attempts, success_rate=%.2f < %.2f)",
            skill.name,
            skill.attempts(),
            skill.success_rate(),
            cfg.success_threshold,
        )
        return skill

    # Otherwise, write the bumped version so it stays in the library.
    new_id = remember_skill(skill, agent=agent, embed_fn=embed_fn)
    # remember_skill returns the new row's id; we don't surface it on
    # the Skill model (the caller can re-locate by content if needed).
    logger.debug("voyager_skills: evolved %r to v%d (row_id=%d)", skill.name, skill.version, new_id)
    return skill


def evict_stale(*, agent: str, config: VoyagerConfig) -> int:
    """Retire skills not retrieved in ``config.eviction_age_days``.

    Delegates to :func:`lab.platform.memory_store.evict_older_than`.
    Note that this is age-based ("not created in N days"), not
    last-retrieved; memory_store's foundation table doesn't yet track
    per-row access. The semantic substitution is intentional and called
    out in the agent-build plan — refine to access-based eviction when
    memory_store grows a ``last_accessed_at`` column.
    """
    return evict_older_than(agent, config.eviction_age_days)


def voyager_step(
    *,
    task: str,
    agent: str,
    config: VoyagerConfig,
    llm_propose: Callable[[str, list[Skill]], Skill],
    embed_fn: EmbedFn | None = None,
) -> SkillExecutionResult:
    """One Voyager-style ``recall → propose → remember`` cycle.

    1. Recall up to ``config.max_skills_per_recall`` prior skills.
    2. Hand them to ``llm_propose`` along with the task; it returns the
       composed new :class:`Skill`. We never execute that skill's code.
    3. Persist the proposed skill via :func:`remember_skill` (dedup
       collapses identical proposals).
    4. Return a :class:`SkillExecutionResult` describing the round.

    The caller is responsible for actually running the skill code and
    feeding the result back via :func:`evolve_skill`.
    """
    recalled = recall_skills(
        task,
        agent=agent,
        k=config.max_skills_per_recall,
        embed_fn=embed_fn,
    )
    proposed = llm_propose(task, recalled)
    skill_id = remember_skill(proposed, agent=agent, embed_fn=embed_fn)
    return SkillExecutionResult(
        task=task,
        recalled=recalled,
        proposed=proposed,
        skill_id=skill_id,
        executed=False,
        success=None,
    )


__all__ = [
    "MIN_ATTEMPTS_FOR_CURATION",
    "SKILL_TYPE",
    "Skill",
    "SkillExecutionResult",
    "VoyagerConfig",
    "evict_older_than",
    "evict_stale",
    "evolve_skill",
    "recall_skills",
    "remember_skill",
    "voyager_step",
]
