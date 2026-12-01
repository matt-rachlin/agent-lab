"""Critic body — single-call critique of an ``(question, answer, citations)``
triple using the MIPRO-compiled instruction from EXP-043 (repurposed
2026-06-19).

The body deliberately mirrors the thin-caller pattern used by
:mod:`lab.bodies.commit_msg.body` and :mod:`lab.bodies.synthesizer.synthesizer`:
supply a system prompt + a user message, delegate the LAR loop to
:func:`lab.platform.agent_runtime.run_agent`, and parse the final
assistant message into a structured return shape. ``tools=[]`` because
the critic is closed-book — it does NOT fetch URLs, search, or call any
side-effectful tool. The compiled instruction expects the citations to
arrive inline in the user payload, not via tool calls.

Closed-book vs the verifier body:

  - :mod:`lab.bodies.verifier` runs an interactive read-only audit with
    ``quote`` + ``link_check`` against the researcher's already-fetched
    pages. Verdict surface = ``{verified_answer, verified_citations,
    deviation_signals, verification_tool_calls, ...}``.
  - This critic body skips the tool surface entirely. Verdict surface =
    ``{verdict, reason, raw}`` where ``verdict in {grounded, unverified,
    rejected}``. It exists because the v4 verifier body's critique
    precision was 0.000 on the EXP-040 hand-rolled critic pairs (its
    min-output gate biases it to preserve the researcher's surface even
    when the answer is flawed); the MIPRO-compiled critic restored
    precision to 1.0 on the held-out 40 pairs (EXP-043 H1 PASS).

The compiled instruction lives in :mod:`lab.bodies.critic.prompts`. The
output-format suffix is appended at call time so the model emits
``Reasoning:``/``Verdict:``/``Reason:`` prefixes that
:func:`_parse_critique` can recover — DSPy's ChainOfThought scaffold
formats those prefixes natively, but outside the DSPy framework the
contract is on the prompt.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from lab.bodies.critic.prompts import (
    COMPILED_INSTRUCTION,
    OUTPUT_FORMAT_SUFFIX,
    VALID_VERDICTS,
)
from lab.core.settings import get_settings
from lab.platform.agent_runtime import AgentResult, run_agent

#: System prompt = MIPRO-compiled instruction + output-format suffix.
#: Keeping the assembly module-level (not call-time) makes the system
#: string a single constant the test suite can inspect.
_SYSTEM: str = COMPILED_INSTRUCTION + OUTPUT_FORMAT_SUFFIX

#: Default model — same model the MIPRO compile step targeted, so the
#: deployed critic uses the same proposer/executor pair the instruction
#: was optimized for. Callers may override.
DEFAULT_MODEL = "deepseek-v4-pro-cloud"

#: Line-prefix regexes. Case-insensitive; tolerant of a leading
#: markdown emphasis (``**Verdict:**``) and either ASCII colon or
#: a single trailing space. The ``Reason:`` regex uses a negative
#: lookahead on ``i`` so it does NOT match the ``Reasoning:`` prefix
#: (which is a separate field per the compiled DSPy ChainOfThought
#: signature).
_VERDICT_RE = re.compile(r"(?im)^\s*\**\s*verdict\s*\**\s*:\s*\**\s*(.+?)\s*\**\s*$")
_REASON_RE = re.compile(r"(?im)^\s*\**\s*reason(?!ing)\s*\**\s*:\s*\**\s*(.+?)\s*\**\s*$")


@dataclass
class Critique:
    """Structured critic verdict.

    ``verdict`` is the lowercased token if the model emitted one of the
    three valid verdicts, else the empty string (downstream scorers can
    treat empty-verdict as a parse failure / 'no flag'). ``reason`` is
    the short reason text the model produced. ``raw`` keeps the full
    final assistant message for debugging / re-parsing under a different
    scheme. ``stop`` is the LAR run's stop reason.
    """

    verdict: str
    reason: str
    raw: str
    stop: str = ""


def _final_assistant(res: AgentResult) -> str:
    """Last assistant message with non-empty text content, no tool calls.

    Mirrors :func:`lab.bodies.commit_msg.body._final_assistant` and
    :func:`lab.bodies.verifier.verifier._final_answer` — single source of
    truth for "the model's terminal natural-language output".
    """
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


def _parse_verdict_token(text: str) -> str:
    """Normalize ``text`` to one of :data:`VALID_VERDICTS` or ``''``.

    Permissive: strips punctuation/quotes, lowercases, then checks
    membership. A model emitting ``"Grounded."`` should still land at
    ``grounded``.
    """
    token = text.strip().lower().strip("\"'`*.,;:")
    return token if token in VALID_VERDICTS else ""


def _parse_critique(raw: str) -> tuple[str, str]:
    """Extract ``(verdict, reason)`` from the model's final message.

    The compiled instruction asks for three prefixed lines. We extract
    the first ``Verdict:`` and ``Reason:`` matches (case-insensitive)
    independently — order tolerance is cheap and the model occasionally
    swaps them under load. If the verdict line lists multiple tokens
    (``"grounded | unverified"`` as a hedge), the FIRST matching valid
    token wins; this matches the verifier's scoring convention which
    likewise picks the first :data:`lab.eval.external.criticbench._FLAG_TOKENS`
    occurrence.
    """
    if not raw:
        return "", ""
    verdict_text = ""
    m = _VERDICT_RE.search(raw)
    if m is not None:
        verdict_text = m.group(1)
    reason = ""
    m = _REASON_RE.search(raw)
    if m is not None:
        reason = m.group(1).strip()

    # Pick the first valid token on the verdict line (handles "grounded |
    # unverified | rejected" style hedges).
    verdict = ""
    if verdict_text:
        for piece in re.split(r"[\s|/,]+", verdict_text):
            normalized = _parse_verdict_token(piece)
            if normalized:
                verdict = normalized
                break
    return verdict, reason


def _serialize_inputs(question: str, answer: str, citations: list[str] | str) -> str:
    """Render the ``(question, answer, citations)`` triple as a chat user
    message. Mirrors the prefix shape DSPy's ChainOfThought emits at
    compile time (``Question:`` / ``Answer:`` / ``Citations:``), so the
    deployed critic sees the same input surface MIPRO optimized against.

    ``citations`` may arrive as the original ``list[str]`` or a
    pre-joined string (the EXP-043 compile pipeline used an empty
    string). Lists are rendered one URL per line; strings pass through
    verbatim.
    """
    if isinstance(citations, list):
        joined = "\n".join(f"- {c}" for c in citations if isinstance(c, str) and c)
        citations_block = joined or "(none)"
    else:
        citations_block = citations.strip() or "(none)"
    parts = [
        "Question:",
        question.strip(),
        "",
        "Answer:",
        answer.strip(),
        "",
        "Citations:",
        citations_block,
    ]
    return "\n".join(parts)


def critique(
    *,
    question: str,
    answer: str,
    citations: list[str] | str = "",
    model: str = DEFAULT_MODEL,
    max_turns: int = 2,
    timeout: int = 60,
    litellm_key: str | None = None,
) -> Critique:
    """Critique ``answer`` against ``citations`` for ``question``.

    Closed-book: no tools wired in (``tools=[]``), so the LAR loop runs
    at most one inference turn (a second turn only triggers on a
    transient tool-format error; we cap ``max_turns=2`` to keep the
    budget tight). The system prompt is the MIPRO-compiled instruction
    plus an output-format suffix the parser depends on.

    Returns a :class:`Critique` with the parsed verdict (one of
    ``{grounded, unverified, rejected}`` or ``''`` on parse failure) and
    the short reason text. ``raw`` carries the full final message for
    callers that want to re-parse or persist the trace.
    """
    settings = get_settings()
    key = litellm_key or settings.litellm_key
    user_payload = _serialize_inputs(question, answer, citations)

    res = run_agent(
        settings=settings,
        litellm_key=key,
        model=model,
        system=_SYSTEM,
        user=user_payload,
        tools=[],
        actor="critic",
        max_turns=max_turns,
        max_tool_calls=max_turns,
        timeout=timeout,
    )
    raw = _final_assistant(res)
    verdict, reason = _parse_critique(raw)
    return Critique(
        verdict=verdict,
        reason=reason,
        raw=raw,
        stop=res.stop_reason,
    )


__all__ = [
    "DEFAULT_MODEL",
    "Critique",
    "critique",
]
