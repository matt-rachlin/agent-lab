"""Unit tests for `lab.agent.tools.z3_solve`."""

from __future__ import annotations

import pytest

from lab.agent.tools import z3_solve as z3_solve_mod


def test_z3_solve_happy_path_returns_satisfying_model() -> None:
    out = z3_solve_mod.z3_solve(smtlib="(declare-const x Int) (assert (> x 0)) (assert (< x 5))")
    assert out["sat"] is True
    assert out["status"] == "sat"
    assert out["error"] is None
    assert out["timed_out"] is False
    assert "x" in out["model"]
    # Any int in (0, 5) is fine — Z3 picks one.
    assert 0 < int(out["model"]["x"]) < 5


def test_z3_solve_returns_unsat_on_contradiction() -> None:
    out = z3_solve_mod.z3_solve(smtlib="(declare-const x Int) (assert (> x 0)) (assert (< x 0))")
    assert out["sat"] is False
    assert out["status"] == "unsat"
    assert out["model"] is None
    assert out["error"] is None


def test_z3_solve_smtlib_parse_error_surfaces_cleanly() -> None:
    out = z3_solve_mod.z3_solve(smtlib="(declare-const this is broken")
    assert out["sat"] is None
    assert out["status"] == "error"
    assert out["model"] is None
    assert out["error"] is not None
    assert "parse" in out["error"].lower() or "error" in out["error"].lower()


def test_z3_solve_empty_smtlib_rejected() -> None:
    out = z3_solve_mod.z3_solve(smtlib="   ")
    assert out["status"] == "error"
    assert "non-empty" in (out["error"] or "")


def test_z3_solve_huge_timeout_rejected() -> None:
    out = z3_solve_mod.z3_solve(smtlib="(declare-const x Int) (assert (> x 0))", timeout_sec=9999)
    assert out["status"] == "error"
    assert "timeout_sec" in (out["error"] or "")


def test_z3_solve_timeout_returns_timed_out() -> None:
    # A hard instance: a high-bitwidth bv hash collision puzzle. With a 1s
    # timeout Z3 returns unknown with a timeout reason.
    smtlib = """
        (declare-const a (_ BitVec 32))
        (declare-const b (_ BitVec 32))
        (declare-const c (_ BitVec 32))
        (declare-const d (_ BitVec 32))
        (assert (= (bvmul a b) #x12345678))
        (assert (= (bvmul c d) #x87654321))
        (assert (= (bvxor a c) #xdeadbeef))
        (assert (= (bvxor b d) #xcafebabe))
        (assert (not (= a #x00000000)))
        (assert (not (= b #x00000000)))
        (assert (not (= c #x00000000)))
        (assert (not (= d #x00000000)))
    """
    out = z3_solve_mod.z3_solve(smtlib=smtlib, timeout_sec=1)
    # If Z3 happens to solve it quickly the test would be flaky — accept
    # either timeout or a clean result. The contract under test is "no
    # crash, dict-shaped return."
    assert out["status"] in {"unknown", "sat", "unsat"}
    if out["status"] == "unknown":
        assert out["timed_out"] is True
        assert out["sat"] is None
    assert isinstance(out, dict)


def test_z3_solve_memory_cap_validated() -> None:
    out = z3_solve_mod.z3_solve(smtlib="(declare-const x Int) (assert (> x 0))", memory_mb=99999)
    assert out["status"] == "error"
    assert "memory_mb" in (out["error"] or "")


@pytest.mark.parametrize("bad", [0, -3])
def test_z3_solve_rejects_non_positive_timeout(bad: int) -> None:
    out = z3_solve_mod.z3_solve(smtlib="(declare-const x Int)", timeout_sec=bad)
    assert out["status"] == "error"
    assert "timeout_sec" in (out["error"] or "")
