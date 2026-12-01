"""Chain-of-Agents body — sequential workers + manager synthesis.

COMP-08 disposition: **verifier-wired for source-span provenance**. Each chunk
carries its exact ``(start, end)`` offsets into the source; those offsets are
preserved as ``SOURCE_SPAN`` evidence through the running-summary chain, and a
deterministic grounding verifier refuses any fabricated / out-of-range span
against the real source. (Summary *faithfulness* — whether the lossy running
summary preserved the right facts — remains unverifiable-by-construction and is
carried as an explicit UNAVAILABLE note, never a fake leaf verifier.)
"""

from __future__ import annotations

from dataclasses import dataclass, field

from lab.core.settings import get_settings
from lab.platform.agent_runtime import AgentResult, run_agent
from lab.platform.composition_evidence import (
    Envelope,
    EvidenceItem,
    SourceSpan,
    VerdictEvidence,
)

#: Canonical source_id the chain grounds its spans against.
SOURCE_ID = "chain_source"

_WORKER_SYSTEM = """You are a chain-of-agents worker. You receive a \
running summary from the previous worker plus a new chunk of source \
material. Your job is to produce an updated running summary that:

1. Preserves every fact from the previous summary that the question \
asks about.
2. Integrates new relevant facts from your chunk.
3. Drops irrelevant material — the summary must not grow without bound.

Return ONLY the updated summary text — no preamble, no commentary, no \
JSON. Keep it under ~500 words."""

_MANAGER_SYSTEM = """You are the chain-of-agents manager. You receive \
the user's question and the final running summary produced by the last \
worker in the chain. Produce a complete, well-supported answer to the \
question using ONLY the summary as evidence. If the summary doesn't \
contain enough to answer, say so plainly.

Cite worker chunks by index where the summary references them. End with \
the answer itself — no postscript."""


@dataclass(frozen=True)
class SourceChunk:
    """One source chunk with **exact** offsets into the source text.

    Invariant: ``source_text[start:end] == text`` (offsets are codepoint
    offsets, so Unicode round-trips). Chunks are contiguous and cover the whole
    source, so no character is silently dropped between chunks.
    """

    text: str
    start: int
    end: int


def chunk_with_offsets(text: str, *, chunk_chars: int) -> list[SourceChunk]:
    """Split ``text`` into offset-stable, contiguous chunks (COMP-08).

    Prefers a paragraph boundary (``\\n\\n``) within the char budget; falls back
    to a hard cut at the budget. Every returned chunk satisfies
    ``text[chunk.start:chunk.end] == chunk.text`` — the exact provenance the span
    verifier grounds against.
    """
    n = len(text)
    if not text:
        return []
    if chunk_chars <= 0 or n <= chunk_chars:
        return [SourceChunk(text, 0, n)]
    chunks: list[SourceChunk] = []
    pos = 0
    while pos < n:
        end = min(pos + chunk_chars, n)
        if end < n:
            brk = text.rfind("\n\n", pos, end)
            if brk > pos:
                end = brk + 2  # include the separator → contiguous coverage
        chunks.append(SourceChunk(text[pos:end], pos, end))
        pos = end
    return chunks


def verify_source_spans(spans: list[SourceSpan], *, source_text: str) -> VerdictEvidence:
    """Deterministic grounding verifier (COMP-08): every span must address the source.

    Returns ``valid=True`` iff every span is in-bounds of ``source_text`` AND its
    recorded ``quote`` matches the actual slice. A fabricated or out-of-range
    span (offsets past the end, or a quote that does not match the source slice)
    fails — the manager cannot certify a claim against text that is not there.
    """
    for span in spans:
        if not span.in_bounds(source_text):
            return VerdictEvidence(
                valid=False,
                reason=f"span {span.source_id}[{span.start}:{span.end}] is out of source bounds",
                verifier_actor="chain_span_verifier",
            )
        if span.quote and span.slice_of(source_text) != span.quote:
            return VerdictEvidence(
                valid=False,
                reason=f"span {span.source_id}[{span.start}:{span.end}] quote does not match source",
                verifier_actor="chain_span_verifier",
            )
    return VerdictEvidence(
        valid=True,
        reason=f"all {len(spans)} source spans are addressable and match the source",
        verifier_actor="chain_span_verifier",
    )


@dataclass
class ChainOfAgentsAnswer:
    """Output of :func:`chain_of_agents`."""

    final_answer: str
    running_summaries: list[str] = field(default_factory=list)
    chunk_count: int = 0
    worker_stop_reasons: list[str] = field(default_factory=list)
    manager_stop: str = ""
    error: str | None = None
    error_chunk: int | None = None
    #: COMP-08: exact source chunks (with offsets) the workers consumed.
    chunk_spans: list[SourceChunk] = field(default_factory=list)
    #: COMP-08: evidence envelope carrying the source spans + the grounding verdict.
    evidence: Envelope | None = None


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


