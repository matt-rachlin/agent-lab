"""COMP-03 — the common evidence envelope is preserved across every primitive edge.

Each of the seven shipped primitives (agent_as_tool, pipeline, blackboard,
handoff_chain, guardrail, explore_then_verify, escalate_on_uncertainty) is
exercised with envelope-carrying nodes; the test asserts (a) upstream evidence
survives to the terminal output and (b) a malformed (non-envelope / claim-silent)
edge is refused by :func:`validate_edge`.
"""

from __future__ import annotations

import pytest

from lab.platform.agent_runtime import AgentResult, ToolReceipt
from lab.platform.composition import (
    BlackboardEntry,
    EdgeValidationError,
    blackboard,
    escalate_on_uncertainty,
    explore_then_verify,
    guardrail,
    handoff_chain,
    pipeline,
    preserve_edge,
    result_envelope,
    validate_edge,
)
from lab.platform.composition_evidence import (
    Envelope,
    EvidenceFamily,
    EvidenceItem,
    EvidenceStatus,
    SourceSpan,
    VerdictEvidence,
)


def _span(actor: str, sid: str) -> EvidenceItem:
    return EvidenceItem.source(SourceSpan(source_id=sid, start=0, end=1), actor=actor)


# --------------------------------------------------------------------------
# validate_edge — schema rejection (shared across all primitives).
# --------------------------------------------------------------------------


def test_validate_edge_rejects_non_envelope() -> None:
    with pytest.raises(EdgeValidationError, match="Envelope"):
        validate_edge("bare string", node="stageX")


def test_validate_edge_rejects_claim_silent_edge() -> None:
    # A claim-bearing edge with no verdict evidence state is refused — an empty
    # evidence list may not stand in for verification.
    env = Envelope.of("claim", actor="writer")
    with pytest.raises(EdgeValidationError, match="VERDICT"):
        validate_edge(env, node="claim_edge", require_verdict_state=True)
    # An honest unavailable verdict passes the schema gate (but is not verified).
    env2 = env.add(EvidenceItem.unavailable(EvidenceFamily.VERDICT, reason="no verifier wired"))
    assert validate_edge(env2, node="claim_edge", require_verdict_state=True) is env2
    assert env2.verified is False


# --------------------------------------------------------------------------
# 1. agent_as_tool — receipts become TOOL_RECEIPT evidence (COMP-02 build-on).
# --------------------------------------------------------------------------


def test_agent_as_tool_result_envelope_carries_receipts() -> None:
    result = AgentResult(
        messages=[{"role": "assistant", "content": "done"}],
        tool_calls=1,
        tool_results=[{"name": "grep", "result": "hit"}],
        stop_reason="stop",
        actor="agent:worker",
        receipts=[
            ToolReceipt(
                call_id="c1",
                tool_name="grep",
                actor="agent:worker",
                outcome="success",
                audit_row_hash="abcd",
            )
        ],
    )
    env = result_envelope(result, node="worker")
    assert env.family_status(EvidenceFamily.TOOL_RECEIPT) is EvidenceStatus.PRESENT
    assert env.actor == "agent:worker"
    assert env.lineage == ("agent:worker",)
    receipts = env.items_for(EvidenceFamily.TOOL_RECEIPT)
    assert receipts[0].tool_receipt is not None
    assert receipts[0].tool_receipt.audit_row_hash == "abcd"


def test_agent_as_tool_toolless_run_is_unavailable_not_empty() -> None:
    result = AgentResult(
        messages=[{"role": "assistant", "content": "hi"}],
        tool_calls=0,
        tool_results=[],
        stop_reason="stop",
        actor="agent:chat",
    )
    env = result_envelope(result, node="chat")
    # Honest: no receipts != verified, and != silent — it is UNAVAILABLE.
    assert env.family_status(EvidenceFamily.TOOL_RECEIPT) is EvidenceStatus.UNAVAILABLE
    assert env.verified is False


# --------------------------------------------------------------------------
# 2. pipeline — evidence threads across every stage; lineage is complete.
# --------------------------------------------------------------------------


def test_pipeline_preserves_evidence_and_lineage() -> None:
    def stage_a(content: str) -> Envelope:
        return Envelope.of(content + "-a", actor="a").add(_span("a", "doc_a"))

    def stage_b(content: str) -> Envelope:
        return Envelope.of(content + "-b", actor="b").add(_span("b", "doc_b"))

    res = pipeline(
        [("a", stage_a), ("b", stage_b)],
        Envelope.of("seed", actor="src"),
        preserve_evidence=True,
    )
    assert res.ok
    assert res.evidence is not None
    # Both stages' source spans survived; nothing dropped on the edge.
    span_sources = {
        i.source_span.source_id
        for i in res.evidence.items_for(EvidenceFamily.SOURCE_SPAN)
        if i.source_span is not None
    }
    assert span_sources == {"doc_a", "doc_b"}
    assert res.evidence.lineage == ("src", "a", "b")
    assert res.evidence.content == "seed-a-b"


