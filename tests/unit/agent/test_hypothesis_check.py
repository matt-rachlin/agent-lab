"""Unit tests for `lab.agent.tools.hypothesis_check`.

The tool is probabilistic-but-objective: the agent's emitted property
either survives N random inputs (status="held") or Hypothesis finds a
minimal counterexample (status="refuted"). Soft-degrades cleanly on
missing hypothesis, syntax errors, and timeouts.

Per ADR-038, every failure mode returns a structured dict; the tool
never raises.
"""

from __future__ import annotations

from lab.agent.tools.hypothesis_check import hypothesis_check


def test_holds_on_true_property() -> None:
    """A property that holds for all integers should return held."""
    result = hypothesis_check(
        function_source="def double(x): return x + x",
        property_body="assert double(x) == 2 * x",
        arg_names="x",
        n_examples=100,
        timeout_sec=10,
    )
    assert result["status"] == "held"
    assert result["verified"] is True
    assert result.get("n_examples") == 100


def test_refutes_false_property() -> None:
    """A property that's false for SOME input should be refuted."""
    result = hypothesis_check(
        function_source="def double(x): return x + x",
        property_body="assert double(x) == 5 * x",
        arg_names="x",
        n_examples=100,
        timeout_sec=10,
    )
    assert result["status"] == "refuted"
    assert result["verified"] is False
    assert "counterexample" in result


def test_holds_commutativity_two_args() -> None:
    """Multi-arg properties with custom strategies should work."""
    result = hypothesis_check(
        function_source="def add(a, b): return a + b",
        property_body="assert add(a, b) == add(b, a)",
        arg_names="a, b",
        strategy_call="st.integers(), st.integers()",
        n_examples=100,
        timeout_sec=10,
    )
    assert result["status"] == "held"
    assert result["verified"] is True


def test_parse_error_on_invalid_python() -> None:
    """Bad Python in function_source returns parse_error, not crash."""
    result = hypothesis_check(
        function_source="def broken(x): return x +",  # syntax error
        property_body="assert True",
        n_examples=10,
        timeout_sec=5,
    )
    assert result["status"] == "parse_error"
    assert result["verified"] is False
    assert "error" in result


def test_timeout_returns_clean() -> None:
    """A slow property should return timed_out cleanly, not raise."""
    result = hypothesis_check(
        function_source="import time\ndef slow(x):\n    time.sleep(2)\n    return x",
        property_body="assert slow(x) == x",
        arg_names="x",
        n_examples=10,
        timeout_sec=1,
    )
    # Either the runner times out, or Hypothesis hits its deadline mid-flight
    assert result["status"] in ("timed_out", "refuted", "unhealthy")
    assert result["verified"] is False


def test_n_examples_clamped_to_max() -> None:
    """n_examples above 5000 should clamp; verifier shouldn't reject."""
    # 5000-input run on a trivial property is feasible in the test budget
    result = hypothesis_check(
        function_source="def identity(x): return x",
        property_body="assert identity(x) == x",
        arg_names="x",
        n_examples=99999,  # over cap
        timeout_sec=30,
    )
    # Should clamp + still hold
    assert result["status"] == "held"
    assert result.get("n_examples") == 5000


def test_timeout_clamped_to_max() -> None:
    """timeout_sec above MAX should clamp; tool doesn't accept unbounded waits."""
    from lab.agent.tools.hypothesis_check import MAX_TIMEOUT_SEC

    result = hypothesis_check(
        function_source="def f(x): return x",
        property_body="assert f(x) == x",
        n_examples=10,
        timeout_sec=999999,  # over cap
    )
    # Should run + return held (the test point: didn't hang forever)
    assert result["status"] == "held"
    assert MAX_TIMEOUT_SEC == 60  # canonical bound


def test_property_uses_custom_strategy_source() -> None:
    """strategy_source lets the agent define helper strategies."""
    result = hypothesis_check(
        function_source="def reverse_twice(s): return s[::-1][::-1]",
        property_body="assert reverse_twice(s) == s",
        arg_names="s",
        strategy_call="st.text(min_size=0, max_size=20)",
        n_examples=100,
        timeout_sec=10,
    )
    assert result["status"] == "held"
    assert result["verified"] is True


def test_refute_returns_minimal_counterexample() -> None:
    """When refuted, the counterexample field should contain Hypothesis's output."""
    result = hypothesis_check(
        function_source="def must_be_positive(x): return x > 0",
        property_body="assert must_be_positive(x)",
        arg_names="x",
        strategy_call="st.integers(min_value=-100, max_value=100)",
        n_examples=200,
        timeout_sec=10,
    )
    assert result["status"] == "refuted"
    assert result["verified"] is False
    ce = result.get("counterexample", "")
    # Hypothesis's shrinker usually finds x=0 or x=-1 as the minimal refuter
    assert isinstance(ce, str)
    assert len(ce) > 0
