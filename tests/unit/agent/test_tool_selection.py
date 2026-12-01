"""Unit tests for :mod:`lab.agent.tool_selection`.

Covers the ADR-044 contract surface:

  * every :data:`TaskClass` has at least 3 tools (or the documented
    ``multimodal`` empty-with-fallback exception);
  * every subset entry is a registered tool in
    :data:`lab.agent.tools.TOOL_SERVERS`;
  * the ``general`` subset equals the full registry;
  * :meth:`ToolSelector.select` truncates to the token budget;
  * a budget that can't fit the per-class core tools raises
    :class:`ToolBudgetExceededError`;
  * ``multimodal`` falls back to the ``general`` subset (no silent
    empty list shipped to the model);
  * :func:`compress_trajectory` produces a deterministic line and
    preserves the last error verbatim.

No model calls, no subprocesses — pure import-time tests.
"""

from __future__ import annotations

import pytest

from lab.agent.tool_selection import (
    AVG_SCHEMA_TOKEN_COST,
    CORE_TOOL_COUNT,
    TOOL_SUBSETS,
    ToolBudgetExceededError,
    ToolCallEvent,
    ToolSelector,
    compress_trajectory,
    iter_task_classes,
)
from lab.agent.tools import TOOL_SERVERS

# ---------------------------------------------------------------------------
# subset coverage
# ---------------------------------------------------------------------------


def test_every_declared_task_class_appears_in_tool_subsets() -> None:
    declared = set(iter_task_classes())
    assert declared == set(TOOL_SUBSETS.keys())


def test_every_non_placeholder_task_class_has_at_least_three_tools() -> None:
    # ``multimodal`` is the documented empty placeholder (ADR-044) and
    # falls back to ``general`` at select() time. Every other class
    # MUST satisfy the >=3-tools floor.
    for task_class, tools in TOOL_SUBSETS.items():
        if task_class == "multimodal":
            continue
        assert len(tools) >= 3, (
            f"task_class={task_class!r} has {len(tools)} tools; "
            f"ADR-044 requires >={CORE_TOOL_COUNT}"
        )


def test_every_subset_entry_is_a_registered_tool() -> None:
    registered = set(TOOL_SERVERS.keys())
    for task_class, tools in TOOL_SUBSETS.items():
        for tool in tools:
            assert tool in registered, (
                f"task_class={task_class!r} lists unknown tool {tool!r}; "
                f"not in lab.agent.tools.TOOL_SERVERS"
            )


def test_general_subset_equals_full_registry() -> None:
    assert set(TOOL_SUBSETS["general"]) == set(TOOL_SERVERS.keys())


def test_math_subset_is_verifier_heavy() -> None:
    # ADR-044 + ADR-042: the math subset is the verifier-tool subset by
    # construction. Lock the must-include verifiers here so a future
    # quiet edit can't drop one.
    math_subset = set(TOOL_SUBSETS["math"])
    for verifier in ("sympy_eval", "z3_solve", "lean_check", "hypothesis_check"):
        assert verifier in math_subset, f"math subset must include {verifier!r} (ADR-042)"


def test_code_subset_has_filesystem_and_exec() -> None:
    code_subset = set(TOOL_SUBSETS["code"])
    for tool in ("fs_read", "fs_write", "shell_exec"):
        assert tool in code_subset, f"code subset must include {tool!r}"


def test_research_subset_has_retrieval_and_citation() -> None:
    research_subset = set(TOOL_SUBSETS["research"])
    for tool in ("kb_query", "web_search", "quote"):
        assert tool in research_subset, f"research subset must include {tool!r}"


# ---------------------------------------------------------------------------
# select() — budget enforcement
# ---------------------------------------------------------------------------


def test_select_returns_full_subset_when_no_budget() -> None:
    sel = ToolSelector()
    out = sel.select("research")
    assert out == TOOL_SUBSETS["research"]


def test_select_truncates_to_fit_budget() -> None:
    sel = ToolSelector()
    # Budget for exactly 4 tools.
    budget = 4 * AVG_SCHEMA_TOKEN_COST
    out = sel.select("research", budget_tokens=budget)
    assert len(out) == 4
    # Truncation preserves the declared (load-bearing-first) order.
    assert out == TOOL_SUBSETS["research"][:4]


def test_select_returns_subset_unchanged_when_budget_exceeds_need() -> None:
    sel = ToolSelector()
    huge_budget = 100 * AVG_SCHEMA_TOKEN_COST
    out = sel.select("web", budget_tokens=huge_budget)
    assert out == TOOL_SUBSETS["web"]


