"""Per-task-class tool selection + optional ACON-style trajectory compression.

Operationalizes ADR-044 (tool selection — per-task-class active subset of
the 19-tool registry, with optional ACON-style trajectory compression).
EXP-054 (tool-selection quality) is the inaugural measurement that
consumes this module.

The module is pure data + small helpers. It does NOT call models, does NOT
spawn subprocesses, and does NOT have runtime dependencies beyond
:mod:`lab.agent.tools` (for cross-checking the registered tool names).

Public surface:

  * :data:`TaskClass` — locked ``Literal`` enumeration of the six task
    classes (``math``, ``code``, ``research``, ``web``, ``multimodal``,
    ``general``).
  * :data:`TOOL_SUBSETS` — locked mapping ``TaskClass -> list[str]``.
    Order within each list is **most-task-load-bearing first**; this is
    the truncation order used by budget enforcement.
  * :data:`CORE_TOOL_COUNT` — the first ``CORE_TOOL_COUNT`` entries of
    each subset are "core" tools that MUST render. Budget below their
    rendered cost raises :class:`ToolBudgetExceededError`.
  * :data:`AVG_SCHEMA_TOKEN_COST` — calibration constant for budget
    accounting. Conservative midpoint (200 tok) of the 150-250 tok per
    tool schema band documented in the ADR-044 context section.
  * :class:`ToolSelector` — ``select(task_class, budget_tokens)`` returns
    the per-class subset truncated to the token budget.
  * :class:`ToolCallEvent` — frozen dataclass capturing one
    ``(tool, args_summary, output_summary, error)`` step of a
    trajectory.
  * :func:`compress_trajectory` — ACON-style template summarizer (stub
    at this commit; full learned compression gated on EXP-054 H2).
  * :class:`ToolBudgetExceededError` — raised when the budget can't fit
    the per-class core tools.

Container-spec invariance (ADR-044 → ADR-039 carve-out): this module
NEVER touches ``conf/agents/<spec>.yaml``. It is a prompt-shaping
layer; runtime authority is the container spec, which must list every
tool the body could call.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Final, Literal, get_args

from lab.agent.tools import TOOL_SERVERS

__all__ = [
    "AVG_SCHEMA_TOKEN_COST",
    "CORE_TOOL_COUNT",
    "TOOL_SUBSETS",
    "TaskClass",
    "ToolBudgetExceededError",
    "ToolCallEvent",
    "ToolSelector",
    "compress_trajectory",
    "iter_task_classes",
]


TaskClass = Literal["math", "code", "research", "web", "multimodal", "general"]
"""Locked enumeration. Amending requires an ADR-044 amendment."""


def iter_task_classes() -> tuple[TaskClass, ...]:
    """Return the locked task-class tuple in declaration order.

    Useful for tests and for harness code that needs to enumerate all
    classes (e.g., EXP-054's per-class sweep dispatcher).
    """

    return get_args(TaskClass)


# Token-cost calibration per ADR-044 context: 150-250 tok per tool
# schema observed across the registry; 200 is the conservative midpoint
# used for budget accounting. Real schemas vary; the budget is a
# guidepost, not an oracle. Bodies that need exact accounting should
# render their schemas and measure rather than rely on this constant.
AVG_SCHEMA_TOKEN_COST: Final[int] = 200

#: Number of "core" tools per subset that MUST render. The first
#: :data:`CORE_TOOL_COUNT` entries of each :data:`TOOL_SUBSETS` list are
#: load-bearing for that task class — if the caller's budget can't fit
#: them, :meth:`ToolSelector.select` raises rather than dropping a core
#: tool silently. Set to 3 per ADR-044 ("at least 3 tools per class").
CORE_TOOL_COUNT: Final[int] = 3


# Locked at the ADR-044 commit. Order within each list is
# most-task-load-bearing FIRST; this is the truncation order. The
# first three entries of each list are the "core" tools per
# :data:`CORE_TOOL_COUNT`.
#
# Sources for the per-class selection: ADR-044 §"Stage 1 — TaskClass +
# TOOL_SUBSETS". Every name appears in :data:`lab.agent.tools.TOOL_SERVERS`.
TOOL_SUBSETS: Final[dict[TaskClass, list[str]]] = {
    "math": [
        "sympy_eval",
        "z3_solve",
        "lean_check",
        "prolog_query",
        "python_eval",
        "hypothesis_check",
        "pddl_solve",
        "stats_consult",
    ],
    "code": [
        "python_eval",
        "hypothesis_check",
        "fs_read",
        "fs_write",
        "fs_grep",
        "shell_exec",
        "sympy_eval",
        "z3_solve",
    ],
    "research": [
        "kb_query",
        "web_search",
        "arxiv_search",
        "github_search",
        "fetch_url",
        "quote",
        "link_check",
        "fs_read",
    ],
    "web": [
        "web_search",
        "fetch_url",
        "http_fetch",
        "link_check",
        "quote",
    ],
    # ADR-044: empty placeholder until image / audio / video tool
    # primitives land via a follow-on ADR. A body declaring
    # ``multimodal`` falls back to ``general`` and the selector
    # records ``tool_selection.fallback_multimodal``.
    "multimodal": [],
    # ADR-044: ``general`` is the backstop subset = every registered
    # tool. Populated lazily at module import time below so it
    # tracks :data:`TOOL_SERVERS` automatically — the only subset
    # that is allowed to drift with the registry without an ADR
    # amendment, because it is BY DEFINITION the full registry.
    "general": [],
}


def _populate_general_subset() -> None:
    """Fill ``TOOL_SUBSETS["general"]`` from :data:`TOOL_SERVERS`.

    Kept as a module-level call so the populated value is in place at
    import time. Sorted for determinism; the ordering matters only for
    budget truncation, which is fine to be alphabetical for the
    backstop.
    """

    TOOL_SUBSETS["general"] = sorted(TOOL_SERVERS.keys())


_populate_general_subset()


class ToolBudgetExceededError(RuntimeError):
    """Raised when ``budget_tokens`` cannot fit the per-class core tools.

    The message names the task class, the required token budget for the
    core tools, and the budget the caller passed — so the calling body
    can decide whether to raise the budget or fall back to a narrower
    class.
    """


@dataclass(frozen=True, slots=True)
class ToolCallEvent:
    """One step of an agent's tool-call trajectory.

    Designed to be cheap to construct inside a body's loop. The
    ``args_summary`` and ``output_summary`` fields are short strings —
    the ACON-style stub in :func:`compress_trajectory` deliberately
    drops full bodies (Manus pattern, survey doc 11). Callers wanting
    the full payload should log it separately to MLflow / observability
    rather than carry it on every event.

    Attributes:
        tool: Canonical tool name from :data:`TOOL_SERVERS`.
        args_summary: Short string describing the arguments (e.g.
            ``"path=/workspace/x.py"``). Not a structured dict — the
            stub does not introspect it.
        output_summary: Short string describing the result (e.g.
            ``"matched 3 lines"``). The stub uses ``len`` for the
            cumulative-output count.
        error: Optional error string if the call failed. Preserved
            VERBATIM by the trajectory compressor — see ADR-044
            "Stage 2" rationale (the last error is the load-bearing
            handoff to the next turn).
    """

    tool: str
    args_summary: str = ""
    output_summary: str = ""
    error: str | None = None


@dataclass(frozen=True, slots=True)
class ToolSelector:
    """Per-task-class subset selector with budget enforcement.

    Construction is parameter-free in the default case; callers can
    override ``subsets`` for unit tests that exercise the budget /
    fallback paths without touching the locked :data:`TOOL_SUBSETS`.

    Attributes:
        subsets: Mapping ``TaskClass -> list[str]``. Defaults to the
            module-level :data:`TOOL_SUBSETS`.
        avg_schema_token_cost: Per-tool budget accounting constant.
            Defaults to :data:`AVG_SCHEMA_TOKEN_COST`.
        core_tool_count: Number of leading tools that MUST render.
            Defaults to :data:`CORE_TOOL_COUNT`.
    """

    subsets: dict[TaskClass, list[str]] = field(default_factory=lambda: TOOL_SUBSETS)
    avg_schema_token_cost: int = AVG_SCHEMA_TOKEN_COST
    core_tool_count: int = CORE_TOOL_COUNT

    def select(
        self,
        task_class: TaskClass,
        budget_tokens: int | None = None,
    ) -> list[str]:
        """Return the tool names a body of ``task_class`` should ship.

        Args:
            task_class: One of the locked :data:`TaskClass` values.
            budget_tokens: Optional token budget for the rendered tool
                schemas. If ``None``, the full subset is returned. If
                set, the subset is truncated to fit
                ``budget_tokens // avg_schema_token_cost`` tools
                (always at least :data:`CORE_TOOL_COUNT`; otherwise
                raises :class:`ToolBudgetExceededError`).

        Returns:
            Tool names in subset declaration order (truncated to fit
            the budget when supplied).

        Raises:
            KeyError: ``task_class`` is not a known key in
                :attr:`subsets`. The ``TaskClass`` Literal makes this
                hard to hit through the type system, but the runtime
                check defends against dynamic callers.
            ToolBudgetExceededError: ``budget_tokens`` is too small to
                fit the per-class core tools.
        """

        if task_class not in self.subsets:
            raise KeyError(f"unknown task_class: {task_class!r}")
        subset = list(self.subsets[task_class])
        # ``multimodal`` is empty per ADR-044 until tool primitives
        # land; fall back to ``general`` (full registry).
        if not subset and task_class == "multimodal":
            subset = list(self.subsets["general"])
        if budget_tokens is None:
            return subset
        if budget_tokens < 0:
            raise ValueError(f"budget_tokens must be >= 0; got {budget_tokens}")
        max_tools = budget_tokens // self.avg_schema_token_cost
        if max_tools < self.core_tool_count and len(subset) >= self.core_tool_count:
            required = self.core_tool_count * self.avg_schema_token_cost
            raise ToolBudgetExceededError(
                f"task_class={task_class!r} requires >={required} budget_tokens "
                f"for {self.core_tool_count} core tools; got {budget_tokens}"
            )
        return subset[:max_tools] if max_tools < len(subset) else subset

    def fallback_general(self, task_class: TaskClass, reason: str) -> list[str]:
        """Return the ``general`` subset, intended for telemetry-tagged fallbacks.

        Bodies that can't pick a narrower class call this so the
        harness can record a ``tool_selection.fallback_general`` metric
        (the ``reason`` string lands in the metric's tag). The body
        author should treat any non-zero fallback rate as feedback to
        propose a new TaskClass in an ADR-044 amendment.

        ``reason`` is captured by the caller's logging layer; this
        method does not log on its own (the module has no logger by
        design — it is pure data + helpers).
        """

        del task_class, reason  # caller-side telemetry; not used here
        return list(self.subsets["general"])


def compress_trajectory(events: list[ToolCallEvent]) -> str:
    """Collapse a tool-call trajectory into a single template-summary line.

    Stub implementation at this commit per ADR-044 §"Stage 2 — ACON-style
    trajectory compression (optional)". The stub matches the Manus
    pattern (survey doc 11) of dropping full tool outputs while keeping
    call counts, the tool-name distribution, and the LAST error
    verbatim — the last error is the load-bearing handoff to the next
    turn of the loop.

    Returns:
        A single-line string of the form

            ``[trajectory: N events; tools used: {counts};
              last error: {err}; cumulative outputs: M chars (full bodies dropped)]``

        Deterministic on the input list (same events → same string).
        Empty input returns a single ``[trajectory: 0 events; ...]``
        marker rather than the empty string, so the caller can splice
        the result unconditionally into the next prompt.

    The function does NOT mutate ``events`` and does NOT call any
    model — full ACON-style learned compression is gated on EXP-054
    H2 (preserve >=95% pass^k while cutting context by >=70%). If H2
    fails, this stub stays. If H2 passes, the learned compressor
    lands behind the same function signature in a follow-on commit.
    """

    n_events = len(events)
    tool_counts = Counter(e.tool for e in events)
    counts_repr = (
        ", ".join(f"{tool}={count}" for tool, count in sorted(tool_counts.items())) or "none"
    )
    last_error = next((e.error for e in reversed(events) if e.error), None)
    last_error_repr = last_error if last_error is not None else "none"
    cumulative_chars = sum(
        len(e.args_summary) + len(e.output_summary) + (len(e.error) if e.error else 0)
        for e in events
    )
    return (
        f"[trajectory: {n_events} events; tools used: {counts_repr}; "
        f"last error: {last_error_repr}; "
        f"cumulative outputs: {cumulative_chars} chars (full bodies dropped)]"
    )
