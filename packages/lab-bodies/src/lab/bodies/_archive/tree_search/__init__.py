"""lab.bodies.tree_search — LATS / Tree-of-Thoughts body (Phase 2, core-capabilities).

Bounded tree search over reasoning continuations using an existing verifier
(or any caller-supplied scorer) as the value function. Configurable
``branch_factor`` / ``max_steps`` / ``verifier_budget`` / ``prune_threshold``;
``best_first`` or ``beam`` expansion. Plugs into ``self_discover`` and
``plan_then_execute`` as a deeper deliberation alternative.
"""

from lab.bodies._archive.tree_search.body import (
    Node,
    SearchResult,
    TreeSearchConfig,
    tree_search,
)

__all__ = [
    "Node",
    "SearchResult",
    "TreeSearchConfig",
    "tree_search",
]