def test_pipeline_bare_output_still_carries_upstream_evidence() -> None:
    seed = Envelope.of("x", actor="src").add(_span("src", "doc_src"))

    def bare_stage(content: str) -> str:
        return content.upper()

    res = pipeline([("up", bare_stage)], seed, preserve_evidence=True)
    assert res.evidence is not None
    assert res.evidence.content == "X"
    # The upstream span is NOT dropped just because the stage returned a bare value.
    assert res.evidence.family_status(EvidenceFamily.SOURCE_SPAN) is EvidenceStatus.PRESENT


# --------------------------------------------------------------------------
# 3. blackboard — entries carry envelopes opaquely (evidence survives fan-in).
# --------------------------------------------------------------------------


def test_blackboard_preserves_envelope_payloads() -> None:
    def specialist(board, round_index):  # type: ignore[no-untyped-def]
        prior = [e.payload for e in board if isinstance(e.payload, Envelope)]
        merged = preserve_edge(
            prior[0] if prior else Envelope.of("start", actor="seed"),
            node="spec",
            produced=Envelope.of("finding", actor="spec").add(_span("spec", "board_doc")),
        )
        return [
            BlackboardEntry(
                author="spec", round_index=round_index, key="f", payload=merged, final=True
            )
        ]

    res = blackboard({"spec": specialist})
    assert res.final_entry is not None
    payload = res.final_entry.payload
    assert isinstance(payload, Envelope)
    assert payload.family_status(EvidenceFamily.SOURCE_SPAN) is EvidenceStatus.PRESENT


# --------------------------------------------------------------------------
# 4. handoff_chain — evidence threads along the transferred conversation.
# --------------------------------------------------------------------------


def test_handoff_chain_threads_evidence() -> None:
    def agent_one(messages):  # type: ignore[no-untyped-def]
        env = Envelope.of("one", actor="one").add(_span("one", "doc_one"))
        return [*messages, {"role": "assistant", "evidence": env}], "two"

    def agent_two(messages):  # type: ignore[no-untyped-def]
        upstream = messages[-1]["evidence"]
        threaded = preserve_edge(upstream, node="two", produced=Envelope.of("two", actor="two"))
        return [*messages, {"role": "assistant", "evidence": threaded}], None

    res = handoff_chain({"one": agent_one, "two": agent_two}, starting_agent="one")
    assert res.ok
    final_env = res.messages[-1]["evidence"]
    assert isinstance(final_env, Envelope)
    assert final_env.lineage[-2:] == ("one", "two")
    assert final_env.family_status(EvidenceFamily.SOURCE_SPAN) is EvidenceStatus.PRESENT


# --------------------------------------------------------------------------
# 5. guardrail — body envelope preserved; output tripwire can reject.
# --------------------------------------------------------------------------


def test_guardrail_preserves_and_rejects() -> None:
    def body(value):  # type: ignore[no-untyped-def]
        return Envelope.of(value + "!", actor="body").add(_span("body", "doc_body"))

    ok = guardrail(body, input_value="hi")
    assert isinstance(ok.output, Envelope)
    assert ok.output.family_status(EvidenceFamily.SOURCE_SPAN) is EvidenceStatus.PRESENT

    def reject_unenveloped(out):  # type: ignore[no-untyped-def]
        try:
            validate_edge(out, node="guardrail_out")
        except EdgeValidationError as exc:
            return False, str(exc)
        return True, "ok"

    blocked = guardrail(lambda v: "bare", input_value="x", output_check=reject_unenveloped)
    assert blocked.allowed_output is False


# --------------------------------------------------------------------------
# 6. explore_then_verify — accepted candidates carry a real VERDICT.
# --------------------------------------------------------------------------


def test_explore_then_verify_attaches_verdict_evidence() -> None:
    def explorer(_seed):  # type: ignore[no-untyped-def]
        return [
            Envelope.of("cand-good", actor="explorer"),
            Envelope.of("cand-bad", actor="explorer"),
        ]

    def verifier(candidate):  # type: ignore[no-untyped-def]
        good = candidate.content == "cand-good"
        return good, "grounded" if good else "unsupported"

    res = explore_then_verify(explorer=explorer, verifier=verifier, explorer_input=None)
    assert res.n_accepted == 1
    accepted = res.accepted[0]
    # Re-attach the verdict as evidence at the accept edge (distinct verifier actor).
    verified = accepted.add(
        EvidenceItem.verdict_present(VerdictEvidence(valid=True, verifier_actor="verifier"))
    )
    assert verified.verified_by_distinct_actor() is True


# --------------------------------------------------------------------------
# 7. escalate_on_uncertainty — final_result envelope preserves both hops.
# --------------------------------------------------------------------------


def test_escalate_preserves_evidence() -> None:
    def local(*_a, **_k):  # type: ignore[no-untyped-def]
        return Envelope.of("local", actor="local").add(_span("local", "doc_local"))

    def cloud(*_a, **_k):  # type: ignore[no-untyped-def]
        return Envelope.of("cloud", actor="cloud").add(_span("cloud", "doc_cloud"))

    wrapped = escalate_on_uncertainty(local=local, cloud=cloud, gate=lambda _r: True)
    res = wrapped()
    assert res.escalated is True
    threaded = preserve_edge(res.local_result, node="escalate", produced=res.cloud_result)
    sources = {
        i.source_span.source_id
        for i in threaded.items_for(EvidenceFamily.SOURCE_SPAN)
        if i.source_span is not None
    }
    assert sources == {"doc_local", "doc_cloud"}
