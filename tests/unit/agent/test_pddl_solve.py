"""Unit tests for `lab.agent.tools.pddl_solve`.

The soft-degrade contract is tested unconditionally: on a host without
Fast Downward, the tool must return a structured ``unavailable`` result
rather than raise. The 5 classical-planning smoke fixtures run only when
``downward`` / ``fast-downward`` is on PATH — they are the Phase 2
acceptance check for the symbolic-bdi driving domain.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from lab.agent.tools import pddl_solve as pddl_solve_mod

_HAS_DOWNWARD = pddl_solve_mod._downward_available()


# ---------------------------------------------------------------------------
# Smoke fixtures — five short hand-rolled PDDL examples.
# ---------------------------------------------------------------------------


_BLOCKS_DOMAIN = """\
(define (domain blocksworld)
  (:requirements :strips)
  (:predicates (on ?x ?y) (ontable ?x) (clear ?x) (holding ?x) (handempty))
  (:action pick-up
    :parameters (?x)
    :precondition (and (clear ?x) (ontable ?x) (handempty))
    :effect (and (not (ontable ?x)) (not (clear ?x)) (not (handempty)) (holding ?x)))
  (:action put-down
    :parameters (?x)
    :precondition (holding ?x)
    :effect (and (not (holding ?x)) (clear ?x) (handempty) (ontable ?x)))
  (:action stack
    :parameters (?x ?y)
    :precondition (and (holding ?x) (clear ?y))
    :effect (and (not (holding ?x)) (not (clear ?y)) (clear ?x) (handempty) (on ?x ?y)))
  (:action unstack
    :parameters (?x ?y)
    :precondition (and (on ?x ?y) (clear ?x) (handempty))
    :effect (and (holding ?x) (clear ?y) (not (clear ?x)) (not (handempty)) (not (on ?x ?y)))))
"""

_BLOCKS_PROBLEM_AB = """\
(define (problem blocks-ab)
  (:domain blocksworld)
  (:objects a b)
  (:init (ontable a) (ontable b) (clear a) (clear b) (handempty))
  (:goal (and (on a b))))
"""

_BLOCKS_PROBLEM_ABC = """\
(define (problem blocks-abc)
  (:domain blocksworld)
  (:objects a b c)
  (:init (ontable a) (ontable b) (ontable c) (clear a) (clear b) (clear c) (handempty))
  (:goal (and (on a b) (on b c))))
"""

_GRIPPER_DOMAIN = """\
(define (domain gripper)
  (:requirements :strips)
  (:predicates (room ?r) (ball ?b) (gripper ?g) (at-robby ?r) (at ?b ?r) (free ?g) (carry ?b ?g))
  (:action move
    :parameters (?from ?to)
    :precondition (and (room ?from) (room ?to) (at-robby ?from))
    :effect (and (at-robby ?to) (not (at-robby ?from))))
  (:action pick
    :parameters (?obj ?room ?gripper)
    :precondition (and (ball ?obj) (room ?room) (gripper ?gripper) (at ?obj ?room) (at-robby ?room) (free ?gripper))
    :effect (and (carry ?obj ?gripper) (not (at ?obj ?room)) (not (free ?gripper))))
  (:action drop
    :parameters (?obj ?room ?gripper)
    :precondition (and (ball ?obj) (room ?room) (gripper ?gripper) (carry ?obj ?gripper) (at-robby ?room))
    :effect (and (at ?obj ?room) (free ?gripper) (not (carry ?obj ?gripper)))))
"""

_GRIPPER_PROBLEM = """\
(define (problem gripper-1)
  (:domain gripper)
  (:objects rooma roomb ball1 left right)
  (:init (room rooma) (room roomb) (ball ball1) (gripper left) (gripper right)
         (at-robby rooma) (at ball1 rooma) (free left) (free right))
  (:goal (at ball1 roomb)))
"""

_TRIVIAL_DOMAIN = """\
(define (domain trivial)
  (:requirements :strips)
  (:predicates (p) (q))
  (:action toggle
    :parameters ()
    :precondition (p)
    :effect (and (not (p)) (q))))
