"""lab.bodies.delegating_researcher — verifier-as-tool (ADR-014 §1 in production).

First production use of :func:`lab.platform.composition.agent_as_tool`.
The researcher's LAR gets the synthesizer's search/fetch tools PLUS a
``check_citations`` tool whose impl is a verifier sub-agent. The model
decides WHEN to invoke citation-checking (vs the static `pipeline()`
where verifier always runs after researcher).

Dynamic composition: the researcher might decide its answer needs no
verification (trivial known facts) and skip the call — saving cost and
latency. Or it might call the verifier multiple times mid-loop after
each new fetched source.

Tier per ADR-026: the agent_as_tool composition's effective authority
is the UNION of all sub-tools' side_effects, so the runner spend-checks
the worst-case tier across (search tools, fetch_url, check_citations).
"""

from lab.bodies._archive.delegating_researcher.body import (
    DelegationResult,
    answer_with_delegation,
)

__all__ = ["DelegationResult", "answer_with_delegation"]
