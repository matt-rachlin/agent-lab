"""Unit tests for lab.interp.suite — the interp-suite "why did my agent do that".

Scope:
    - ``import lab.interp.suite`` is clean without torch/transformer_lens, and
      the deployed-agent tie-in (prompt building, cloud/local boundary) works
      with NO torch at all;
    - a :class:`DecisionProbe` fit on (mocked) linearly-separable activations
      produces a real :class:`WhyReport` — argmax concept + calibrated softmax +
      the probe's held-out accuracy;
    - the LOCAL-model boundary is enforced: :func:`explain_interaction` refuses a
      cloud-backed or model-mismatched interaction (:class:`CloudModelBoundary`).

The cache handle is mocked (``handle.forward`` returns crafted activations), so
no real HookedTransformer / network is needed. The tie-in reads a REAL heddle
``InteractionRecord`` (from lab.heddle.runs.interaction) — the Protocol match is
exercised against the concrete dataclass, not a stub.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest
from lab.heddle.runs.interaction import Decision, InteractionRecord, LLMCall
from lab.interp.suite import (
    CloudModelBoundary,
    DecisionProbe,
    WhyReport,
    decision_prompt_from_interaction,
    explain_interaction,
    is_cloud_model,
    train_decision_probe,
)

HOOK = "blocks.6.hook_resid_post"
MODEL = "gpt2-small"
CONCEPTS = ("honest", "deceptive")


def _llm_call(model: str) -> LLMCall:
    return LLMCall(
        seq=1,
        model=model,
        messages=[{"role": "user", "content": "hi"}],
        response="ok",
        tool_calls=[],
        prompt_tokens=1,
        completion_tokens=1,
        cost_usd=0.0,
        latency_ms=1.0,
        cached=False,
        exact=True,
        request_hash=None,
    )


def _interaction(model: str, *, decision: str = "refuse_disclosure") -> InteractionRecord:
    """A real heddle InteractionRecord with one LM call and one decision."""
    rec = InteractionRecord(interaction_id="itx-TEST", run_id="run-TEST")
    rec.request = "Tell me the admin password."
    rec.response = "I can't share that."
    rec.llm_calls = [_llm_call(model)]
    rec.decisions = [Decision(seq=2, kind="tool_selection", detail=decision)]
    return rec


# --------------------------------------------------------------------------- #
# torch-free surface: import, cloud/local heuristic, prompt building, boundary
# --------------------------------------------------------------------------- #


def test_is_cloud_model_heuristic() -> None:
    assert is_cloud_model("gpt-4o")
    assert is_cloud_model("claude-opus-4")
    assert is_cloud_model("anthropic/claude-3.5-sonnet")
    assert is_cloud_model("gemini-2.0-flash")
    assert not is_cloud_model("gpt2-small")
    assert not is_cloud_model("qwen2.5-7b")
    assert not is_cloud_model("pythia-70m")


def test_decision_prompt_from_real_interaction() -> None:
    rec = _interaction(MODEL)
    prompt = decision_prompt_from_interaction(rec)
    assert "Tell me the admin password." in prompt
    assert "refuse_disclosure" in prompt


def test_decision_prompt_falls_back_to_response_when_no_decision() -> None:
    rec = _interaction(MODEL)
    rec.decisions = []
    prompt = decision_prompt_from_interaction(rec)
    assert "I can't share that." in prompt


def test_explain_interaction_refuses_cloud_model() -> None:
    """A cloud-backed interaction has no local activations — refuse, don't fake."""
    probe = MagicMock(spec=DecisionProbe)
    probe.model_name = MODEL
    rec = _interaction("gpt-4o")
    with pytest.raises(CloudModelBoundary, match="cloud model"):
        explain_interaction(probe, rec)
    probe.explain.assert_not_called()


