"""Unit tests for ``lab.bodies.theorem_prover``.

Covers (per 2026-06-18 agent-build plan Phase 2, symbolic-bdi domain;
ADR-029 ratifies the underlying ``lean_check`` primitive):

1. Mock LLM + mock ``lean_check`` returns ``"accepted"`` on attempt 2 →
   loop returns with ``proved=True`` and 2 attempts recorded.
2. Mock ``lean_check`` always ``"rejected"`` → loop exhausts to
   ``max_tactic_attempts``, ``proved=False``.
3. Mock ``lean_check`` ``"unavailable"`` → immediate exit,
   ``proved=False``, reason set on the attempt.
4. Retrieval stub returns the empty list and emits a warning; the
   result surfaces ``retrieval_premises=[]``.
"""

from __future__ import annotations

import logging
from typing import Any

import pytest

from lab.bodies.theorem_prover.body import (
    ProofAttempt,
    TheoremProverConfig,
    TheoremProverResult,
    _lean_verifier_backend,
    _retrieve_premises,
    theorem_prover,
)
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


_THEOREM = "theorem ex1 : 1 + 1 = 2"


# ---------------------------------------------------------------------------
# Test 1: proved on attempt 2 → proved=True, 2 attempts.
# ---------------------------------------------------------------------------


def test_theorem_prover_succeeds_on_second_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    """First candidate gets rejected, second gets accepted. The loop
    must surface ``proved=True`` with both attempts recorded and the
    accepted proof in ``final_proof``.
    """
    proofs = [":= rfl_wrong", ":= rfl"]
    lean_calls: list[tuple[str, str]] = []

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        return _mk(proofs[len(lean_calls)])

    def _fake_lean_check(*, theorem: str, proof: str, timeout_sec: int = 30) -> dict[str, Any]:
        lean_calls.append((theorem, proof))
        if len(lean_calls) == 1:
            return {
                "verified": False,
                "status": "rejected",
                "output": "type mismatch at `rfl_wrong`",
                "elapsed_ms": 12,
                "reason": None,
            }
        return {
            "verified": True,
            "status": "accepted",
            "output": "",
            "elapsed_ms": 8,
            "reason": None,
        }

    monkeypatch.setattr("lab.bodies.theorem_prover.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.theorem_prover.body.run_agent", _fake_run_agent)
    monkeypatch.setattr("lab.bodies.theorem_prover.body.lean_check", _fake_lean_check)

    out = theorem_prover(theorem_statement=_THEOREM)

    assert isinstance(out, TheoremProverResult)
    assert out.proved is True
    assert out.final_proof == ":= rfl"
    assert len(out.attempts) == 2
    assert out.attempts[0].lean_check_status == "rejected"
    assert out.attempts[1].lean_check_status == "accepted"
    assert out.attempts[0].tactics_tried == [":= rfl_wrong"]
    assert out.attempts[1].tactics_tried == [":= rfl"]
    # Both lean_check calls saw the same theorem statement (loop never
    # mutates the user-supplied theorem text).
    assert lean_calls[0][0] == _THEOREM
    assert lean_calls[1][0] == _THEOREM


# ---------------------------------------------------------------------------
# Test 2: always rejected → exhausts max_tactic_attempts, proved=False.
# ---------------------------------------------------------------------------


def test_theorem_prover_exhausts_when_always_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    """When every candidate is rejected, the loop must run up to
    ``max_tactic_attempts`` and return ``proved=False`` with every
    rejection recorded.
    """

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        return _mk(":= sorry")

    def _fake_lean_check(*, theorem: str, proof: str, timeout_sec: int = 30) -> dict[str, Any]:
        return {
            "verified": False,
            "status": "rejected",
            "output": "unsolved goals",
            "elapsed_ms": 5,
            "reason": None,
        }

    monkeypatch.setattr("lab.bodies.theorem_prover.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.theorem_prover.body.run_agent", _fake_run_agent)
    monkeypatch.setattr("lab.bodies.theorem_prover.body.lean_check", _fake_lean_check)

    cfg = TheoremProverConfig(max_tactic_attempts=3, lean_timeout_sec=10)
    out = theorem_prover(theorem_statement=_THEOREM, config=cfg)

    assert out.proved is False
    assert out.final_proof is None
    assert len(out.attempts) == 3
    assert all(a.lean_check_status == "rejected" for a in out.attempts)
    assert all("unsolved goals" in a.reason for a in out.attempts)


