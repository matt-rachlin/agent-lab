"""Unit tests for the ``stats_consultant`` STAGE_REGISTRY entry (Wave 2A).

The stage adapter is a thin wrapper around
:func:`lab.bodies.stats_consultant.body.consult`; these tests focus on the
question-shaping logic (string vs dict input, ``stats_question`` /
``stats_data`` extraction, researcher / verifier output fall-through) and the
shape of the returned dict that downstream stages will consume.

The underlying ``consult()`` is monkeypatched to a fixed
:class:`StatsConsultation`, so no LLM / scipy is invoked.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from lab.bodies.stats_consultant.body import StatsConsultation
from lab.sweep.runner.composition_cell import STAGE_REGISTRY


def _fake_cell(model: str = "qwen2.5-math-7b") -> Any:
    """Build a minimal Cell-like SimpleNamespace for the factory."""
    config = SimpleNamespace(
        extra={
            "stats_max_tool_calls": 4,
            "stage_timeout_sec": 30,
            "stats_mode": "auto",
        },
        scaffold="composition_pipeline",
    )
    return SimpleNamespace(
        run_id="r1",
        experiment_slug="exp-test",
        model_litellm_id=model,
        seed=0,
        config=config,
        task_slug="t1",
        task_payload={"input": ""},
    )


@pytest.fixture
def fake_consult(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Replace ``consult`` with a recorder that returns a fixed result."""
    captured: dict[str, Any] = {}

    def _fake(**kwargs: Any) -> StatsConsultation:
        captured.update(kwargs)
        return StatsConsultation(
            test_used="ttest_rel",
            result={"statistic": -2.4, "p_value": 0.03},
            interpretation="paired t-test marginal at N=8",
            assumptions_checked=["paired"],
            confidence=0.6,
            tool_calls=2,
            stop="stop",
            raw_answer="...",
            mode="prompt",
        )

    monkeypatch.setattr("lab.bodies.stats_consultant.body.consult", _fake)
    return captured


def test_stats_consultant_registered() -> None:
    assert "stats_consultant" in STAGE_REGISTRY


def test_stats_consultant_with_string_input_treats_as_question(
    fake_consult: dict[str, Any],
) -> None:
    stage = STAGE_REGISTRY["stats_consultant"](_fake_cell(), "key")
    out = stage("Is the cap08 vs cap60 difference significant at N=32?")
    assert fake_consult["question"].startswith("Is the cap08 vs cap60")
    assert fake_consult["data"] is None
    assert out["test_used"] == "ttest_rel"
    assert out["confidence"] == 0.6
    assert out["consult_mode"] == "prompt"
    assert out["tool_calls"] == 2
    assert out["interpretation"] == "paired t-test marginal at N=8"
    # answer is mirrored so a downstream verifier sees something to audit.
    assert out["answer"] == out["interpretation"]


def test_stats_consultant_with_stats_question_key(fake_consult: dict[str, Any]) -> None:
    stage = STAGE_REGISTRY["stats_consultant"](_fake_cell(), "key")
    stage(
        {
            "answer": "ignored — explicit question takes precedence",
            "stats_question": "How many seeds for 80% power at effect=0.05?",
        }
    )
    assert fake_consult["question"] == "How many seeds for 80% power at effect=0.05?"


def test_stats_consultant_with_stats_data_threaded(fake_consult: dict[str, Any]) -> None:
    stage = STAGE_REGISTRY["stats_consultant"](_fake_cell(), "key")
    stage(
        {
            "stats_question": "paired diff",
            "stats_data": {"A": [0.1, 0.2, 0.3], "B": [0.15, 0.18, 0.32]},
        }
    )
    assert fake_consult["data"] == {"A": [0.1, 0.2, 0.3], "B": [0.15, 0.18, 0.32]}


def test_stats_consultant_falls_back_to_verified_answer(fake_consult: dict[str, Any]) -> None:
    """Verifier output dict — audit the verified_answer."""
    stage = STAGE_REGISTRY["stats_consultant"](_fake_cell(), "key")
    stage({"verified_answer": "p=0.04 with N=8 means the result is highly significant."})
    assert "Audit any quantitative claim" in fake_consult["question"]
    assert "p=0.04 with N=8" in fake_consult["question"]


def test_stats_consultant_falls_back_to_answer_key(fake_consult: dict[str, Any]) -> None:
    """Researcher output dict — audit the answer."""
    stage = STAGE_REGISTRY["stats_consultant"](_fake_cell(), "key")
    stage({"answer": "We observed mean diff 0.07 across 8 seeds."})
    assert "0.07 across 8 seeds" in fake_consult["question"]


def test_stats_consultant_threads_cell_extras(fake_consult: dict[str, Any]) -> None:
    stage = STAGE_REGISTRY["stats_consultant"](_fake_cell(), "passed-key")
    stage("q")
    assert fake_consult["max_tool_calls"] == 4
    assert fake_consult["timeout"] == 30
    assert fake_consult["mode"] == "auto"
    assert fake_consult["litellm_key"] == "passed-key"
    assert fake_consult["model"] == "qwen2.5-math-7b"


def test_stats_consultant_skips_malformed_stats_data(fake_consult: dict[str, Any]) -> None:
    """Non-numeric entries are dropped; the test still runs the question."""
    stage = STAGE_REGISTRY["stats_consultant"](_fake_cell(), "k")
    stage(
        {
            "stats_question": "q",
            "stats_data": {
                "A": [0.1, 0.2],  # OK
                "B": ["nan", None],  # dropped — not float-coercible
                123: [0.3],  # dropped — non-str key
            },
        }
    )
    assert fake_consult["data"] == {"A": [0.1, 0.2]}