"""

_TRIVIAL_PROBLEM = """\
(define (problem trivial-1)
  (:domain trivial)
  (:init (p))
  (:goal (q)))
"""

# Unsolvable: ask for `q` but no action can produce `q` from the init.
_UNSOLVABLE_PROBLEM = """\
(define (problem trivial-unsolvable)
  (:domain trivial)
  (:init)
  (:goal (q)))
"""


_SMOKE_FIXTURES: list[dict[str, object]] = [
    {
        "name": "blocks_ab_stack",
        "domain": _BLOCKS_DOMAIN,
        "problem": _BLOCKS_PROBLEM_AB,
        "expect_status": "plan_found",
    },
    {
        "name": "blocks_abc_tower",
        "domain": _BLOCKS_DOMAIN,
        "problem": _BLOCKS_PROBLEM_ABC,
        "expect_status": "plan_found",
    },
    {
        "name": "gripper_one_ball",
        "domain": _GRIPPER_DOMAIN,
        "problem": _GRIPPER_PROBLEM,
        "expect_status": "plan_found",
    },
    {
        "name": "trivial_toggle",
        "domain": _TRIVIAL_DOMAIN,
        "problem": _TRIVIAL_PROBLEM,
        "expect_status": "plan_found",
    },
    {
        "name": "trivial_unsolvable",
        "domain": _TRIVIAL_DOMAIN,
        "problem": _UNSOLVABLE_PROBLEM,
        "expect_status": "no_plan",
    },
]


# ---------------------------------------------------------------------------
# Soft-degrade + input validation — run unconditionally (no downward needed).
# ---------------------------------------------------------------------------


def test_pddl_solve_soft_degrades_when_binary_missing() -> None:
    """Core contract: missing downward returns a structured dict, never raises."""

    with patch.object(pddl_solve_mod.shutil, "which", return_value=None):
        out = pddl_solve_mod.pddl_solve(domain=_TRIVIAL_DOMAIN, problem=_TRIVIAL_PROBLEM)
    assert out["status"] == "unavailable"
    assert out["plan"] is None
    assert out["reason"] == "downward binary not found"
    assert out["raw_output"] == ""
    assert out["runtime_sec"] == 0.0


def test_pddl_solve_rejects_empty_domain() -> None:
    out = pddl_solve_mod.pddl_solve(domain="   ", problem=_TRIVIAL_PROBLEM)
    assert out["status"] == "parse_error"
    assert "domain" in (out["reason"] or "")


def test_pddl_solve_rejects_empty_problem() -> None:
    out = pddl_solve_mod.pddl_solve(domain=_TRIVIAL_DOMAIN, problem="")
    assert out["status"] == "parse_error"
    assert "problem" in (out["reason"] or "")


def test_pddl_solve_rejects_non_string_domain() -> None:
    out = pddl_solve_mod.pddl_solve(
        domain=123,  # type: ignore[arg-type]
        problem=_TRIVIAL_PROBLEM,
    )
    assert out["status"] == "parse_error"
    assert "domain" in (out["reason"] or "")


def test_pddl_solve_rejects_oversized_timeout() -> None:
    out = pddl_solve_mod.pddl_solve(
        domain=_TRIVIAL_DOMAIN,
        problem=_TRIVIAL_PROBLEM,
        timeout_sec=99999,
    )
    assert out["status"] == "parse_error"
    assert "timeout_sec" in (out["reason"] or "")


@pytest.mark.parametrize("bad", [0, -1, -30])
def test_pddl_solve_rejects_non_positive_timeout(bad: int) -> None:
    out = pddl_solve_mod.pddl_solve(
        domain=_TRIVIAL_DOMAIN,
        problem=_TRIVIAL_PROBLEM,
        timeout_sec=bad,
    )
    assert out["status"] == "parse_error"
    assert "timeout_sec" in (out["reason"] or "")


def test_pddl_solve_rejects_non_integer_timeout() -> None:
    out = pddl_solve_mod.pddl_solve(
        domain=_TRIVIAL_DOMAIN,
        problem=_TRIVIAL_PROBLEM,
        timeout_sec="quick",  # type: ignore[arg-type]
    )
    assert out["status"] == "parse_error"
    assert "timeout_sec" in (out["reason"] or "")


# ---------------------------------------------------------------------------
# Plan-file parsing — pure, no downward needed.
# ---------------------------------------------------------------------------


def test_parse_plan_file_strips_parens_and_skips_comments(tmp_path: Path) -> None:
    plan_path = tmp_path / "sas_plan"
    plan_path.write_text(
        "; cost = 2 (unit cost)\n(pick-up a)\n(stack a b)\n\n; trailing comment\n",
        encoding="utf-8",
    )
    actions = pddl_solve_mod._parse_plan_file(plan_path)
    assert actions == ["pick-up a", "stack a b"]


def test_parse_plan_file_handles_extra_whitespace(tmp_path: Path) -> None:
    plan_path = tmp_path / "sas_plan"
    plan_path.write_text("(   pick-up    a   )\n( stack  a   b )\n", encoding="utf-8")
    actions = pddl_solve_mod._parse_plan_file(plan_path)
    assert actions == ["pick-up a", "stack a b"]


def test_parse_plan_file_empty_file(tmp_path: Path) -> None:
    plan_path = tmp_path / "sas_plan"
    plan_path.write_text("", encoding="utf-8")
    actions = pddl_solve_mod._parse_plan_file(plan_path)
    assert actions == []


# ---------------------------------------------------------------------------
# _classify_output mapping — pure, no downward needed.
# ---------------------------------------------------------------------------


def test_classify_output_plan_found_when_plan_present() -> None:
    status, reason = pddl_solve_mod._classify_output(
        returncode=0, output="Solution found!", plan=["pick-up a"]
    )
    assert status == "plan_found"
    assert reason is None


def test_classify_output_no_plan_on_unsolvable() -> None:
    status, reason = pddl_solve_mod._classify_output(
        returncode=0,
        output="Search stopped without finding a solution.",
        plan=None,
    )
    assert status == "no_plan"
    assert reason is not None


def test_classify_output_parse_error_on_translate_failure() -> None:
    status, reason = pddl_solve_mod._classify_output(
        returncode=1,
        output="translate error: undefined predicate (foo)",
        plan=None,
    )
    assert status == "parse_error"
    assert reason is not None


def test_classify_output_no_plan_default_on_clean_exit_no_plan() -> None:
    status, reason = pddl_solve_mod._classify_output(
        returncode=0, output="some neutral output", plan=None
    )
    assert status == "no_plan"
    assert reason is not None


def test_downward_available_helper_matches_shutil() -> None:
    """Sanity: the module's helper agrees with the test guard."""
    detected = pddl_solve_mod._downward_available()
    assert isinstance(detected, bool)
    assert detected == _HAS_DOWNWARD


# ---------------------------------------------------------------------------
# Smoke fixtures — run only when Fast Downward is on PATH.
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not _HAS_DOWNWARD,
    reason="downward / fast-downward binary not installed",
)
@pytest.mark.parametrize("fixture", _SMOKE_FIXTURES, ids=lambda f: str(f["name"]))
def test_pddl_solve_smoke_fixture(fixture: dict[str, object]) -> None:
    """Each smoke fixture must produce its expected status."""

    out = pddl_solve_mod.pddl_solve(
        domain=str(fixture["domain"]),
        problem=str(fixture["problem"]),
        timeout_sec=60,
    )
    assert out["status"] == fixture["expect_status"], (
        f"fixture {fixture['name']} returned {out['status']}: {out['raw_output']!r}"
    )
    if out["status"] == "plan_found":
        assert isinstance(out["plan"], list)
        assert len(out["plan"]) > 0
        assert out["runtime_sec"] > 0
