"""C4-E / COMP-10 — board actor lineage + judge prose never promotes to verified."""

from __future__ import annotations

from lab.bodies.blackboard_researcher.body import (
    COMP10_DISPOSITION,
    build_blackboard_evidence,
)
from lab.platform.composition import BlackboardEntry
from lab.platform.composition_evidence import EvidenceFamily, EvidenceStatus


def _board() -> list[BlackboardEntry]:
    return [
        BlackboardEntry(author="user", round_index=-1, key="question", payload="Q?"),
        BlackboardEntry(
            author="blackboard_investigator",
            round_index=0,
            key="investigator_question",
            payload="sub-q",
        ),
        BlackboardEntry(
            author="blackboard_synthesizer", round_index=0, key="synthesis", payload="interim"
        ),
        BlackboardEntry(
            author="blackboard_judge",
            round_index=1,
            key="final_answer",
            payload="answer",
            final=True,
        ),
    ]


def test_board_entries_preserve_actor_lineage() -> None:
    env = build_blackboard_evidence(final_answer="answer", board=_board())
    actors = {
        i.actor_identity.actor
        for i in env.items_for(EvidenceFamily.ACTOR_IDENTITY)
        if i.actor_identity is not None and i.actor_identity.role == "board"
    }
    assert actors == {
        "user",
        "blackboard_investigator",
        "blackboard_synthesizer",
        "blackboard_judge",
    }


def test_no_tool_investigator_is_unavailable() -> None:
    env = build_blackboard_evidence(final_answer="answer", board=_board())
    assert env.family_status(EvidenceFamily.SOURCE_SPAN) is EvidenceStatus.UNAVAILABLE


def test_judge_final_prose_never_promotes_to_verified() -> None:
    # The board has a judge "final" entry, yet the envelope is NOT verified.
    env = build_blackboard_evidence(final_answer="answer", board=_board())
    assert env.family_status(EvidenceFamily.VERDICT) is EvidenceStatus.UNAVAILABLE
    assert env.verified is False
    assert "no_tool_investigator" in COMP10_DISPOSITION
