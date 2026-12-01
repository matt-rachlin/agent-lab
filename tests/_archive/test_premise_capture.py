"""Unit tests for ``lab.bodies.premise_capture``.

Covers (per 2026-06-18 agent-build plan Phase 2, symbolic-reasoning):

1. Translator returns a back-translation matching the original → judge
   returns ``equivalent=True`` → ``trust_verdict=True``.
2. Translator drops a premise → judge returns
   ``equivalent=False, dropped_premises=[...]`` → ``trust_verdict=False``.
3. Formal-flavor detection for SMT-LIB / FOL / Lean inputs (incl. the
   auto-fallback when no signal is present).
4. JSON-payload tolerance (fenced code blocks, trailing prose,
   unparseable judge response).
"""

from __future__ import annotations

from typing import Any

import pytest

from lab.bodies._archive.premise_capture.body import (
    PremiseCaptureResult,
    _parse_judge_payload,
    detect_formal_flavor,
    premise_capture,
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


# ---------------------------------------------------------------------------
# Flavor detection
# ---------------------------------------------------------------------------


def test_detect_flavor_smtlib() -> None:
    """SMT-LIB recognised by `(declare-fun ...)` + `(assert ...)`."""
    enc = "(declare-fun x () Int)\n(assert (> x 0))\n(check-sat)"
    assert detect_formal_flavor(enc) == "smtlib"


def test_detect_flavor_smtlib_dominates_fol_glyphs() -> None:
    """An SMT-LIB string with embedded `forall` keyword is still SMT-LIB.

    Flavor ordering puts SMT-LIB first because its syntactic markers
    are the most distinctive — looser FOL glyphs would mis-classify
    SMT-LIB bodies as FOL otherwise.
    """
    enc = "(declare-fun p (Int) Bool)\n(assert (forall ((x Int)) (p x)))"
    assert detect_formal_flavor(enc) == "smtlib"


def test_detect_flavor_fol_unicode() -> None:
    """First-order logic via Unicode quantifier glyphs."""
    enc = "∀x. ∃y. (P(x) ∧ Q(y) → R(x, y))"
    assert detect_formal_flavor(enc) == "fol"


def test_detect_flavor_fol_ascii() -> None:
    """First-order logic via ASCII `forall` / `exists` keywords."""
    enc = "forall x. exists y. P(x) and Q(y)"
    assert detect_formal_flavor(enc) == "fol"


def test_detect_flavor_lean() -> None:
    """Lean 4 theorem header with `:=` body marker."""
    enc = "theorem my_thm (n : Nat) : n + 0 = n := by simp"
    assert detect_formal_flavor(enc) == "lean"


def test_detect_flavor_fallback_to_fol() -> None:
    """Empty or unrecognised input falls back to ``fol`` (loosest prompt)."""
    assert detect_formal_flavor("") == "fol"
    assert detect_formal_flavor("just some prose with no logical markers") == "fol"


# ---------------------------------------------------------------------------
# Judge payload parsing
# ---------------------------------------------------------------------------


def test_parse_judge_payload_happy() -> None:
    raw = '{"equivalent": true, "score": 1.0, "dropped_premises": [], "reasoning": "match"}'
    eq, dropped, reason = _parse_judge_payload(raw)
    assert eq is True
    assert dropped == []
    assert reason == "match"


def test_parse_judge_payload_with_dropped() -> None:
    raw = (
        '{"equivalent": false, "score": 0.3, '
        '"dropped_premises": ["x > 0", "y is even"], '
        '"reasoning": "missing two premises"}'
    )
    eq, dropped, reason = _parse_judge_payload(raw)
    assert eq is False
    assert dropped == ["x > 0", "y is even"]
    assert "missing" in reason


def test_parse_judge_payload_fenced() -> None:
    raw = '```json\n{"equivalent": true, "dropped_premises": []}\n```'
    eq, dropped, _ = _parse_judge_payload(raw)
    assert eq is True
    assert dropped == []


def test_parse_judge_payload_unparseable() -> None:
    eq, dropped, reason = _parse_judge_payload("LGTM nothing structured here")
    assert eq is None
    assert dropped == []
    assert reason  # original text echoed back for audit


# ---------------------------------------------------------------------------
# End-to-end (mocked) body
# ---------------------------------------------------------------------------


def test_premise_capture_equivalent_round_trip(monkeypatch: pytest.MonkeyPatch) -> None:
    """Translator returns a faithful back-translation → judge agrees →
    body trusts the solver.

    Mocks both the translator agent (`run_agent`) and the judge callable
    (passed in via the ``judge`` kwarg) so no LiteLLM round-trips fire.
    """
    seen_actors: list[str] = []

    def _fake(**kwargs: Any) -> AgentResult:
        seen_actors.append(str(kwargs.get("actor")))
        return _mk("Prove that for every positive integer x, x + 0 equals x.")

    def _fake_judge(
        *, prompt: str, expected_format: str = "score_reasoning"
    ) -> tuple[float, str | None]:
        # Same shape make_judge produces: tolerant parser sees JSON in reasoning slot.
        assert "ORIGINAL" in prompt
        assert "ROUND-TRIP" in prompt
        return 1.0, (
            '{"equivalent": true, "score": 1.0, '
            '"dropped_premises": [], "reasoning": "round-trip matches"}'
        )

    monkeypatch.setattr("lab.bodies.premise_capture.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.premise_capture.body.run_agent", _fake)

    out = premise_capture(
        original_nl="Prove that for every positive integer x, x + 0 = x.",
        formal_encoding="theorem add_zero (n : Nat) : n + 0 = n := by simp",
        solver_verdict="PROVED",
        judge=_fake_judge,
    )
    assert isinstance(out, PremiseCaptureResult)
    assert out.flavor == "lean"
    assert out.equivalent is True
    assert out.dropped_premises == []
    assert out.trust_verdict is True
    assert out.solver_verdict == "PROVED"
    assert out.judge_score == 1.0
    assert "premise_capture_translator" in seen_actors


def test_premise_capture_dropped_premise_flagged(monkeypatch: pytest.MonkeyPatch) -> None:
    """Translator returns a back-translation that drops a premise → judge
    flags it → ``trust_verdict=False`` regardless of solver verdict.

    This is the load-bearing case for the
    solver-as-ground-truth-without-audit anti-pattern: the solver says
    UNSAT, but a key constraint was missing from the encoding, so the
    NL/formal pair is not equivalent and the verdict is unsafe.
    """

    def _fake(**kwargs: Any) -> AgentResult:
        # Note: original said "positive integer" — back-translation says just "integer".
        return _mk("For all integers x, there is some y where P(x) and Q(y).")

    judge_payload = (
        '{"equivalent": false, "score": 0.4, '
        '"dropped_premises": ["x must be positive"], '
        '"reasoning": "positivity premise missing"}'
    )

    def _fake_judge(
        *, prompt: str, expected_format: str = "score_reasoning"
    ) -> tuple[float, str | None]:
        return 0.4, judge_payload

    monkeypatch.setattr("lab.bodies.premise_capture.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.premise_capture.body.run_agent", _fake)

    out = premise_capture(
        original_nl=(
            "For every positive integer x, there exists some y such that P(x) and Q(y) both hold."
        ),
        formal_encoding="∀x. ∃y. P(x) ∧ Q(y)",
        solver_verdict="UNSAT",
        judge=_fake_judge,
    )
    assert out.equivalent is False
    assert out.dropped_premises == ["x must be positive"]
    assert out.trust_verdict is False
    assert out.flavor == "fol"
    assert "positivity" in out.reason
    assert out.solver_verdict == "UNSAT"


def test_premise_capture_smtlib_flavor_routed(monkeypatch: pytest.MonkeyPatch) -> None:
    """SMT-LIB input drives the smtlib translator system prompt."""
    captured_systems: list[str] = []

    def _fake(**kwargs: Any) -> AgentResult:
        captured_systems.append(str(kwargs.get("system")))
        return _mk("There is an integer x greater than zero.")

    def _fake_judge(
        *, prompt: str, expected_format: str = "score_reasoning"
    ) -> tuple[float, str | None]:
        return 1.0, '{"equivalent": true, "dropped_premises": []}'

    monkeypatch.setattr("lab.bodies.premise_capture.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.premise_capture.body.run_agent", _fake)

    out = premise_capture(
        original_nl="There is a positive integer.",
        formal_encoding="(declare-fun x () Int)\n(assert (> x 0))\n(check-sat)",
        solver_verdict="SAT",
        judge=_fake_judge,
    )
    assert out.flavor == "smtlib"
    assert any("SMT-LIB" in s for s in captured_systems)


def test_premise_capture_explicit_flavor_overrides_detection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An explicit ``flavor`` kwarg overrides auto-detection."""

    def _fake(**kwargs: Any) -> AgentResult:
        return _mk("translation")

    def _fake_judge(
        *, prompt: str, expected_format: str = "score_reasoning"
    ) -> tuple[float, str | None]:
        return 1.0, '{"equivalent": true, "dropped_premises": []}'

    monkeypatch.setattr("lab.bodies.premise_capture.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.premise_capture.body.run_agent", _fake)

    # Encoding would auto-detect to "fol"; we force "lean".
    out = premise_capture(
        original_nl="x.",
        formal_encoding="∀x. P(x)",
        solver_verdict="VALID",
        judge=_fake_judge,
        flavor="lean",
    )
    assert out.flavor == "lean"


def test_premise_capture_unparseable_judge_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Judge returns text instead of JSON → body fails closed:
    ``trust_verdict=False`` because we can't prove equivalence."""

    def _fake(**kwargs: Any) -> AgentResult:
        return _mk("translation")

    def _fake_judge(
        *, prompt: str, expected_format: str = "score_reasoning"
    ) -> tuple[float, str | None]:
        return 0.5, "looks roughly equivalent to me, ship it"

    monkeypatch.setattr("lab.bodies.premise_capture.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.premise_capture.body.run_agent", _fake)

    out = premise_capture(
        original_nl="x.",
        formal_encoding="∀x. P(x)",
        solver_verdict="VALID",
        judge=_fake_judge,
    )
    assert out.equivalent is False
    assert out.trust_verdict is False
