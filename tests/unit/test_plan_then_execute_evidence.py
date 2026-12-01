"""C4-D / COMP-09 — reasoning_only default vs injected receipt-bearing executor."""

from __future__ import annotations

from lab.bodies.plan_then_execute.body import (
    COMP09_DISPOSITION,
    PlanStep,
    build_plan_evidence,
)
from lab.platform.composition_evidence import (
    Envelope,
    EvidenceFamily,
    EvidenceItem,
    EvidenceStatus,
    ToolReceiptEvidence,
)


def test_reasoning_only_path_cannot_promote() -> None:
    steps = [
        PlanStep(step_id="s1", instruction="do thing", output="prose", ok=True, reasoning_only=True)
    ]
    env = build_plan_evidence(final_answer="answer", steps=steps)
    # Toolless step prose has no execution receipt and cannot be verified.
    assert env.family_status(EvidenceFamily.TOOL_RECEIPT) is EvidenceStatus.UNAVAILABLE
    assert env.family_status(EvidenceFamily.VERDICT) is EvidenceStatus.UNAVAILABLE
    assert env.verified is False


def test_disposition_marker_is_reasoning_only() -> None:
    assert COMP09_DISPOSITION.startswith("reasoning_only")


def test_injected_executor_preserves_receipts_into_synthesis() -> None:
    step_env = Envelope.of("ran ls", actor="containerized_executor").add(
        EvidenceItem.receipt(
            ToolReceiptEvidence(
                call_id="c1",
                tool_name="shell_exec",
                actor="containerized_executor",
                outcome="success",
                audit_row_hash="1234",
            )
        )
    )
    steps = [
        PlanStep(
            step_id="s1",
            instruction="list files",
            output="ran ls",
            ok=True,
            reasoning_only=False,
            evidence=step_env,
        )
    ]
    env = build_plan_evidence(final_answer="done", steps=steps)
    # Real execution receipts survive into the synthesis envelope.
    assert env.family_status(EvidenceFamily.TOOL_RECEIPT) is EvidenceStatus.PRESENT
    receipts = env.items_for(EvidenceFamily.TOOL_RECEIPT)
    assert any(
        i.tool_receipt is not None and i.tool_receipt.audit_row_hash == "1234" for i in receipts
    )


def test_mixed_steps_stay_unverified() -> None:
    step_env = Envelope.of("x", actor="exec").add(
        EvidenceItem.receipt(
            ToolReceiptEvidence(
                call_id="c",
                tool_name="t",
                actor="exec",
                outcome="success",
                audit_row_hash="h",
            )
        )
    )
    steps = [
        PlanStep("s1", "i1", "o1", True, reasoning_only=False, evidence=step_env),
        PlanStep("s2", "i2", "o2", True, reasoning_only=True),
    ]
    env = build_plan_evidence(final_answer="done", steps=steps)
    # One reasoning_only step present → the whole run is not verified execution.
    assert env.family_status(EvidenceFamily.VERDICT) is EvidenceStatus.UNAVAILABLE
    assert env.verified is False
