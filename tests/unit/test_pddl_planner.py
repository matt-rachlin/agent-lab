"""Unit tests for ``lab.bodies.pddl_planner``.

Covers (per 2026-06-18 agent-build plan Phase 2, symbolic-bdi domain):

1. LLM emits a PDDL pair → pddl_solve returns ``plan_found`` → body
   surfaces the plan and the verbalizer is called with the action list.
2. LLM emits a PDDL pair → pddl_solve returns ``unavailable`` (the
   binary is missing) → body soft-degrades, the verbalizer explains the
   failure, plan is None.
3. LLM emits a PDDL pair → pddl_solve returns ``no_plan`` → body
   surfaces status=no_plan, plan=None, the verbalizer is called.
4. The domain/problem extractor handles the marker fallback when the
   LLM forgets the BEGIN_DOMAIN / END_DOMAIN markers.
"""

from __future__ import annotations

from typing import Any

import pytest

from lab.bodies.pddl_planner.body import (
    PDDLPlannerResult,
    _pddl_verifier_backend,
    _split_domain_problem,
    pddl_planner,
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


_DOMAIN = """\
(define (domain blocks)
  (:requirements :strips)
  (:predicates (on ?x ?y) (clear ?x) (ontable ?x) (handempty) (holding ?x))
  (:action pick-up :parameters (?x) :precondition (and (clear ?x) (ontable ?x) (handempty))
    :effect (and (not (ontable ?x)) (not (clear ?x)) (not (handempty)) (holding ?x)))
  (:action stack :parameters (?x ?y) :precondition (and (holding ?x) (clear ?y))
    :effect (and (not (holding ?x)) (not (clear ?y)) (clear ?x) (handempty) (on ?x ?y))))
"""

_PROBLEM = """\
(define (problem blocks-1)
  (:domain blocks)
  (:objects a b)
  (:init (ontable a) (ontable b) (clear a) (clear b) (handempty))
  (:goal (on a b)))
"""

_FORMALIZE_OUT = f"BEGIN_DOMAIN\n{_DOMAIN}\nEND_DOMAIN\nBEGIN_PROBLEM\n{_PROBLEM}\nEND_PROBLEM"


# ---------------------------------------------------------------------------
# Test 1: happy path — plan_found → body surfaces the plan + verbalization.
# ---------------------------------------------------------------------------


def test_pddl_planner_plan_found_surfaces_plan_and_verbalizes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """LLM emits a PDDL pair, planner finds a plan, body emits a
    ``PDDLPlannerResult`` with the action list and the verbalized text.
    The verbalizer must be called with the action list embedded in the
    prompt.
    """
    verbalize_out = "Pick up block A and stack it on block B. The goal is achieved."

    actors_seen: list[str] = []
    verbalize_users: list[str] = []

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        actor = str(kwargs.get("actor"))
        actors_seen.append(actor)
        if actor == "pddl_planner_formalize":
            return _mk(_FORMALIZE_OUT)
        if actor == "pddl_planner_verbalize":
            verbalize_users.append(str(kwargs.get("user", "")))
            return _mk(verbalize_out)
        return _mk("")

    def _fake_solve(*, domain: str, problem: str, timeout_sec: int = 30) -> dict[str, Any]:
        assert "blocks" in domain
        assert "blocks-1" in problem
        return {
            "status": "plan_found",
            "plan": ["pick-up a", "stack a b"],
            "runtime_sec": 0.05,
            "raw_output": "Solution found",
            "reason": None,
        }

    monkeypatch.setattr("lab.bodies.pddl_planner.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.pddl_planner.body.run_agent", _fake_run_agent)
    monkeypatch.setattr("lab.bodies.pddl_planner.body.pddl_solve", _fake_solve)

    out = pddl_planner(
        goal_nl="Stack block A on top of block B.",
        world_state_nl="Blocks A and B are on the table, both clear, hand empty.",
    )

    assert isinstance(out, PDDLPlannerResult)
    assert out.status == "plan_found"
    assert out.plan == ["pick-up a", "stack a b"]
    assert out.verbalized == verbalize_out
    assert "blocks" in out.domain
    assert "blocks-1" in out.problem
    assert "pddl_planner_formalize" in actors_seen
    assert "pddl_planner_verbalize" in actors_seen
    # Verbalizer prompt must include the action list so the LLM can
    # walk through it; otherwise it has no way to verbalize the plan.
    assert verbalize_users, "verbalizer was not called"
    assert "pick-up a" in verbalize_users[0]
    assert "stack a b" in verbalize_users[0]
    assert "Planner status: plan_found" in verbalize_users[0]


# ---------------------------------------------------------------------------
# Test 2: solver unavailable → body soft-degrades, plan=None, verbalizes.
# ---------------------------------------------------------------------------


def test_pddl_planner_unavailable_soft_degrades(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the downward binary is missing the body must still produce a
    ``PDDLPlannerResult`` with ``status="unavailable"`` and a verbalized
    explanation — no exception, no silent failure.
    """
    verbalize_out = "I could not run a planner on this box, so no plan is available."

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        if kwargs.get("actor") == "pddl_planner_formalize":
            return _mk(_FORMALIZE_OUT)
        return _mk(verbalize_out)

    def _fake_solve(*, domain: str, problem: str, timeout_sec: int = 30) -> dict[str, Any]:
        return {
            "status": "unavailable",
            "plan": None,
            "runtime_sec": 0.0,
            "raw_output": "",
            "reason": "downward binary not found",
        }

    monkeypatch.setattr("lab.bodies.pddl_planner.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.pddl_planner.body.run_agent", _fake_run_agent)
    monkeypatch.setattr("lab.bodies.pddl_planner.body.pddl_solve", _fake_solve)

    out = pddl_planner(
        goal_nl="Stack A on B.",
        world_state_nl="A and B on table, clear.",
    )

    assert out.status == "unavailable"
    assert out.plan is None
    assert out.verbalized == verbalize_out


# ---------------------------------------------------------------------------
# Test 3: no_plan — planner proved no solution exists.
# ---------------------------------------------------------------------------


def test_pddl_planner_no_plan_surfaces_status(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the planner proves no plan exists the body surfaces
    ``status="no_plan"`` with ``plan=None`` and still verbalizes.
    """
    verbalize_out = "No plan exists from the given world state to the goal."

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        if kwargs.get("actor") == "pddl_planner_formalize":
            return _mk(_FORMALIZE_OUT)
        return _mk(verbalize_out)

    def _fake_solve(*, domain: str, problem: str, timeout_sec: int = 30) -> dict[str, Any]:
        return {
            "status": "no_plan",
            "plan": None,
            "runtime_sec": 0.01,
            "raw_output": "Search stopped without finding a solution.",
            "reason": "planner proved no solution exists",
        }

    monkeypatch.setattr("lab.bodies.pddl_planner.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.pddl_planner.body.run_agent", _fake_run_agent)
    monkeypatch.setattr("lab.bodies.pddl_planner.body.pddl_solve", _fake_solve)

    out = pddl_planner(
        goal_nl="Achieve impossible goal.",
        world_state_nl="Empty world.",
    )

    assert out.status == "no_plan"
    assert out.plan is None
    assert out.verbalized == verbalize_out


# ---------------------------------------------------------------------------
# Test 4: marker fallback when LLM forgets BEGIN/END markers.
# ---------------------------------------------------------------------------


def test_split_domain_problem_with_markers() -> None:
    raw = (
        "preamble\nBEGIN_DOMAIN\n(define (domain x) ...)\nEND_DOMAIN\n"
        "BEGIN_PROBLEM\n(define (problem p) ...)\nEND_PROBLEM\nepilogue"
    )
    domain, problem = _split_domain_problem(raw)
    assert "(define (domain x)" in domain
    assert "(define (problem p)" in problem


def test_split_domain_problem_fallback_on_missing_markers() -> None:
    """When the LLM forgets the markers, we fall back to splitting on
    bare ``(define`` headers. The first ``(define (domain ...))`` is
    the domain, the next ``(define (problem ...))`` is the problem.
    """
    raw = "(define (domain blocks) (:predicates (on ?x ?y))) (define (problem b1) (:domain blocks))"
    domain, problem = _split_domain_problem(raw)
    assert "(domain blocks)" in domain
    assert "(problem b1)" in problem


def test_split_domain_problem_returns_empty_problem_on_garbage() -> None:
    """Last-ditch path: handing the planner a malformed string is better
    than raising — the planner's parse_error becomes the body's status.
    """
    domain, problem = _split_domain_problem("this is not pddl at all")
    assert domain == "this is not pddl at all"
    assert problem == ""


def test_split_domain_problem_fallback_swaps_when_problem_comes_first() -> None:
    """Marker-less fallback: when the LLM emits the ``(define (problem ...))``
    block BEFORE the ``(define (domain ...))`` block, the extractor must still
    return them in (domain, problem) order — not positionally. The first block
    here contains no ``domain`` substring, so the swap branch fires.
    """
    raw = (
        "(define (problem b1) (:objects a b) (:goal (on a b))) "
        "(define (domain blocks) (:predicates (on ?x ?y)))"
    )
    domain, problem = _split_domain_problem(raw)
    assert "(domain blocks)" in domain
    assert "(problem b1)" in problem
    # Guard against the positional (no-swap) bug: the problem text must NOT
    # leak into the domain slot.
    assert "(problem b1)" not in domain


# ---------------------------------------------------------------------------
# _pddl_verifier_backend — the ADR-014 §5 verifier_stage. The plan_found-match
# and empty-claim paths are pinned in test_body_verifier_wiring.py; the
# DISAGREEMENT path (independent re-run status/plan differs from what the body
# emitted) is the load-bearing safety branch and is pinned here.
# ---------------------------------------------------------------------------


def test_pddl_verifier_backend_rejects_when_rerun_disagrees() -> None:
    """The body claimed a plan, but the independent Fast Downward re-run comes
    back with a DIFFERENT plan (nondeterministic planner / stale encoding).
    The verifier must return ``valid=False`` — a claim it cannot reproduce is
    not verified.
    """

    def _disagreeing_solver(**_: Any) -> dict[str, Any]:
        return {"status": "plan_found", "plan": ["pick-up b", "stack b a"]}

    backend = _pddl_verifier_backend(
        domain="(define (domain blocks))",
        problem="(define (problem b1))",
        expected_status="plan_found",
        expected_plan=["pick-up a", "stack a b"],
        timeout_sec=5,
        solver=_disagreeing_solver,
    )
    verdict = backend("Pick up A and stack on B.", "")
    assert verdict.valid is False
    assert "plan_found" in verdict.reason


def test_pddl_verifier_backend_rejects_non_conclusive_rerun() -> None:
    """A re-run whose status is neither ``plan_found`` nor ``no_plan`` (e.g. a
    ``timeout``) is inconclusive → ``valid=False`` even if it nominally matches
    the emitted status. Only a conclusive, reproduced verdict verifies.
    """

    def _timeout_solver(**_: Any) -> dict[str, Any]:
        return {"status": "timeout", "plan": None}

    backend = _pddl_verifier_backend(
        domain="(define (domain blocks))",
        problem="(define (problem b1))",
        expected_status="timeout",
        expected_plan=None,
        timeout_sec=5,
        solver=_timeout_solver,
    )
    assert backend("some claim", "").valid is False
