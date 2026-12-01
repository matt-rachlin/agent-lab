"""Unit tests for `lab.agent.tools.sympy_eval`."""

from __future__ import annotations

import pytest

from lab.agent.tools import sympy_eval as sympy_eval_mod


def test_sympy_eval_simplify_collapses_pythagorean_identity() -> None:
    out = sympy_eval_mod.sympy_eval("sin(x)**2 + cos(x)**2")
    assert out["error"] is None
    assert out["timed_out"] is False
    assert out["result"] == "1"


def test_sympy_eval_solve_returns_roots() -> None:
    out = sympy_eval_mod.sympy_eval("x**2 - 4", operation="solve", symbol="x")
    assert out["error"] is None
    # SymPy returns ``[-2, 2]`` as its sorted root list.
    assert "-2" in out["result"]
    assert "2" in out["result"]


def test_sympy_eval_diff_polynomial() -> None:
    out = sympy_eval_mod.sympy_eval("x**3 + 2*x", operation="diff", symbol="x")
    assert out["error"] is None
    assert "3*x**2" in out["result"]


def test_sympy_eval_parse_error_surfaces_cleanly() -> None:
    out = sympy_eval_mod.sympy_eval("this is not valid +")
    assert out["result"] is None
    assert out["error"] is not None
    assert "syntax" in out["error"].lower()


def test_sympy_eval_unknown_operation_rejected() -> None:
    out = sympy_eval_mod.sympy_eval("x", operation="nonsense")
    assert out["result"] is None
    assert "operation must be one of" in (out["error"] or "")


def test_sympy_eval_empty_expression_rejected() -> None:
    out = sympy_eval_mod.sympy_eval("   ")
    assert out["result"] is None
    assert "non-empty" in (out["error"] or "")


def test_sympy_eval_timeout_kills_pathological_input() -> None:
    # ``solve`` on a high-degree polynomial in a non-existent symbol forces
    # SymPy down a slow path. With a 1s budget we expect a clean timeout.
    # If SymPy still finishes in time, accept that — the contract is "no
    # crash, dict-shaped return, error is None xor timed_out is True".
    out = sympy_eval_mod.sympy_eval(
        "integrate(integrate(integrate(sin(x)*cos(x)*exp(x**2), x), x), x)",
        operation="simplify",
        timeout_sec=1,
    )
    assert isinstance(out, dict)
    # Either it timed out cleanly OR it completed with a result.
    assert (out["timed_out"] is True) or (out["result"] is not None)
    if out["timed_out"]:
        assert "timeout" in (out["error"] or "").lower()


@pytest.mark.parametrize("bad", [0, -1, 99])
def test_sympy_eval_timeout_validation(bad: int) -> None:
    out = sympy_eval_mod.sympy_eval("x", timeout_sec=bad)
    if 1 <= bad <= sympy_eval_mod.MAX_TIMEOUT_SEC:
        # Within range: should not error on validation
        assert "timeout_sec must be in" not in (out["error"] or "")
    else:
        assert out["result"] is None
        assert "timeout_sec" in (out["error"] or "")


def test_sympy_eval_oversize_expression_rejected() -> None:
    expr = "x + " * (sympy_eval_mod.MAX_EXPR_LEN // 4 + 10) + "1"
    out = sympy_eval_mod.sympy_eval(expr)
    assert out["result"] is None
    assert "exceeds" in (out["error"] or "")
