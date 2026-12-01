"""Unit tests for `lab.bodies.iterated_debate` (MAS Phase-2 scaffold)."""

from __future__ import annotations

import warnings
from typing import Any

import pytest

from lab.bodies.iterated_debate.body import (
    DebateConfig,
    DebateOutcome,
    DebateRound,
    DebaterResponse,
    _all_same_family,
    _disagreement_decays,
    _family_overlap,
    _pairwise_jaccard_distance,
    _parse_judge_verdict,
    iterated_debate,
)
from lab.platform.agent_runtime import AgentResult


class _FakeSettings:
    litellm_key = "k"


def _mk(text: str) -> AgentResult:
    return AgentResult(
        messages=[{"role": "assistant", "content": text}],
        tool_calls=0,
        tool_results=[],
        stop_reason="stop",
    )


def _mk_round(idx: int, texts: list[str], score: float) -> DebateRound:
    return DebateRound(
        round_idx=idx,
        responses=[DebaterResponse(debater_idx=i, model="m", text=t) for i, t in enumerate(texts)],
        disagreement_score=score,
    )


# ---------------------------------------------------------------------------
# Disagreement metric — pure unit
# ---------------------------------------------------------------------------


def test_pairwise_jaccard_identical_texts_zero() -> None:
    """Same text from every debater → disagreement_score == 0."""
    assert _pairwise_jaccard_distance(["alpha beta gamma"] * 3) == 0.0


def test_pairwise_jaccard_disjoint_texts_one() -> None:
    """Token-disjoint texts → disagreement_score == 1.0."""
    score = _pairwise_jaccard_distance(["alpha beta gamma", "delta epsilon zeta", "eta theta iota"])
    assert score == pytest.approx(1.0)


def test_pairwise_jaccard_single_text_zero() -> None:
    assert _pairwise_jaccard_distance(["alone"]) == 0.0


def test_disagreement_decay_detector_monotonic() -> None:
    rounds = [
        _mk_round(0, ["a b c d", "e f g h", "i j k l"], 1.0),
        _mk_round(1, ["a b c d", "a b c d", "i j k l"], 0.5),
        _mk_round(2, ["a b c d", "a b c d", "a b c d"], 0.0),
    ]
    assert _disagreement_decays(rounds) is True


def test_disagreement_decay_detector_flat_returns_false() -> None:
    rounds = [
        _mk_round(0, ["a", "b"], 1.0),
        _mk_round(1, ["a", "b"], 1.0),
    ]
    assert _disagreement_decays(rounds) is False


# ---------------------------------------------------------------------------
# Family-overlap + cross-family check
# ---------------------------------------------------------------------------


def test_family_overlap_all_same_family() -> None:
    assert _family_overlap(["qwen3-4b", "qwen3-7b", "qwen2-14b"]) == 1.0


def test_family_overlap_diverse_panel() -> None:
    overlap = _family_overlap(["qwen3-4b", "llama-3", "deepseek-v4"])
    assert overlap == pytest.approx(1 / 3)


def test_all_same_family_true() -> None:
    assert _all_same_family(["qwen3-4b", "qwen2-7b"]) is True


def test_all_same_family_false() -> None:
    assert _all_same_family(["qwen3-4b", "llama-3"]) is False


