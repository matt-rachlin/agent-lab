"""lab.bodies.blackboard_researcher — first production use of `blackboard()`.

Reference body for the blackboard composition primitive
(`lab.platform.composition.blackboard`, added 2026-06-17). Demonstrates
the pattern from Salemi et al. ICLR'26 (openreview egTQgf89Lm), which
reported 13-57% relative end-to-end gains over master-slave MAS on
KramaBench / DS-Bench / DA-Code.

Three specialists run on a shared board for up to N rounds:

- ``investigator`` — proposes additional sub-questions / candidate
  sources to investigate, reading what's already been posted.
- ``synthesizer`` — produces an interim answer from current board state.
- ``judge`` — when an interim answer is on the board AND it survives
  scrutiny, the judge writes a FINAL entry that terminates the run.

Why blackboard for research:

- Each specialist sees what the others have posted (unlike
  ``research_fanout`` where workers are blind to each other).
- No supervisor LLM is required — the board IS the coordination.
- Cheaper than ``supervisor`` for tasks where decomposition is unclear
  ahead of time (no decomposer pass).

Tier per ADR-026: actor ``blackboard_researcher`` is not in
PRIVATE_ACTORS. Each specialist takes an independent model id; the
authority union rule (ADR-014 §5) applies — composition's effective
tier is the max across specialists.

Actor names for spend accounting:
``blackboard_investigator``, ``blackboard_synthesizer``,
``blackboard_judge``.
"""

from lab.bodies.blackboard_researcher.body import (
    BlackboardAnswer,
    blackboard_research,
)

__all__ = ["BlackboardAnswer", "blackboard_research"]
