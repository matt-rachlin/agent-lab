"""Mixture-of-Agents body — layered proposer + aggregator (capped at 3 layers).

COMP-07 disposition: **unverifiable-by-construction**. Agreement among unverified
proposer text is *not* independent evidence, so consensus can never be promoted
to a verified trust state. The body still preserves each proposer's output under
its own actor (deterministic fan-in — parallel completion order can never change
actor-to-proposal binding), but the aggregate carries an explicit
``unavailable: consensus_is_not_verification`` verdict.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from lab.core.settings import get_settings
from lab.platform.agent_runtime import AgentResult, run_agent
from lab.platform.composition_evidence import (
    ActorIdentity,
    Envelope,
    EvidenceFamily,
    EvidenceItem,
)

#: COMP-07 machine-readable disposition. Read by the certification driver + the
#: exclusion-disposition test: MoA cannot reach ``result_trust=verified``.
COMP07_DISPOSITION = "unavailable: consensus_is_not_verification"

_PROPOSER_SYSTEM = """You are a proposer in a mixture-of-agents \
ensemble. Produce a complete answer to the user's prompt. Be \
substantive — your answer will be combined with proposals from other \
agents and re-synthesized. Skip preamble; output only the answer."""

_AGGREGATOR_SYSTEM = """You are an aggregator in a mixture-of-agents \
ensemble. You have received the user's prompt plus N candidate \
responses from independent proposers. Your job is to integrate the \
strongest parts of each into a single, coherent, accurate answer.

Do not simply concatenate. Identify points of agreement, resolve \
disagreements by reasoning about evidence, and drop weak or \
unsupported claims. The aggregated answer should be BETTER than any \
individual proposal. Skip preamble; output only the aggregated \
answer."""

_MAX_LAYERS_HARD_CAP = 3


@dataclass
class MoAResult:
    """Output of :func:`mixture_of_agents`."""

    final_answer: str
    layer_outputs: list[list[str]] = field(default_factory=list)
    layers_run: int = 0
    proposer_count: int = 0
    parse_failures: int = 0
    #: COMP-07: proposer→output actor binding, deterministic in ``proposer_models``
    #: order (index -> (actor, output)) for the LAST layer.
    proposals_by_actor: list[tuple[str, str]] = field(default_factory=list)
    #: COMP-07: aggregate evidence envelope with the explicit non-verifying
    #: consensus disposition. ``None`` only on the empty-pool early return.
    evidence: Envelope | None = None


def build_moa_evidence(*, final_answer: str, proposals_by_actor: list[tuple[str, str]]) -> Envelope:
    """Bind each proposer's output to its actor and stamp the non-verifying verdict.

    Every proposer contributes an ``ACTOR_IDENTITY`` item under its own actor
    (attribution survives regardless of completion order). The aggregate carries
    an ``UNAVAILABLE`` verdict whose reason is :data:`COMP07_DISPOSITION` — a
    majority vote is not an independent verifier verdict, so the envelope is
    never ``verified``.
    """
    env = Envelope.of(final_answer, actor="moa_aggregator")
    for actor, _output in proposals_by_actor:
        env = env.add(EvidenceItem.identity(ActorIdentity(actor=actor, role="proposer")))
    env = env.add(
        EvidenceItem.unavailable(
            EvidenceFamily.VERDICT,
            reason=COMP07_DISPOSITION,
            actor="moa_aggregator",
        )
    )
    return env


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


def _aggregator_user(prompt: str, proposals: list[str]) -> str:
    parts = [f"User prompt:\n{prompt}", "", "Candidate proposals:"]
    for idx, p in enumerate(proposals, start=1):
        parts.append(f"\n[Proposal {idx}]\n{p}")
    parts.append("\nProduce the aggregated answer.")
    return "\n".join(parts)