def test_select_raises_when_budget_too_small_for_core_tools() -> None:
    sel = ToolSelector()
    # Budget for fewer than CORE_TOOL_COUNT tools.
    insufficient = (CORE_TOOL_COUNT - 1) * AVG_SCHEMA_TOKEN_COST
    with pytest.raises(ToolBudgetExceededError) as excinfo:
        sel.select("math", budget_tokens=insufficient)
    msg = str(excinfo.value)
    assert "math" in msg
    assert str(insufficient) in msg


def test_select_negative_budget_rejected() -> None:
    sel = ToolSelector()
    with pytest.raises(ValueError, match="budget_tokens must be >= 0"):
        sel.select("math", budget_tokens=-1)


def test_select_unknown_task_class_raises_key_error() -> None:
    sel = ToolSelector()
    with pytest.raises(KeyError):
        sel.select("not_a_real_class", budget_tokens=None)  # type: ignore[arg-type]


def test_select_multimodal_falls_back_to_general() -> None:
    sel = ToolSelector()
    out = sel.select("multimodal")
    # Empty placeholder per ADR-044 — must fall back to ``general``,
    # never ship an empty list.
    assert out == TOOL_SUBSETS["general"]
    assert len(out) >= CORE_TOOL_COUNT


def test_fallback_general_returns_full_registry() -> None:
    sel = ToolSelector()
    out = sel.fallback_general("research", reason="ad-hoc body")
    assert set(out) == set(TOOL_SERVERS.keys())


# ---------------------------------------------------------------------------
# compress_trajectory — stub behaviour
# ---------------------------------------------------------------------------


def test_compress_trajectory_empty_returns_zero_event_marker() -> None:
    out = compress_trajectory([])
    assert "trajectory: 0 events" in out
    assert "last error: none" in out


def test_compress_trajectory_counts_tool_calls() -> None:
    events = [
        ToolCallEvent(tool="fs_read", args_summary="path=x", output_summary="ok"),
        ToolCallEvent(tool="fs_read", args_summary="path=y", output_summary="ok"),
        ToolCallEvent(tool="sympy_eval", args_summary="x+1", output_summary="x + 1"),
    ]
    out = compress_trajectory(events)
    assert "trajectory: 3 events" in out
    # Sorted by tool name for determinism.
    assert "fs_read=2" in out
    assert "sympy_eval=1" in out


def test_compress_trajectory_preserves_last_error_verbatim() -> None:
    events = [
        ToolCallEvent(tool="fs_read", output_summary="ok"),
        ToolCallEvent(tool="shell_exec", error="permission denied: /etc/shadow"),
        ToolCallEvent(tool="fs_read", output_summary="ok2"),
        ToolCallEvent(tool="python_eval", error="ZeroDivisionError: division by zero"),
    ]
    out = compress_trajectory(events)
    # The MOST RECENT error wins per ADR-044 §"Stage 2" rationale.
    assert "ZeroDivisionError: division by zero" in out
    # Older errors are dropped (no leakage into the compressed line
    # beyond the last-error slot).
    assert "permission denied" not in out


def test_compress_trajectory_is_deterministic() -> None:
    events = [
        ToolCallEvent(tool="kb_query", args_summary="q=test", output_summary="3 hits"),
        ToolCallEvent(tool="quote", args_summary="span=1-5", output_summary="ok"),
    ]
    assert compress_trajectory(events) == compress_trajectory(events)


def test_compress_trajectory_counts_cumulative_chars() -> None:
    events = [
        ToolCallEvent(
            tool="fs_read",
            args_summary="abc",  # 3 chars
            output_summary="defgh",  # 5 chars
        ),
        ToolCallEvent(
            tool="fs_read",
            args_summary="",
            output_summary="ij",  # 2 chars
            error="kl",  # 2 chars
        ),
    ]
    out = compress_trajectory(events)
    # 3 + 5 + 0 + 2 + 2 = 12
    assert "12 chars" in out


# ---------------------------------------------------------------------------
# integration sanity — iterate every class through select()
# ---------------------------------------------------------------------------


def test_select_every_task_class_returns_at_least_three_tools_at_default_budget() -> None:
    sel = ToolSelector()
    for task_class in iter_task_classes():
        out = sel.select(task_class)
        assert len(out) >= CORE_TOOL_COUNT, (
            f"task_class={task_class!r} returned {len(out)} tools at unbounded budget; "
            f"expected >={CORE_TOOL_COUNT}"
        )
