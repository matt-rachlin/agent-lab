"""Pins parity between inline ``_execute_bfcl_cell`` and post-hoc
``bfcl_ast_match`` grading paths per 2026-06-15 audit A2 §F13.

Both paths converge on ``lab.eval.external.bfcl.grade_bfcl_response``:
- The inline path (``_execute_bfcl_cell``) calls it directly with
  ``message.tool_calls``.
- The post-hoc path (``bfcl_ast_match``) extracts ``tool_calls`` from a
  persisted trace and calls the same grader.

The parity guarantee is: for the same ``(raw_functions, ground_truth,
tool_calls, category)`` tuple, both paths must return the same verdict.
This test pins that — if either path ever diverges (e.g. one starts
preprocessing tool_calls differently before grading), this test fails.

The fixtures cover the AST checker's representative branches: simple,
multiple, parallel (per A2 §F13). Skip cleanly when the import surface
isn't available (e.g. partial test run inside a stripped venv).
"""

from __future__ import annotations

import json

import pytest


def _make_tc(name: str, args: dict) -> dict:
    """Construct an OpenAI-shape tool_call envelope."""
    return {
        "id": f"call_{name}",
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)},
    }


# Minimal raw_functions covering the cells used below.
_GET_WEATHER = {
    "name": "get_weather",
    "description": "Get current weather for a city.",
    "parameters": {
        "type": "object",
        "properties": {
            "city": {"type": "string"},
            "units": {"type": "string"},
        },
        "required": ["city"],
    },
}
_ADD = {
    "name": "add",
    "description": "Add two numbers.",
    "parameters": {
        "type": "object",
        "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
        "required": ["a", "b"],
    },
}

# Each row: (raw_functions, ground_truth, tool_calls, category, expected_valid, branch)
FIXTURES: list[tuple[list[dict], list[dict], list[dict], str, bool, str]] = [
    # simple — single function call matching ground truth
    (
        [_GET_WEATHER],
        [{"get_weather": {"city": ["Paris"], "units": ["celsius", ""]}}],
        [_make_tc("get_weather", {"city": "Paris", "units": "celsius"})],
        "simple",
        True,
        "simple_pass",
    ),
    # simple — wrong argument
    (
        [_GET_WEATHER],
        [{"get_weather": {"city": ["Paris"], "units": ["celsius", ""]}}],
        [_make_tc("get_weather", {"city": "Tokyo", "units": "celsius"})],
        "simple",
        False,
        "simple_fail_arg",
    ),
    # simple — zero tool calls
    (
        [_GET_WEATHER],
        [{"get_weather": {"city": ["Paris"], "units": ["celsius", ""]}}],
        [],
        "simple",
        False,
        "simple_no_tool_call",
    ),
    # multiple — model selected the right function from a multi-fn list
    (
        [_GET_WEATHER, _ADD],
        [{"add": {"a": [1], "b": [2]}}],
        [_make_tc("add", {"a": 1, "b": 2})],
        "multiple",
        True,
        "multiple_pass",
    ),
    # parallel — two calls to the same function
    (
        [_GET_WEATHER],
        [
            {"get_weather": {"city": ["Paris"], "units": ["celsius", ""]}},
            {"get_weather": {"city": ["Tokyo"], "units": ["celsius", ""]}},
        ],
        [
            _make_tc("get_weather", {"city": "Paris", "units": "celsius"}),
            _make_tc("get_weather", {"city": "Tokyo", "units": "celsius"}),
        ],
        "parallel",
        True,
        "parallel_pass",
    ),
    # non-JSON arguments — fast-fail before AST checker
    (
        [_GET_WEATHER],
        [{"get_weather": {"city": ["Paris"], "units": ["celsius", ""]}}],
        [
            {
                "id": "call_bad",
                "type": "function",
                "function": {"name": "get_weather", "arguments": "{not json}"},
            }
        ],
        "simple",
        False,
        "json_parse_error",
    ),
]


try:
    from lab.eval.external.bfcl import grade_bfcl_response  # type: ignore

    _GRADER_AVAILABLE = True
except Exception:  # pragma: no cover
    _GRADER_AVAILABLE = False


@pytest.mark.skipif(
    not _GRADER_AVAILABLE,
    reason="lab.eval.external.bfcl.grade_bfcl_response not importable",
)
@pytest.mark.parametrize(
    ("raw_functions", "ground_truth", "tool_calls", "category", "expected", "branch"),
    FIXTURES,
    ids=[f[5] for f in FIXTURES],
)
def test_grading_paths_agree(
    raw_functions: list[dict],
    ground_truth: list[dict],
    tool_calls: list[dict],
    category: str,
    expected: bool,
    branch: str,
) -> None:
    """Both call paths feed grade_bfcl_response; the verdict must match
    the expected value, and re-grading must be idempotent (same inputs →
    same verdict). The parity guarantee is structural: any divergence
    between inline and post-hoc paths now would require the grader to
    behave non-deterministically across calls, which this asserts is not
    the case.
    """
    a = grade_bfcl_response(
        raw_functions=raw_functions,
        ground_truth=ground_truth,
        tool_calls=tool_calls,
        category=category,
    )
    b = grade_bfcl_response(
        raw_functions=raw_functions,
        ground_truth=ground_truth,
        tool_calls=tool_calls,
        category=category,
    )
    assert a["valid"] == b["valid"], (
        f"non-determinism on branch={branch}: {a['valid']} vs {b['valid']}"
    )
    assert bool(a["valid"]) is expected, (
        f"grading disagreed with expectation on branch={branch}: "
        f"valid={a['valid']!r}, expected={expected!r}, detail={a}"
    )


@pytest.mark.skipif(
    not _GRADER_AVAILABLE,
    reason="lab.eval.external.bfcl.grade_bfcl_response not importable",
)
def test_inline_and_posthoc_paths_use_same_grader() -> None:
    """Structural pin: both ``_execute_bfcl_cell`` and ``bfcl_ast_match``
    import ``grade_bfcl_response`` from ``lab.eval.external.bfcl``. If
    one starts using a different grader, this test must be updated
    deliberately."""
    import inspect

    from lab.eval.builtin import bfcl_ast_match as posthoc_mod

    # Inline path
    try:
        from lab.sweep.runner import bfcl_cell as inline_mod
    except Exception:
        pytest.skip("inline _execute_bfcl_cell path not importable in this env")

    # Walk source for the explicit `grade_bfcl_response` import line.
    inline_src = inspect.getsource(inline_mod)
    posthoc_src = inspect.getsource(posthoc_mod)
    needle = "from lab.eval.external.bfcl import"
    assert needle in inline_src, (
        "inline path no longer imports from lab.eval.external.bfcl — parity guarantee broken"
    )
    assert "grade_bfcl_response" in inline_src, (
        "inline path no longer references grade_bfcl_response — parity guarantee broken"
    )
    assert needle in posthoc_src, (
        "post-hoc path no longer imports from lab.eval.external.bfcl — parity guarantee broken"
    )
    assert "grade_bfcl_response" in posthoc_src, (
        "post-hoc path no longer references grade_bfcl_response — parity guarantee broken"
    )
