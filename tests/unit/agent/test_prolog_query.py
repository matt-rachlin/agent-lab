"""Unit tests for `lab.agent.tools.prolog_query`.

These tests need a real ``swipl`` on PATH. They skip cleanly if the
interpreter isn't available so the suite still passes in slim CI images.
"""

from __future__ import annotations

import shutil

import pytest

from lab.agent.tools import prolog_query as prolog_query_mod

_HAS_SWIPL = shutil.which("swipl") is not None

pytestmark = pytest.mark.skipif(
    not _HAS_SWIPL, reason="swipl not installed; install swi-prolog to run these tests"
)


def test_prolog_query_returns_variable_bindings() -> None:
    out = prolog_query_mod.prolog_query(
        facts="parent(tom, bob).\nparent(bob, ann).\nparent(bob, lisa).",
        query="parent(bob, X)",
    )
    assert out["error"] is None
    assert out["status"] == "yes"
    assert out["timed_out"] is False
    bound_values = {b["X"] for b in out["bindings"]}
    assert bound_values == {"ann", "lisa"}


def test_prolog_query_returns_no_for_failing_ground_query() -> None:
    out = prolog_query_mod.prolog_query(
        facts="parent(tom, bob).",
        query="parent(tom, alice)",
    )
    assert out["error"] is None
    assert out["status"] == "no"
    assert out["bindings"] == []


def test_prolog_query_syntax_error_surfaces_cleanly() -> None:
    out = prolog_query_mod.prolog_query(
        facts="bad syntax(.",
        query="parent(X, Y)",
    )
    assert out["status"] == "error"
    assert out["bindings"] == []
    assert out["error"] is not None


def test_prolog_query_disallowed_directive_refused() -> None:
    out = prolog_query_mod.prolog_query(
        facts=":- consult('/etc/passwd').\nfoo(1).",
        query="foo(X)",
    )
    assert out["status"] == "error"
    assert "consult" in (out["error"] or "")


def test_prolog_query_rejects_trailing_period_in_query() -> None:
    out = prolog_query_mod.prolog_query(
        facts="foo(1).",
        query="foo(X).",
    )
    assert out["status"] == "error"
    assert "must not end with" in (out["error"] or "")


def test_prolog_query_empty_query_rejected() -> None:
    out = prolog_query_mod.prolog_query(facts="foo(1).", query="   ")
    assert out["status"] == "error"
    assert "non-empty" in (out["error"] or "")


def test_prolog_query_timeout_returns_timed_out() -> None:
    # An infinitely-recursive predicate; should hit the wall clock before
    # producing output.
    out = prolog_query_mod.prolog_query(
        facts="loop(X) :- loop(X).",
        query="loop(1)",
        timeout_sec=1,
    )
    # Either a clean timeout or a stack-overflow surfaced via stderr —
    # both are valid "no crash, dict-shaped" outcomes. The contract under
    # test is that the tool never raises and always returns a dict.
    assert isinstance(out, dict)
    assert out["bindings"] == []
    assert out["status"] == "error"
    # If swipl was killed by the wall-clock, timed_out is True. If it
    # surfaced a stack overflow first, the error string carries that. Both
    # are acceptable.
    assert out["timed_out"] is True or "stack" in (out["error"] or "").lower() or out["error"]


def test_prolog_query_multiple_variables_in_solution() -> None:
    out = prolog_query_mod.prolog_query(
        facts="parent(tom, bob).\nparent(bob, ann).\ngrandparent(X, Z) :- parent(X, Y), parent(Y, Z).",
        query="grandparent(X, Z)",
    )
    assert out["status"] == "yes"
    assert out["bindings"] == [{"X": "tom", "Z": "ann"}]


@pytest.mark.parametrize("bad", [0, -1, 9999])
def test_prolog_query_timeout_validation(bad: int) -> None:
    out = prolog_query_mod.prolog_query(facts="foo(1).", query="foo(X)", timeout_sec=bad)
    assert out["status"] == "error"
    assert "timeout_sec" in (out["error"] or "")
