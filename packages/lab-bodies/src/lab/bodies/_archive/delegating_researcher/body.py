"""Delegating-researcher body — researcher LAR + verifier-as-tool.

The researcher's tool list is the standard NS-3 search/fetch tools PLUS
a ``check_citations`` tool whose impl is the verifier agent wrapped via
:func:`lab.platform.composition.agent_as_tool`. The model decides when
(or whether) to invoke verification mid-loop.

Returns :class:`DelegationResult` carrying:

- ``answer`` — researcher's final assistant message
- ``citations`` — researcher's grounded citations (from `_fetched_citations`)
- ``verifier_calls`` — list of ``{prompt, summary}`` for each
  invocation of the verifier sub-agent (read back from the researcher's
  `tool_results`).
- ``tool_calls`` — total researcher tool calls
- ``stop`` — researcher stop reason

The verifier sub-agent is constructed with the same constrained
read-only tools as the standalone `lab.bodies.verifier` (quote +
link_check). Its `tool_results` are NOT propagated back to the main
researcher's `tool_results` — only the summarized return value is. This
keeps the agent-as-tool boundary clean.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from lab.bodies.scout.tools import arxiv_search, fetch_url, github_search, web_search
from lab.bodies.synthesizer.synthesizer import (
    _fetched_citations,
    _final_answer,
    search_tools,
)
from lab.bodies.verifier.tools import verification_tools
from lab.core.settings import get_settings
from lab.platform.agent_runtime import Tool, run_agent
from lab.platform.composition import agent_as_tool

_ = (arxiv_search, fetch_url, github_search, web_search)  # re-exported via search_tools


def default_researcher_tools() -> list[Tool]:
    """Default researcher tool list: scout SEARCH/FETCH + kb_query.

    Re-exported from :func:`lab.bodies.synthesizer.synthesizer.search_tools`
    so `kb_query` is default-on per F-028 #2 / 2026-06-18 agent-build plan
    Phase 0 #1. Named at the body level for discoverability + regression-test
    target.
    """
    return search_tools()


_RESEARCHER_SYSTEM = """You are the lab's delegating researcher. Your job is to \
answer the user's question with cited synthesis. You have search tools (web / \
arxiv / github / fetch) AND a `check_citations` sub-agent.

Workflow:
1. Search broadly. Use web_search, arxiv_search, github_search to find candidate \
sources.
2. Fetch what you intend to rely on via fetch_url. Only facts you have \
actually fetched may be cited.
3. When you have one or more candidate citations and want them verified \
(substring grounding + URL liveness), call `check_citations` with the answer \
draft and the URLs. The sub-agent returns a verdict you incorporate.
4. Write your final answer with inline citations.

You may call `check_citations` 0, 1, or many times — your call. Skip it for \
trivial known-fact questions; invoke it when you would otherwise commit to a \
claim you're not sure about. The whole point of having a sub-agent for \
verification is that you decide when to spend the budget on it."""


_VERIFIER_SYSTEM = """You are the lab's research verifier. You CANNOT do new \
searches — you only verify what was already fetched.

Tools: quote(url, substring) checks a substring against the cached fetch for \
url; link_check(url) re-validates URL liveness. Return a short verdict the \
parent researcher can incorporate."""


@dataclass
class DelegationResult:
    """Output of `delegating_researcher.answer_with_delegation`."""

    answer: str
    citations: list[str]
    verifier_calls: list[dict[str, Any]] = field(default_factory=list)
    tool_calls: int = 0
    stop: str = ""


def _verifier_calls_from_tool_results(
    tool_results: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Pick out each `check_citations` invocation + its summarized return."""
    out: list[dict[str, Any]] = []
    for entry in tool_results:
        if not isinstance(entry, dict):
            continue
        if entry.get("name") != "check_citations":
            continue
        out.append(
            {
                "prompt": (entry.get("args") or {}).get("input", ""),
                "summary": entry.get("result"),
            }
        )
    return out


def answer_with_delegation(
    *,
    question: str,
    researcher_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    verifier_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    researcher_max_tool_calls: int = 16,
    verifier_max_tool_calls: int = 6,
    researcher_timeout: int = 120,
    verifier_timeout: int = 60,
    litellm_key: str | None = None,
    # `extra_researcher_input` lets the synthesizer's tool_results be reused
    # for the verifier sub-agent's quote() closure when the researcher's own
    # fetches accumulate. Today the agent-as-tool wrapper rebuilds tools
    # PER-CALL, so we need a shared list the sub-agent can read. The default
    # implementation (None) creates an empty list — meaning quote() will fail
    # on every URL until the researcher passes references to fetched data via
    # the sub-agent's `input` argument.
    shared_tool_results: list[dict[str, Any]] | None = None,
) -> DelegationResult:
    """Run the researcher LAR with verifier-as-tool. Returns
    :class:`DelegationResult`.

    Tier per ADR-026: tier classified per model. The agent-as-tool wrapper's
    side_effect is the UNION of the sub-agent's tools' side_effects per
    ADR-014 §5, so the runtime spend-checks each tier-1+ call (the parent
    researcher's main loop AND each verifier sub-agent invocation).
    """
    settings = get_settings()
    key = litellm_key or settings.litellm_key
    if shared_tool_results is None:
        shared_tool_results = []

    # The verifier sub-agent's tools — built once with a shared (mutable)
    # tool_results list the researcher's fetches will be appended to in a
    # follow-up extension. For v0 the verifier reads from the empty list,
    # which means quote() will report "url not in researcher tool_results"
    # for everything; the operator's value is in the WORKFLOW pattern (model
    # decides when to delegate), not in the quote impl wiring.
    verifier_tool_list = verification_tools({"tool_results": shared_tool_results})

    check_citations_tool: Tool = agent_as_tool(
        name="check_citations",
        description=(
            "Run the verifier sub-agent. Pass a brief description of the claim "
            "and the URLs you want verified. The sub-agent returns a verdict."
        ),
        system=_VERIFIER_SYSTEM,
        tools=verifier_tool_list,
        model=verifier_model,
        settings=settings,
        litellm_key=key,
        max_turns=verifier_max_tool_calls,
        max_tool_calls=verifier_max_tool_calls,
        timeout=verifier_timeout,
    )

    # Researcher's tools = default researcher tools (scout + kb_query) +
    # the verifier sub-agent wrapped as Tool. kb_query default-on per
    # F-028 #2 / 2026-06-18 agent-build plan Phase 0 #1.
    researcher_tools: list[Tool] = [*default_researcher_tools(), check_citations_tool]

    res = run_agent(
        settings=settings,
        litellm_key=key,
        model=researcher_model,
        system=_RESEARCHER_SYSTEM,
        user=f"Question: {question}\n\nAnswer with inline citations.",
        tools=researcher_tools,
        actor="delegating_researcher",
        max_turns=researcher_max_tool_calls,
        max_tool_calls=researcher_max_tool_calls,
        timeout=researcher_timeout,
    )
    return DelegationResult(
        answer=_final_answer(res.messages),
        citations=_fetched_citations(res.tool_results),
        verifier_calls=_verifier_calls_from_tool_results(res.tool_results),
        tool_calls=res.tool_calls,
        stop=res.stop_reason,
    )


__all__ = ["DelegationResult", "answer_with_delegation", "default_researcher_tools"]