# ---------------------------------------------------------------------------
# Test 3: unavailable → immediate exit, proved=False, reason set.
# ---------------------------------------------------------------------------


def test_theorem_prover_unavailable_short_circuits(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the host has no ``lean`` binary the very first ``lean_check``
    returns ``status="unavailable"``; the loop must exit immediately
    (not waste budget) and surface ``proved=False`` with the soft-
    degrade reason on the attempt.
    """
    lean_calls: list[int] = []

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        return _mk(":= by sorry")

    def _fake_lean_check(*, theorem: str, proof: str, timeout_sec: int = 30) -> dict[str, Any]:
        lean_calls.append(1)
        return {
            "verified": False,
            "status": "unavailable",
            "output": "",
            "elapsed_ms": 0,
            "reason": "lean binary not found",
        }

    monkeypatch.setattr("lab.bodies.theorem_prover.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.theorem_prover.body.run_agent", _fake_run_agent)
    monkeypatch.setattr("lab.bodies.theorem_prover.body.lean_check", _fake_lean_check)

    cfg = TheoremProverConfig(max_tactic_attempts=8)
    out = theorem_prover(theorem_statement=_THEOREM, config=cfg)

    assert out.proved is False
    assert out.final_proof is None
    assert len(out.attempts) == 1, "loop must exit after the first unavailable verdict"
    assert out.attempts[0].lean_check_status == "unavailable"
    assert "lean binary not found" in out.attempts[0].reason
    assert len(lean_calls) == 1


# ---------------------------------------------------------------------------
# Test 4: retrieval stub returns [] and warns; result surfaces empty list.
# ---------------------------------------------------------------------------


def test_retrieve_premises_stub_returns_empty_and_warns(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The Phase 2 retrieval is a stub — it returns the empty list and
    logs a warning so callers know retrieval is no-op. When a Mathlib
    KB is wired this test pins the seam.
    """
    with caplog.at_level(logging.WARNING, logger="lab.bodies.theorem_prover.body"):
        out = _retrieve_premises("theorem ex : 1 + 1 = 2")
    assert out == []
    assert any("stub" in rec.message.lower() for rec in caplog.records), (
        "retrieval stub must warn — callers need to know retrieval is no-op"
    )


def test_theorem_prover_result_surfaces_empty_retrieval_premises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """End-to-end check: with the stub in place,
    ``retrieval_premises`` on the result is the empty list — both
    when ``use_retrieval=True`` (stub runs but returns empty) and
    when ``use_retrieval=False`` (retrieval is skipped entirely).
    """

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        return _mk(":= rfl")

    def _fake_lean_check(*, theorem: str, proof: str, timeout_sec: int = 30) -> dict[str, Any]:
        return {
            "verified": True,
            "status": "accepted",
            "output": "",
            "elapsed_ms": 4,
            "reason": None,
        }

    monkeypatch.setattr("lab.bodies.theorem_prover.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.theorem_prover.body.run_agent", _fake_run_agent)
    monkeypatch.setattr("lab.bodies.theorem_prover.body.lean_check", _fake_lean_check)

    out_with = theorem_prover(
        theorem_statement=_THEOREM,
        config=TheoremProverConfig(use_retrieval=True),
    )
    assert out_with.retrieval_premises == []
    assert out_with.proved is True

    out_without = theorem_prover(
        theorem_statement=_THEOREM,
        config=TheoremProverConfig(use_retrieval=False),
    )
    assert out_without.retrieval_premises == []
    assert out_without.proved is True


# ---------------------------------------------------------------------------
# ProofAttempt model sanity — guards the Phase 2 list[str] surface area.
# ---------------------------------------------------------------------------


def test_proof_attempt_tactics_tried_is_list_of_str() -> None:
    """The Phase 2 API spec pins ``tactics_tried: list[str]``. Future
    LeanDojo-style per-tactic decomposition will populate the list with
    multiple entries; today we use a single-element list. This test
    guards the public surface so callers can rely on it.
    """
    att = ProofAttempt(tactics_tried=[":= rfl"], lean_check_status="accepted")
    assert isinstance(att.tactics_tried, list)
    assert att.tactics_tried == [":= rfl"]
    assert all(isinstance(t, str) for t in att.tactics_tried)


# ---------------------------------------------------------------------------
# proved_status property — no_attempts vs last-attempt status.
# ---------------------------------------------------------------------------


def test_proved_status_is_no_attempts_when_loop_never_ran() -> None:
    """A result with an empty ``attempts`` list reports ``"no_attempts"`` —
    the property must not index into an empty list.
    """
    res = TheoremProverResult(theorem_statement=_THEOREM)
    assert res.attempts == []
    assert res.proved_status == "no_attempts"


def test_proved_status_mirrors_last_attempt() -> None:
    """With attempts present, ``proved_status`` is the LAST attempt's
    ``lean_check_status`` (the terminal verdict the loop stopped on).
    """
    res = TheoremProverResult(
        theorem_statement=_THEOREM,
        attempts=[
            ProofAttempt(tactics_tried=[":= a"], lean_check_status="rejected"),
            ProofAttempt(tactics_tried=[":= b"], lean_check_status="accepted"),
        ],
    )
    assert res.proved_status == "accepted"


# ---------------------------------------------------------------------------
# _lean_verifier_backend — the ADR-014 §5 verifier_stage backend in isolation.
# The empty-proof short-circuit is pinned in test_body_verifier_wiring.py; the
# accepted / rejected paths need lean_check mocked and are pinned here.
# ---------------------------------------------------------------------------


def test_lean_verifier_backend_accepted_is_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the independent re-check accepts the emitted proof, the backend
    returns ``valid=True``.
    """

    def _fake_lean_check(*, theorem: str, proof: str, timeout_sec: int = 30) -> dict[str, Any]:
        return {"status": "accepted", "output": "", "reason": None}

    monkeypatch.setattr("lab.bodies.theorem_prover.body.lean_check", _fake_lean_check)
    backend = _lean_verifier_backend(TheoremProverConfig())
    verdict = backend(_THEOREM, ":= rfl")
    assert verdict.valid is True
    assert "accepted" in verdict.reason


def test_lean_verifier_backend_rejected_is_invalid_with_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A non-accepted re-check status yields ``valid=False`` and surfaces the
    verbatim ``lean_check`` status in the reason (auditable soft-degrade).
    """

    def _fake_lean_check(*, theorem: str, proof: str, timeout_sec: int = 30) -> dict[str, Any]:
        return {"status": "rejected", "output": "unsolved goals", "reason": None}

    monkeypatch.setattr("lab.bodies.theorem_prover.body.lean_check", _fake_lean_check)
    backend = _lean_verifier_backend(TheoremProverConfig())
    verdict = backend(_THEOREM, ":= by simp")
    assert verdict.valid is False
    assert "status=rejected" in verdict.reason


# ---------------------------------------------------------------------------
# The load-bearing invariant (ADR-014 §5): the verifier_stage is authoritative.
# If the search loop believes it proved the theorem but the INDEPENDENT
# verifier re-check disagrees (e.g. a nondeterministic Lean host), the body
# must DEMOTE the result to proved=False / final_proof=None — never emit a
# "proved" claim the verifier rejected.
# ---------------------------------------------------------------------------


def test_verifier_disagreement_demotes_proved_to_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lean_calls: list[str] = []

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        return _mk(":= by simp")

    def _fake_lean_check(*, theorem: str, proof: str, timeout_sec: int = 30) -> dict[str, Any]:
        lean_calls.append(proof)
        # Call 1 = the search loop: the host accepts, loop believes proved=True.
        if len(lean_calls) == 1:
            return {"status": "accepted", "output": "", "reason": None}
        # Call 2 = the independent verifier_stage re-check: it now rejects
        # (nondeterministic host). The verifier is authoritative.
        return {"status": "rejected", "output": "goal not closed", "reason": None}

    monkeypatch.setattr("lab.bodies.theorem_prover.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.theorem_prover.body.run_agent", _fake_run_agent)
    monkeypatch.setattr("lab.bodies.theorem_prover.body.lean_check", _fake_lean_check)

    out = theorem_prover(theorem_statement=_THEOREM)

    # The loop's own attempt still records what it saw ("accepted") — the
    # audit trail is faithful — but the RESULT is demoted by the verifier.
    assert out.attempts[-1].lean_check_status == "accepted"
    assert out.proved is False, "verifier rejection must override the loop's proved claim"
    assert out.final_proof is None, "a demoted result must not surface a proof"
    assert out.verifier_verdict is not None
    assert out.verifier_verdict.valid is False
    # Exactly two lean_check calls: one in-loop, one independent re-check.
    assert len(lean_calls) == 2
