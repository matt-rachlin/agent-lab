"""Unit tests for ``lab.bodies.logic_lm``.

Covers (per 2026-06-18 agent-build plan Phase 2, symbolic-bdi domain):

1. LLM emits valid SMT-LIB → z3 returns UNSAT → premise audit passes →
   ``trusted=True`` and the verbalizer is called with ``UNSAT``.
2. LLM emits SMT-LIB → solver returns ERROR → ``trusted=False`` and the
   verbalized text reflects the failure.
3. LLM drops a premise → ``premise_capture`` flags it → ``trusted=False``
   even though the solver itself returned a clean verdict.
"""

from __future__ import annotations

from typing import Any

import pytest

from lab.bodies._archive.logic_lm.body import LogicLMResult, logic_lm
from lab.platform.agent_runtime import AgentResult


class _FakeSettings:
    litellm_key = "k"
    litellm_url = "http://localhost:4000"


def _mk(text: str) -> AgentResult:
    return AgentResult(
        messages=[{"role": "assistant", "content": text}],
        tool_calls=0,
        tool_results=[],
        stop_reason="stop",
    )


# ---------------------------------------------------------------------------
# Test 1: happy path — UNSAT + audit passes → trusted=True.
# ---------------------------------------------------------------------------


def test_logic_lm_unsat_with_audit_pass_trusts(monkeypatch: pytest.MonkeyPatch) -> None:
    """LLM emits a valid SMT-LIB encoding, z3 (mocked) says UNSAT, the
    premise-capture audit agrees the round-trip is equivalent → the body
    emits ``trusted=True`` and the verbalizer is told the verdict is
    ``UNSAT``.
    """
    smtlib_payload = "(declare-const x Int)\n(assert (> x 0))\n(assert (< x 0))\n(check-sat)"
    formalize_out = f"BEGIN_SMTLIB\n{smtlib_payload}\nEND_SMTLIB"
    verbalize_out = "The constraints are jointly unsatisfiable: no integer is both > 0 and < 0."

    actors_seen: list[str] = []
    verdicts_seen: list[str] = []

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        actor = str(kwargs.get("actor"))
        actors_seen.append(actor)
        if actor == "logic_lm_formalize":
            return _mk(formalize_out)
        if actor == "logic_lm_verbalize":
            user = str(kwargs.get("user", ""))
            # Snapshot the verdict the verbalizer was asked to render.
            for line in user.splitlines():
                if line.startswith("Solver verdict:"):
                    verdicts_seen.append(line.split(":", 1)[1].strip())
            return _mk(verbalize_out)
        return _mk("")

    def _fake_z3(*, smtlib: str, timeout_sec: int = 10) -> dict[str, Any]:
        assert "declare-const x" in smtlib
        return {
            "sat": False,
            "model": None,
            "status": "unsat",
            "error": None,
            "timed_out": False,
        }

    def _fake_judge(
        *, prompt: str, expected_format: str = "score_reasoning"
    ) -> tuple[float, str | None]:
        return 1.0, (
            '{"equivalent": true, "score": 1.0, '
            '"dropped_premises": [], "reasoning": "round-trip matches"}'
        )

    monkeypatch.setattr("lab.bodies.logic_lm.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.logic_lm.body.run_agent", _fake_run_agent)
    monkeypatch.setattr("lab.bodies.logic_lm.body.z3_solve", _fake_z3)
    # premise_capture itself uses run_agent + a judge; the body shares
    # the same get_settings/run_agent monkeypatches via its own module.
    monkeypatch.setattr("lab.bodies.premise_capture.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.premise_capture.body.run_agent", _fake_run_agent)

    out = logic_lm(
        problem_nl="Is there a positive integer x that is also negative?",
        backend="auto",
        audit=True,
        judge=_fake_judge,
    )

    assert isinstance(out, LogicLMResult)
    assert out.backend == "z3"
    assert out.solver_verdict == "UNSAT"
    assert out.solver_model is None
    assert out.verbalized == verbalize_out
    assert out.trusted is True
    assert out.premise_capture is not None
    assert out.premise_capture.trust_verdict is True
    assert "logic_lm_formalize" in actors_seen
    assert "logic_lm_verbalize" in actors_seen
    assert verdicts_seen == ["UNSAT"]
    assert "declare-const x" in out.formal_encoding