def mixture_of_agents(
    *,
    prompt: str,
    proposer_models: list[str],
    aggregator_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    layers: int = 2,
    max_parallel_proposers: int = 4,
    max_turns: int = 4,
    timeout: int = 90,
    litellm_key: str | None = None,
) -> MoAResult:
    """Run the Mixture-of-Agents pattern on ``prompt``.

    Layer-1 proposers run in parallel against ``prompt``. Layer-N>1
    proposers are given the layer-(N-1) aggregated answer as context
    and propose refinements; the layer-N aggregator integrates.
    ``layers`` is hard-capped at 3 (MARS / SPRT-debate findings — gains
    saturate past ~3-4 rounds).

    Returns :class:`MoAResult` with all per-layer proposer outputs plus
    the final aggregated answer. Parse failures (proposers returning
    empty text) are counted but do not abort the run.
    """
    settings = get_settings()
    key = litellm_key or settings.litellm_key
    layers = max(1, min(int(layers), _MAX_LAYERS_HARD_CAP))
    if not proposer_models:
        return MoAResult(
            final_answer="(empty proposer pool — no MoA layer to run)",
        )

    parse_failures = 0
    layer_outputs: list[list[str]] = []
    proposals_by_actor: list[tuple[str, str]] = []
    current_context = ""

    def _one_proposer(model: str, layer_idx: int) -> str:
        user_msg = (
            prompt
            if layer_idx == 0 or not current_context
            else (
                f"User prompt:\n{prompt}\n\n"
                f"Best-effort answer so far (refine, don't merely repeat):\n"
                f"-----\n{current_context}\n-----\n\nProduce your refined answer."
            )
        )
        res = run_agent(
            settings=settings,
            litellm_key=key,
            model=model,
            system=_PROPOSER_SYSTEM,
            user=user_msg,
            tools=[],
            actor=f"moa_proposer_layer{layer_idx}",
            max_turns=max_turns,
            max_tool_calls=max_turns,
            timeout=timeout,
        )
        return _final_assistant(res)

    for layer_idx in range(layers):
        # COMP-07: submit in parallel but collect results by the submission INDEX
        # so a proposal is always bound to the proposer that produced it — parallel
        # completion order can never detach actor identity from a proposal.
        with ThreadPoolExecutor(
            max_workers=max(1, min(max_parallel_proposers, len(proposer_models)))
        ) as pool:
            futures = {
                idx: pool.submit(_one_proposer, model, layer_idx)
                for idx, model in enumerate(proposer_models)
            }
            proposals = []
            for idx in range(len(proposer_models)):
                try:
                    text = futures[idx].result()
                except Exception:
                    text = ""
                if not text:
                    parse_failures += 1
                proposals.append(text or "(empty)")
        layer_outputs.append(proposals)
        # Actor-bound proposals for this layer (overwritten each layer; the last
        # layer's binding is surfaced on the result).
        proposals_by_actor = [
            (f"moa_proposer_layer{layer_idx}:{idx}:{model}", proposals[idx])
            for idx, model in enumerate(proposer_models)
        ]

        # Aggregate this layer's proposals into context for the next layer
        # (or as the final answer on the last layer).
        a_res = run_agent(
            settings=settings,
            litellm_key=key,
            model=aggregator_model,
            system=_AGGREGATOR_SYSTEM,
            user=_aggregator_user(prompt, proposals),
            tools=[],
            actor=f"moa_aggregator_layer{layer_idx}",
            max_turns=max_turns,
            max_tool_calls=max_turns,
            timeout=timeout,
        )
        current_context = _final_assistant(a_res)

    return MoAResult(
        final_answer=current_context,
        layer_outputs=layer_outputs,
        layers_run=layers,
        proposer_count=len(proposer_models),
        parse_failures=parse_failures,
        proposals_by_actor=proposals_by_actor,
        evidence=build_moa_evidence(
            final_answer=current_context, proposals_by_actor=proposals_by_actor
        ),
    )


__all__ = ["COMP07_DISPOSITION", "MoAResult", "build_moa_evidence", "mixture_of_agents"]
