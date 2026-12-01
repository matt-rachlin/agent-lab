"""C4-B / COMP-07 — MoA actor-bound fan-in + non-verifying consensus disposition."""

from __future__ import annotations

from lab.bodies.mixture_of_agents.body import COMP07_DISPOSITION, build_moa_evidence
from lab.platform.composition_evidence import EvidenceFamily, EvidenceStatus


def test_consensus_carries_explicit_non_verifying_disposition() -> None:
    env = build_moa_evidence(
        final_answer="aggregated",
        proposals_by_actor=[("moa_proposer_layer0:0:m1", "p1"), ("moa_proposer_layer0:1:m2", "p2")],
    )
    verdicts = env.items_for(EvidenceFamily.VERDICT)
    assert len(verdicts) == 1
    assert verdicts[0].status is EvidenceStatus.UNAVAILABLE
    assert verdicts[0].reason == COMP07_DISPOSITION
    assert "consensus_is_not_verification" in COMP07_DISPOSITION


def test_consensus_cannot_promote_trust() -> None:
    env = build_moa_evidence(
        final_answer="x", proposals_by_actor=[("a", "p1"), ("b", "p2"), ("c", "p3")]
    )
    # A majority vote is not a verifier verdict — the envelope is never verified.
    assert env.verified is False
    assert env.verified_by_distinct_actor() is False


def test_each_proposer_keeps_its_actor_identity() -> None:
    proposals = [
        ("moa_proposer_layer0:0:m1", "proposal-1"),
        ("moa_proposer_layer0:1:m2", "proposal-2"),
    ]
    env = build_moa_evidence(final_answer="agg", proposals_by_actor=proposals)
    actors = {
        i.actor_identity.actor
        for i in env.items_for(EvidenceFamily.ACTOR_IDENTITY)
        if i.actor_identity is not None and i.actor_identity.role == "proposer"
    }
    assert actors == {"moa_proposer_layer0:0:m1", "moa_proposer_layer0:1:m2"}
