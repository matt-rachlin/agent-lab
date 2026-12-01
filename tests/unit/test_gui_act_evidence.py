"""C4-F / COMP-11 — GUI proposal boundary + explicit outer post-state adapter."""

from __future__ import annotations

from lab.bodies.gui_act.gui_act import (
    COMP11_DISPOSITION,
    Action,
    attach_observed_post_state,
    proposal_envelope,
)
from lab.platform.composition_evidence import EvidenceFamily, EvidenceStatus, VerdictEvidence


def _click() -> Action:
    return Action(type="click", target_bbox=(10, 20, 30, 40), args={})


def test_proposal_is_actor_bound_with_unavailable_post_state() -> None:
    env = proposal_envelope(_click(), instruction="tap the login button")
    assert env.actor == "gui_act"
    assert env.family_status(EvidenceFamily.POST_ACTION_STATE) is EvidenceStatus.UNAVAILABLE
    # Schema-valid coordinates are NOT a successful real-world action.
    assert env.verified is False
    assert COMP11_DISPOSITION == "unverifiable_at_proposal_boundary"


def test_proposal_only_promotion_is_refused() -> None:
    env = proposal_envelope(_click(), instruction="x")
    assert env.family_status(EvidenceFamily.VERDICT) is EvidenceStatus.UNAVAILABLE
    assert env.verified is False


def test_attaching_observed_state_is_an_explicit_outer_operation() -> None:
    env = proposal_envelope(_click(), instruction="x")
    observed = attach_observed_post_state(
        env, action_id="a1", digest="postimg_hash", detail="login screen dismissed"
    )
    # Post-state now PRESENT, but without a verdict the run is still not verified.
    assert observed.family_status(EvidenceFamily.POST_ACTION_STATE) is EvidenceStatus.PRESENT
    assert observed.verified is False


def test_gold_trajectory_verdict_can_finally_verify() -> None:
    env = proposal_envelope(_click(), instruction="x")
    observed = attach_observed_post_state(
        env,
        action_id="a1",
        digest="postimg_hash",
        verdict=VerdictEvidence(
            valid=True, reason="matches gold trajectory", verifier_actor="gold_matcher"
        ),
    )
    assert observed.family_status(EvidenceFamily.POST_ACTION_STATE) is EvidenceStatus.PRESENT
    assert observed.verified is True
    assert observed.verified_by_distinct_actor() is True