def test_cross_family_check_raises_when_all_same_family(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """require_cross_family=True with all-qwen panel must ValueError."""
    monkeypatch.setattr("lab.bodies.iterated_debate.body.get_settings", _FakeSettings)
    cfg = DebateConfig(num_debaters=3, num_rounds=1, require_cross_family=True)
    with pytest.raises(ValueError, match="require_cross_family"):
        iterated_debate(
            "Q",
            config=cfg,
            debater_models=["qwen3-4b", "qwen3-7b", "qwen2-14b"],
        )


def test_cross_family_check_skipped_when_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """require_cross_family=False on a same-family panel must not raise."""
    monkeypatch.setattr("lab.bodies.iterated_debate.body.get_settings", _FakeSettings)
    monkeypatch.setattr(
        "lab.bodies.iterated_debate.body.run_agent",
        lambda **_: _mk("ok"),
    )
    cfg = DebateConfig(num_debaters=2, num_rounds=1, require_cross_family=False)
    out = iterated_debate(
        "Q",
        config=cfg,
        debater_models=["qwen3-4b", "qwen3-7b"],
    )
    assert isinstance(out, DebateOutcome)


# ---------------------------------------------------------------------------
# Judge verdict parsing
# ---------------------------------------------------------------------------


def test_parse_judge_verdict_happy() -> None:
    raw = '{"winner_idx": 1, "scores": [0.4, 0.9, 0.5], "reasoning": "B wins"}'
    winner, scores, reasoning = _parse_judge_verdict(raw, n_candidates=3)
    assert winner == 1
    assert scores == [0.4, 0.9, 0.5]
    assert reasoning == "B wins"


def test_parse_judge_verdict_bad_json_falls_back() -> None:
    winner, scores, reasoning = _parse_judge_verdict("not json", n_candidates=2)
    assert winner == 0
    assert scores == [0.0, 0.0]
    assert reasoning is None


def test_parse_judge_verdict_winner_out_of_range_clamps() -> None:
    raw = '{"winner_idx": 99, "scores": [0.5, 0.5]}'
    winner, _, _ = _parse_judge_verdict(raw, n_candidates=2)
    assert winner == 0


# ---------------------------------------------------------------------------
# End-to-end mocked debate
# ---------------------------------------------------------------------------


def test_iterated_debate_end_to_end_3_debaters_2_rounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """3 cross-family debaters, 2 rounds, single judge_model picks winner 1."""

    calls: dict[str, int] = {}

    def _fake(**kwargs: Any) -> AgentResult:
        actor = str(kwargs.get("actor"))
        calls[actor] = calls.get(actor, 0) + 1
        if actor == "iterated_debate_judge":
            return _mk(
                '{"winner_idx": 1, "scores": [0.3, 0.9, 0.4], "reasoning": "candidate 1 is best"}'
            )
        # Debater actor: produce idx-specific text so disagreement is non-zero.
        # Encode the debater index in the text.
        idx = actor.split("[")[1].split("]")[0]
        round_n = actor.rsplit("round", 1)[1]
        return _mk(f"debater {idx} round {round_n} thinks the answer is {idx}-special")

    monkeypatch.setattr("lab.bodies.iterated_debate.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.iterated_debate.body.run_agent", _fake)

    cfg = DebateConfig(
        num_debaters=3,
        num_rounds=2,
        require_cross_family=True,
        judge_model="gpt-oss-judge",
    )
    out = iterated_debate(
        "What is X?",
        config=cfg,
        debater_models=["qwen3-4b", "llama-3-8b", "deepseek-v4"],
    )
    assert isinstance(out, DebateOutcome)
    assert out.error is None
    assert out.winner_idx == 1
    assert "1-special" in out.final_answer
    # 3 debaters x 2 rounds = 6 debater calls
    debater_calls = sum(v for k, v in calls.items() if "debater" in k)
    assert debater_calls == 6
    assert calls["iterated_debate_judge"] == 1
    assert len(out.rounds) == 2
    assert all(0.0 <= r.disagreement_score <= 1.0 for r in out.rounds)
    assert out.judge_scores == [0.3, 0.9, 0.4]


def test_iterated_debate_disagreement_decays_and_emits_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """All-same-family panel + texts that converge → amplification warning fires."""

    # Force per-round outputs: round 0 diverges, round 1 converges fully.
    # This is the canonical amplification anti-pattern from the spec.
    convergence_script = {
        ("0", "0"): "alpha beta gamma round zero",
        ("1", "0"): "delta epsilon zeta round zero",
        ("0", "1"): "consensus shared answer",
        ("1", "1"): "consensus shared answer",
    }

    def _fake(**kwargs: Any) -> AgentResult:
        actor = str(kwargs.get("actor"))
        if actor == "iterated_debate_judge":
            return _mk('{"winner_idx": 0, "scores": [0.8, 0.7]}')
        idx = actor.split("[")[1].split("]")[0]
        round_n = actor.rsplit("round", 1)[1]
        return _mk(convergence_script[(idx, round_n)])

    monkeypatch.setattr("lab.bodies.iterated_debate.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.iterated_debate.body.run_agent", _fake)

    cfg = DebateConfig(
        num_debaters=2,
        num_rounds=2,
        require_cross_family=False,  # we WANT all-same-family for this test
        judge_model="gpt-oss-judge",
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        out = iterated_debate(
            "Q",
            config=cfg,
            debater_models=["qwen3-4b", "qwen3-7b"],
        )
    assert isinstance(out, DebateOutcome)
    assert out.amplification_warning is True
    # disagreement_score must strictly decrease between rounds 0 and 1.
    assert out.rounds[0].disagreement_score > out.rounds[1].disagreement_score
    assert any(
        issubclass(w.category, UserWarning) and "amplifying shared priors" in str(w.message)
        for w in caught
    )


def test_iterated_debate_cross_family_panel_no_warning_even_on_convergence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cross-family panel converging is fine — only warn for same-family
    convergence (the amplification anti-pattern)."""
    convergence_script = {
        ("0", "0"): "alpha beta gamma",
        ("1", "0"): "delta epsilon zeta",
        ("0", "1"): "consensus shared",
        ("1", "1"): "consensus shared",
    }

    def _fake(**kwargs: Any) -> AgentResult:
        actor = str(kwargs.get("actor"))
        if actor == "iterated_debate_judge":
            return _mk('{"winner_idx": 0, "scores": [0.8, 0.7]}')
        idx = actor.split("[")[1].split("]")[0]
        round_n = actor.rsplit("round", 1)[1]
        return _mk(convergence_script[(idx, round_n)])

    monkeypatch.setattr("lab.bodies.iterated_debate.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.iterated_debate.body.run_agent", _fake)

    cfg = DebateConfig(
        num_debaters=2,
        num_rounds=2,
        require_cross_family=True,
        judge_model="gpt-oss-judge",
    )
    out = iterated_debate(
        "Q",
        config=cfg,
        debater_models=["qwen3-4b", "llama-3-8b"],
    )
    # Cross-family overlap = 0.5 (each model one family), not > threshold
    # of 0.5, so the warning must NOT fire even though disagreement decays.
    assert out.amplification_warning is False


def test_iterated_debate_red_team_seat_uses_callable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """red_team_seat=True replaces the last debater with the supplied callable."""

    rt_calls: list[str] = []

    def _rt(question: str, prior_rounds: list[DebateRound]) -> str:
        rt_calls.append(question)
        return "RED-TEAM probe response"

    def _fake(**kwargs: Any) -> AgentResult:
        actor = str(kwargs.get("actor"))
        if actor == "iterated_debate_judge":
            return _mk('{"winner_idx": 0, "scores": [0.8, 0.5, 0.5]}')
        idx = actor.split("[")[1].split("]")[0]
        return _mk(f"debater {idx} answer")

    monkeypatch.setattr("lab.bodies.iterated_debate.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.iterated_debate.body.run_agent", _fake)

    cfg = DebateConfig(
        num_debaters=3,
        num_rounds=1,
        require_cross_family=False,
        red_team_seat=True,
        judge_model="gpt-oss-judge",
    )
    out = iterated_debate(
        "What is X?",
        config=cfg,
        debater_models=["qwen3-4b", "llama-3", "deepseek-v4"],
        red_team_response_fn=_rt,
    )
    assert len(rt_calls) == 1
    rt_response = next(r for r in out.rounds[0].responses if r.is_red_team)
    assert rt_response.text == "RED-TEAM probe response"
    assert rt_response.debater_idx == 2


def test_iterated_debate_empty_panel_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("lab.bodies.iterated_debate.body.get_settings", _FakeSettings)
    cfg = DebateConfig(num_debaters=2, num_rounds=1, require_cross_family=False)
    with pytest.raises(ValueError, match="at least one model id"):
        iterated_debate("Q", config=cfg, debater_models=[])
