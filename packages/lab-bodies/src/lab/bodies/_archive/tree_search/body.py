"""Tree-search body (Phase 2, core-capabilities) — bounded LATS / ToT.

This body explores reasoning continuations as a tree. From a frontier of
leaves, each step asks the model for ``branch_factor`` continuations of
each leaf (one ``run_agent`` call per leaf), scores every new leaf with a
value function, prunes leaves below ``prune_threshold``, then picks the
next frontier per ``expand_strategy``:

- ``best_first``: keep the single highest-value leaf for next expansion.
- ``beam``: keep the top ``beam_width`` leaves.

The search stops when any of these holds: ``max_steps`` expansions have
run, ``verifier_budget`` is exhausted (cap on value-function calls), or
the frontier becomes empty after pruning.

The value function is supplied via ``verifier_call``. When ``None``, a
thin default falls back to the existing ``lab.bodies.verifier`` body in
single-claim mode: the leaf's thought is wrapped as a researcher-style
payload with an empty citation set, and the verifier's
``verification_tool_calls`` count (clamped to ``[0, 1]``) is used as a
crude score. Real callers will almost always pass a tuned scorer — the
default is a typed-shape fallback so the body composes without forcing a
caller to wire one up.

References:
    LATS (Zhou et al. 2024, arXiv:2310.04406) — language-agent tree
    search with MCTS-style backups using a verifier as the value model.
    ToT (Yao et al. 2023, arXiv:2305.10601) — Tree-of-Thoughts as the
    underlying search frame.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from lab.core.settings import get_settings
from lab.platform.agent_runtime import AgentResult, run_agent

_EXPAND_SYSTEM = """You are a deliberation engine. Given a question and a \
partial reasoning trace, produce the SINGLE next thought / step in the \
chain. Keep it focused and concrete: one move, not a full solution.