# ---------------------------------------------------------------------------
# Test 2: solver returns ERROR → trusted=False; audit is not load-bearing.
# ---------------------------------------------------------------------------


def test_logic_lm_solver_error_marks_untrusted(monkeypatch: pytest.MonkeyPatch) -> None:
    """The LLM emits SMT-LIB the solver can't parse → ``verdict=ERROR`` →
    ``trusted=False`` regardless of the audit result. The verbalizer is
    still called so the user gets an explanatory paragraph rather than a
    silent failure.
    """
    formalize_out = "BEGIN_SMTLIB\n(this is not valid SMT-LIB)\nEND_SMTLIB"
    verbalize_out = "The solver could not parse the encoding; no verdict is available."

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        if kwargs.get("actor") == "logic_lm_formalize":
            return _mk(formalize_out)
        return _mk(verbalize_out)

    def _fake_z3(*, smtlib: str, timeout_sec: int = 10) -> dict[str, Any]:
        return {
            "sat": None,
            "model": None,
            "status": "error",
            "error": "SMT-LIB parse error: unexpected token",
            "timed_out": False,
        }

    def _fake_judge(
        *, prompt: str, expected_format: str = "score_reasoning"
    ) -> tuple[float, str | None]:
        # Even if the audit "passes" on a garbage encoding, the solver
        # error must dominate.
        return 1.0, '{"equivalent": true, "dropped_premises": []}'

    monkeypatch.setattr("lab.bodies.logic_lm.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.logic_lm.body.run_agent", _fake_run_agent)
    monkeypatch.setattr("lab.bodies.logic_lm.body.z3_solve", _fake_z3)
    monkeypatch.setattr("lab.bodies.premise_capture.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.premise_capture.body.run_agent", _fake_run_agent)

    out = logic_lm(
        problem_nl="Encode something nonsense.",
        backend="z3",
        audit=True,
        judge=_fake_judge,
    )

    assert out.solver_verdict == "ERROR"
    assert out.trusted is False
    assert out.verbalized == verbalize_out


# ---------------------------------------------------------------------------
# Test 3: LLM drops a premise → premise_capture flags it → trusted=False.
# ---------------------------------------------------------------------------


def test_logic_lm_dropped_premise_overrides_clean_solver(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The solver returns a clean SAT verdict, but the encoding dropped
    a premise — the audit catches it and the body refuses to mark the
    result trusted. This is the load-bearing case for the body's reason
    to exist.
    """
    smtlib_payload = "(declare-const x Int)\n(assert (> x 0))\n(check-sat)"
    formalize_out = f"BEGIN_SMTLIB\n{smtlib_payload}\nEND_SMTLIB"
    verbalize_out = "The solver found x = 1; but the audit flagged a missing premise."

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        if kwargs.get("actor") == "logic_lm_formalize":
            return _mk(formalize_out)
        if kwargs.get("actor") == "logic_lm_verbalize":
            return _mk(verbalize_out)
        # premise_capture translator
        return _mk("There exists a positive integer x.")

    def _fake_z3(*, smtlib: str, timeout_sec: int = 10) -> dict[str, Any]:
        return {
            "sat": True,
            "model": {"x": "1"},
            "status": "sat",
            "error": None,
            "timed_out": False,
        }

    def _fake_judge(
        *, prompt: str, expected_format: str = "score_reasoning"
    ) -> tuple[float, str | None]:
        return 0.3, (
            '{"equivalent": false, "score": 0.3, '
            '"dropped_premises": ["x must also be less than 5"], '
            '"reasoning": "upper-bound premise missing from encoding"}'
        )

    monkeypatch.setattr("lab.bodies.logic_lm.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.logic_lm.body.run_agent", _fake_run_agent)
    monkeypatch.setattr("lab.bodies.logic_lm.body.z3_solve", _fake_z3)
    monkeypatch.setattr("lab.bodies.premise_capture.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.premise_capture.body.run_agent", _fake_run_agent)

    out = logic_lm(
        problem_nl="Find a positive integer x that is also less than 5.",
        backend="z3",
        audit=True,
        judge=_fake_judge,
    )

    assert out.solver_verdict == "SAT"
    assert out.solver_model == {"x": "1"}
    assert out.premise_capture is not None
    assert out.premise_capture.trust_verdict is False
    assert out.premise_capture.dropped_premises == ["x must also be less than 5"]
    assert out.trusted is False
    assert out.verbalized == verbalize_out