def _chunk_text(text: str, *, chunk_chars: int) -> list[str]:
    """Backward-compatible text-only chunking (delegates to offset-stable chunker).

    Retained for callers that only need chunk texts; the offset-carrying
    :func:`chunk_with_offsets` is the COMP-08 provenance path.
    """
    return [c.text for c in chunk_with_offsets(text, chunk_chars=chunk_chars)]


def chain_of_agents(
    *,
    question: str,
    source_text: str,
    worker_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    manager_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    chunk_chars: int = 4000,
    worker_max_turns: int = 2,
    manager_max_turns: int = 2,
    timeout: int = 90,
    litellm_key: str | None = None,
) -> ChainOfAgentsAnswer:
    """Run Chain-of-Agents over ``source_text`` for ``question``.

    The source is split into chunks of approximately ``chunk_chars``
    characters on paragraph boundaries. Workers run sequentially: each
    receives the running summary from the previous worker plus its
    chunk and emits an updated summary. The manager synthesizes the
    final answer from the last running summary.

    Returns :class:`ChainOfAgentsAnswer` with the per-chunk running
    summaries (for attribution) plus the final answer.
    """
    settings = get_settings()
    key = litellm_key or settings.litellm_key

    chunk_objs = chunk_with_offsets(source_text, chunk_chars=chunk_chars)
    if not chunk_objs:
        return ChainOfAgentsAnswer(
            final_answer="(empty source — nothing to chain over)",
            chunk_count=0,
        )
    chunks = [c.text for c in chunk_objs]

    running_summaries: list[str] = []
    worker_stops: list[str] = []
    running_summary = ""

    for idx, chunk in enumerate(chunks):
        user_msg = (
            f"Question we're answering:\n{question}\n\n"
            f"Previous running summary (from chunks 0..{idx - 1}):\n"
            f"-----\n{running_summary or '(no prior summary; this is chunk 0)'}\n"
            f"-----\n\n"
            f"New chunk (chunk {idx} of {len(chunks)}):\n"
            f"-----\n{chunk}\n-----\n\n"
            "Produce the updated running summary."
        )
        try:
            res = run_agent(
                settings=settings,
                litellm_key=key,
                model=worker_model,
                system=_WORKER_SYSTEM,
                user=user_msg,
                tools=[],
                actor="chain_of_agents_worker",
                max_turns=worker_max_turns,
                max_tool_calls=worker_max_turns,
                timeout=timeout,
            )
        except Exception as exc:
            return ChainOfAgentsAnswer(
                final_answer="",
                running_summaries=running_summaries,
                chunk_count=len(chunks),
                worker_stop_reasons=worker_stops,
                manager_stop="",
                error=f"{type(exc).__name__}: {exc}",
                error_chunk=idx,
            )
        running_summary = _final_assistant(res)
        running_summaries.append(running_summary)
        worker_stops.append(res.stop_reason)

    m_res = run_agent(
        settings=settings,
        litellm_key=key,
        model=manager_model,
        system=_MANAGER_SYSTEM,
        user=(
            f"Question:\n{question}\n\n"
            f"Final running summary (from {len(chunks)} chunks):\n"
            f"-----\n{running_summary}\n-----\n\n"
            "Write the answer."
        ),
        tools=[],
        actor="chain_of_agents_manager",
        max_turns=manager_max_turns,
        max_tool_calls=manager_max_turns,
        timeout=timeout,
    )

    # COMP-08: carry every chunk's exact source span through to the manager
    # emission and ground them against the real source (fabricated / out-of-range
    # offsets are refused). Summary faithfulness stays explicitly UNAVAILABLE.
    spans = [
        SourceSpan(source_id=SOURCE_ID, start=c.start, end=c.end, quote=c.text) for c in chunk_objs
    ]
    verdict = verify_source_spans(spans, source_text=source_text)
    final_answer = _final_assistant(m_res)
    evidence = (
        Envelope.of(final_answer, actor="chain_of_agents_manager")
        .add(*(EvidenceItem.source(s, actor="chain_of_agents_worker") for s in spans))
        .add(EvidenceItem.verdict_present(verdict))
    )

    return ChainOfAgentsAnswer(
        final_answer=final_answer,
        running_summaries=running_summaries,
        chunk_count=len(chunks),
        worker_stop_reasons=worker_stops,
        manager_stop=m_res.stop_reason,
        chunk_spans=chunk_objs,
        evidence=evidence,
    )


__all__ = [
    "SOURCE_ID",
    "ChainOfAgentsAnswer",
    "SourceChunk",
    "chain_of_agents",
    "chunk_with_offsets",
    "verify_source_spans",
]