Output only the next thought as a plain sentence or two. No preamble, no \
numbering, no "Step N:" prefix."""


@dataclass
class TreeSearchConfig:
    """Search budget + strategy knobs for :func:`tree_search`."""

    max_steps: int = 5
    branch_factor: int = 3
    verifier_budget: int = 15
    prune_threshold: float = 0.3
    expand_strategy: Literal["best_first", "beam"] = "best_first"
    beam_width: int = 2


@dataclass
class Node:
    """A single thought in the search tree.

    ``parent`` is held as a plain reference; recursive printing is avoided by
    callers (the trajectory is materialised as a flat list in
    :class:`SearchResult`). ``value`` is the verifier score in [0, 1] when
    known; ``None`` marks the unscored root.
    """

    thought: str
    value: float | None = None
    parent: Node | None = None
    children: list[Node] = field(default_factory=list)
    depth: int = 0


@dataclass
class SearchResult:
    """Output of :func:`tree_search`."""

    best_leaf: Node
    trajectory: list[Node]
    num_expansions: int
    num_verifier_calls: int
    total_tokens: int


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _final_assistant(res: AgentResult) -> str:
    for msg in reversed(res.messages):
        if msg.get("role") != "assistant":
            continue
        content = msg.get("content")
        if isinstance(content, str) and content.strip() and not msg.get("tool_calls"):
            return content.strip()
    for msg in reversed(res.messages):
        if msg.get("role") == "assistant":
            content = msg.get("content")
            if isinstance(content, str) and content.strip():
                return content.strip()
    return ""


def _trajectory(leaf: Node) -> list[Node]:
    """Return the root → leaf path as a flat list."""
    out: list[Node] = []
    cur: Node | None = leaf
    while cur is not None:
        out.append(cur)
        cur = cur.parent
    out.reverse()
    return out


def _render_trace(leaf: Node) -> str:
    """Render a leaf's root → leaf thoughts as a numbered trace for the
    expansion prompt. The root's thought (the question / scaffold) is shown
    as the prompt context; child thoughts are numbered steps below it."""
    path = _trajectory(leaf)
    if not path:
        return ""
    lines: list[str] = []
    # Skip the root in the numbered trace — it carries the question, not a
    # step. If there is only one node (the root itself), the trace is empty.
    for i, node in enumerate(path[1:], start=1):
        lines.append(f"Step {i}: {node.thought}")
    return "\n".join(lines)


def _default_verifier_call(thought: str) -> float:
    """Fallback value function — wraps the existing verifier body.

    The verifier expects a researcher-style ``{answer, citations, tool_results}``
    payload. We hand it the thought as the answer with empty citations and
    tool_results, then map the run's verification_tool_calls (0 or 1+) to a
    score in [0, 1]. This is intentionally crude: it lets the body compose
    without a caller-supplied scorer, but real users should pass one.
    """
    # Import locally so the default verifier dependency does not load on
    # every tree_search import — most callers pass an explicit verifier_call.
    from lab.bodies.verifier import verify

    res = verify(researcher_output={"answer": thought, "citations": [], "tool_results": []})
    calls = int(res.get("verification_tool_calls", 0))
    return 1.0 if calls >= 1 else 0.0


def _expand_one(
    *,
    leaf: Node,
    question: str,
    branch_factor: int,
    model: str,
    timeout: int,
    litellm_key: str | None,
) -> tuple[list[str], int]:
    """Produce up to ``branch_factor`` distinct continuations of ``leaf``.

    Returns ``(thoughts, expansions_used)``. One ``run_agent`` call per
    continuation — keeps each generation focused and avoids brittle list
    parsing. The model call budget is therefore bounded by
    ``max_steps * frontier_size * branch_factor``; callers control it
    through the search-shape knobs, not via run_agent's max_turns.
    """
    settings = get_settings()
    key = litellm_key or settings.litellm_key
    trace = _render_trace(leaf)
    if trace:
        user = (
            f"Question:\n{question}\n\n"
            f"Reasoning so far:\n{trace}\n\n"
            "Produce ONE next thought (the next step). Output only the thought."
        )
    else:
        user = (
            f"Question:\n{question}\n\n"
            "Produce the FIRST thought to begin reasoning about this question. "
            "Output only the thought."
        )

    thoughts: list[str] = []
    expansions_used = 0
    for _ in range(branch_factor):
        res = run_agent(
            settings=settings,
            litellm_key=key,
            model=model,
            system=_EXPAND_SYSTEM,
            user=user,
            tools=[],
            actor="tree_search_expand",
            max_turns=2,
            max_tool_calls=2,
            timeout=timeout,
        )
        text = _final_assistant(res)
        expansions_used += 1
        if text:
            thoughts.append(text)
    return thoughts, expansions_used


def _select_frontier(
    candidates: list[Node],
    *,
    prune_threshold: float,
    expand_strategy: Literal["best_first", "beam"],
    beam_width: int,
) -> list[Node]:
    """Apply prune + selection to a pool of newly-scored leaves.

    Leaves whose ``value`` is below ``prune_threshold`` are dropped (unscored
    leaves are dropped — they cannot be expanded safely). Remaining leaves
    are sorted by value descending; ``best_first`` keeps the top one,
    ``beam`` keeps up to ``beam_width``.
    """
    scored = [c for c in candidates if c.value is not None and c.value >= prune_threshold]
    scored.sort(key=lambda n: n.value if n.value is not None else 0.0, reverse=True)
    if expand_strategy == "best_first":
        return scored[:1]
    return scored[: max(1, beam_width)]


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------


def tree_search(
    *,
    question: str,
    config: TreeSearchConfig,
    model: str = "qwen3-4b-ft-toolcall-q4-latest",
    verifier_call: Callable[[str], float] | None = None,
    timeout: int = 60,
    litellm_key: str | None = None,
) -> SearchResult:
    """Run LATS/ToT-style bounded search over reasoning continuations.

    The root carries the question itself (un-scored). Each step expands the
    current frontier by ``config.branch_factor`` continuations per leaf,
    scores them via ``verifier_call`` (default: :func:`_default_verifier_call`,
    which wraps the existing verifier body), prunes below
    ``config.prune_threshold``, and picks the next frontier per
    ``config.expand_strategy``.

    Stops on the first of: ``config.max_steps`` reached, ``verifier_budget``
    exhausted, or empty frontier after pruning. Returns the highest-value
    leaf ever seen along with its root → leaf trajectory and counters for
    expansions / verifier calls / tokens (tokens is reserved for future
    integration with run_agent token accounting; currently 0).
    """
    scorer = verifier_call or _default_verifier_call
    root = Node(thought=question, value=None, parent=None, depth=0)
    frontier: list[Node] = [root]
    best: Node = root
    best_value: float = float("-inf")
    num_expansions = 0
    num_verifier_calls = 0
    total_tokens = 0

    for _step in range(max(0, config.max_steps)):
        if not frontier:
            break
        if num_verifier_calls >= config.verifier_budget:
            break

        new_leaves: list[Node] = []
        for leaf in frontier:
            thoughts, used = _expand_one(
                leaf=leaf,
                question=question,
                branch_factor=max(1, config.branch_factor),
                model=model,
                timeout=timeout,
                litellm_key=litellm_key,
            )
            num_expansions += used
            for t in thoughts:
                child = Node(thought=t, value=None, parent=leaf, depth=leaf.depth + 1)
                leaf.children.append(child)
                new_leaves.append(child)

        # Score new leaves up to the remaining verifier budget.
        for child in new_leaves:
            if num_verifier_calls >= config.verifier_budget:
                break
            try:
                score = float(scorer(child.thought))
            except Exception:
                score = 0.0
            num_verifier_calls += 1
            child.value = score
            if score > best_value:
                best_value = score
                best = child

        frontier = _select_frontier(
            new_leaves,
            prune_threshold=config.prune_threshold,
            expand_strategy=config.expand_strategy,
            beam_width=max(1, config.beam_width),
        )

    return SearchResult(
        best_leaf=best,
        trajectory=_trajectory(best),
        num_expansions=num_expansions,
        num_verifier_calls=num_verifier_calls,
        total_tokens=total_tokens,
    )


__all__ = [
    "Node",
    "SearchResult",
    "TreeSearchConfig",
    "tree_search",
]
