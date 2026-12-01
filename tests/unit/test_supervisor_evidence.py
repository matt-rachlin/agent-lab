"""C4-A / COMP-06 — supervisor fan-in evidence preservation + honest final verdict.

Exercises the real ``build_supervisor_evidence`` code path with fake
envelope-returning specialists (the model calls are the body's separately-tested
path); asserts specialist evidence fans in without actor cross-binding, a legacy
string specialist is retained only as UNAVAILABLE, and the final verdict is
PRESENT only when a real ``final_verifier`` is supplied.
"""

from __future__ import annotations

from lab.bodies.supervisor.body import (
    COMP06_DISPOSITION,
    SubTaskResult,
    build_supervisor_evidence,
)
from lab.platform.composition_evidence import (
    Envelope,
    EvidenceFamily,
    EvidenceItem,
    EvidenceStatus,
    SourceSpan,
    VerdictEvidence,
)


def _specialist_env(actor: str, source: str) -> Envelope:
    return Envelope.of(f"{actor}-finding", actor=actor).add(
        EvidenceItem.source(SourceSpan(source_id=source, start=0, end=3), actor=actor)
    )


def test_two_specialist_envelopes_fan_in_without_cross_binding() -> None:
    sub_results = [
        SubTaskResult(
            specialist="research",
            sub_task="t1",
            output="research-finding",
            ok=True,
            evidence=_specialist_env("research", "doc_r"),
        ),
        SubTaskResult(
            specialist="math",
            sub_task="t2",
            output="math-finding",
            ok=True,
            evidence=_specialist_env("math", "doc_m"),
        ),
    ]
    env = build_supervisor_evidence(
        final_answer="unified", sub_results=sub_results, final_verifier=None
    )
    # Each source span stays bound to its own specialist actor (no cross-binding).
    by_actor = {
        (i.source_span.source_id, i.actor)
        for i in env.items_for(EvidenceFamily.SOURCE_SPAN)
        if i.source_span is not None and i.status is EvidenceStatus.PRESENT
    }
    assert by_actor == {("doc_r", "research"), ("doc_m", "math")}


def test_legacy_string_specialist_is_unavailable_not_promoted() -> None:
    sub_results = [
        SubTaskResult(specialist="legacy", sub_task="t", output="bare text", ok=True, evidence=None)
    ]
    env = build_supervisor_evidence(
        final_answer="unified", sub_results=sub_results, final_verifier=None
    )
    span_status = env.family_status(EvidenceFamily.SOURCE_SPAN)
    assert span_status is EvidenceStatus.UNAVAILABLE
    assert env.verified is False


def test_no_final_verifier_means_unverified() -> None:
    env = build_supervisor_evidence(final_answer="unified", sub_results=[], final_verifier=None)
    assert env.family_status(EvidenceFamily.VERDICT) is EvidenceStatus.UNAVAILABLE
    assert env.verified is False


def test_final_verifier_surfaces_a_present_verdict() -> None:
    def verifier(answer: str) -> VerdictEvidence:
        return VerdictEvidence(valid=True, reason="grounded", verifier_actor="grounding_verifier")

    env = build_supervisor_evidence(final_answer="unified", sub_results=[], final_verifier=verifier)
    assert env.family_status(EvidenceFamily.VERDICT) is EvidenceStatus.PRESENT
    assert env.verified is True
    assert env.verified_by_distinct_actor() is True


def test_disposition_marker_present() -> None:
    assert "verifier_wired" in COMP06_DISPOSITION