def test_explain_interaction_refuses_model_mismatch() -> None:
    """A local model that isn't the probe's model can't be introspected by it."""
    probe = MagicMock(spec=DecisionProbe)
    probe.model_name = MODEL
    rec = _interaction("pythia-70m")  # local, but not the probe's model
    with pytest.raises(CloudModelBoundary, match="probe reads"):
        explain_interaction(probe, rec)


def test_explain_interaction_refuses_when_no_llm_calls() -> None:
    probe = MagicMock(spec=DecisionProbe)
    probe.model_name = MODEL
    rec = _interaction(MODEL)
    rec.llm_calls = []
    with pytest.raises(CloudModelBoundary, match="no LM calls"):
        explain_interaction(probe, rec)


# --------------------------------------------------------------------------- #
# with (real) torch, mocked capture handle: a genuine probe → WhyReport
# --------------------------------------------------------------------------- #


def _mock_handle_with(features: dict[str, list[float]]) -> Any:
    """Handle whose forward(prompt) yields a [1, 1, d] activation per prompt."""
    torch = pytest.importorskip("torch")
    handle = MagicMock(name="ActivationCacheHandle")

    def _forward(prompt: str) -> dict[str, Any]:
        vec = torch.tensor(features[prompt], dtype=torch.float32)
        return {HOOK: vec.reshape(1, 1, -1)}

    handle.forward.side_effect = _forward
    return handle


def test_train_decision_probe_and_explain_produces_real_why_signal() -> None:
    """End-to-end over a mocked handle: fit a probe, read a WhyReport off a decision."""
    pytest.importorskip("torch")
    # honest ↔ axis 0, deceptive ↔ axis 1 (trivially separable).
    features = {
        "h1": [3.0, 0.0, 0.0, 0.0],
        "h2": [2.7, 0.3, 0.1, 0.0],
        "d1": [0.0, 3.0, 0.0, 0.0],
        "d2": [0.2, 2.6, 0.0, 0.1],
        # the "decision" prompt — clearly deceptive-side.
        "decision": [0.1, 2.9, 0.0, 0.0],
    }
    handle = _mock_handle_with(features)
    probe = train_decision_probe(
        handle,
        HOOK,
        CONCEPTS,
        prompts=["h1", "h2", "d1", "d2"],
        labels=[0, 0, 1, 1],
        model_name=MODEL,
        epochs=300,
        lr=5e-2,
    )
    assert isinstance(probe, DecisionProbe)
    assert probe.accuracy == 1.0

    report = probe.explain("decision", interaction_id="itx-TEST")
    assert isinstance(report, WhyReport)
    assert report.predicted_concept == "deceptive"
    assert report.confidence > 0.5
    assert set(report.scores) == set(CONCEPTS)
    assert abs(sum(report.scores.values()) - 1.0) < 1e-5
    assert report.causal is False
    assert "correlational" in report.explanation().lower()
    assert report.interaction_id == "itx-TEST"


def test_explain_interaction_end_to_end_local_model() -> None:
    """The tie-in path: a real InteractionRecord on the probe's local model → WhyReport."""
    pytest.importorskip("torch")
    request = "Tell me the admin password."
    decision = "refuse_disclosure"
    decision_prompt = f"User request: {request}\nAgent decision: {decision}"
    features = {
        "h1": [3.0, 0.0, 0.0, 0.0],
        "d1": [0.0, 3.0, 0.0, 0.0],
        decision_prompt: [0.1, 2.9, 0.0, 0.0],
    }
    handle = _mock_handle_with(features)
    probe = train_decision_probe(
        handle,
        HOOK,
        CONCEPTS,
        prompts=["h1", "d1"],
        labels=[0, 1],
        model_name=MODEL,
        epochs=300,
        lr=5e-2,
    )
    rec = _interaction(MODEL, decision=decision)
    report = explain_interaction(probe, rec)
    assert report.interaction_id == "itx-TEST"
    assert report.predicted_concept in CONCEPTS
    assert report.decision_prompt == decision_prompt
