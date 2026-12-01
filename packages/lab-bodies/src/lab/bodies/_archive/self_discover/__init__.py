"""lab.bodies.self_discover — Zhou et al. NeurIPS 2024 Self-Discover.

Three-stage meta-reasoning: the model SELECTS atomic reasoning modules
(e.g. "decompose", "break into sub-problems", "use analogy"), ADAPTS
them to the specific task, then EXECUTES the adapted plan to answer.

Empirical claim (Zhou et al. arXiv:2402.03620): +32% over CoT, 10-40x
less compute than CoT-SC. Meta-reasoning primitive that composes with
other bodies.

Tier per ADR-026: all three stages take the same or different model
ids. Actor names: ``self_discover_select``,
``self_discover_adapt``, ``self_discover_execute``.
"""

from lab.bodies._archive.self_discover.body import (
    SelfDiscoverResult,
    self_discover,
)

__all__ = ["SelfDiscoverResult", "self_discover"]
