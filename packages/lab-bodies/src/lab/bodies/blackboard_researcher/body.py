"""Blackboard-researcher body — investigator + synthesizer + judge on a shared board.

COMP-10 disposition: **unverifiable-by-construction**. The current investigator is
given an empty tool list — it posts *questions / candidate sources*, not sourced
findings — and the judge grades board *adequacy* in prose, not source grounding.
Board entries preserve each author's actor identity, but the investigator's
evidence is explicitly ``UNAVAILABLE`` and the judge's prose "final" verdict can
NEVER upgrade the envelope to ``verified``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from lab.core.settings import get_settings
from lab.platform.agent_runtime import AgentResult, run_agent
from lab.platform.composition import (
    BlackboardEntry,
    BlackboardResult,
    blackboard,
)
from lab.platform.composition_evidence import (
    ActorIdentity,
    Envelope,
    EvidenceFamily,
    EvidenceItem,
)

#: COMP-10 machine-readable disposition.
COMP10_DISPOSITION = "unavailable: no_tool_investigator_posts_questions_not_sources"


def build_blackboard_evidence(*, final_answer: str, board: Sequence[BlackboardEntry]) -> Envelope:
    """Preserve board actor lineage + stamp the honest unverifiable disposition.

    - Each board entry contributes an ``ACTOR_IDENTITY`` item under its own
      author, so per-author lineage survives.
    - The investigator's evidence is recorded ``UNAVAILABLE`` (it posts
      questions, not sourced findings).
    - The verdict is ``UNAVAILABLE`` regardless of the judge's prose "final"
      decision — an adequacy judgment over unsourced board content is not
      source-grounded verification, so the envelope is never ``verified``.
    """
    env = Envelope.of(final_answer, actor="blackboard_synthesizer")
    seen_actors: set[str] = set()
    for entry in board:
        if entry.author and entry.author not in seen_actors:
            seen_actors.add(entry.author)
            env = env.add(EvidenceItem.identity(ActorIdentity(actor=entry.author, role="board")))
    env = env.add(
        EvidenceItem.unavailable(
            EvidenceFamily.SOURCE_SPAN,
            reason="investigator has no retrieval tools; it posts questions, not sourced evidence",
            actor="blackboard_investigator",
        ),
        EvidenceItem.unavailable(
            EvidenceFamily.VERDICT,
            reason=COMP10_DISPOSITION,
            actor="blackboard_judge",
        ),
    )
    return env


_INVESTIGATOR_SYSTEM = """You are an investigator on a shared blackboard \
research team. You read the current board (a chronological list of all \
prior entries from yourself and other specialists), and your job is to \
either (a) propose ONE more sub-question or candidate source worth \
investigating, OR (b) say "no further questions" if the board already \
covers the question.

Return EXACTLY one JSON object as your entire response:

{"action": "ask" | "stop", "content": "<single sub-question or empty>"}

Rules:
- Do not duplicate prior investigator entries — read the board first.
- Keep sub-questions concrete and answerable (one fact each).
- "stop" when the board has at least 2 investigator entries AND no \
obvious gaps in the synthesizer's interim answer."""

_SYNTHESIZER_SYSTEM = """You are a synthesizer on a shared blackboard \
research team. You read the current board and produce an INTERIM answer \
to the original question, integrating all investigator entries.

Return your answer as plain prose (no JSON). Cite specific investigator \
entries by their round index where you use them. Do not introduce \
claims that aren't supported by the board. If the board is empty or \
only contains the original question, say "(insufficient evidence yet)" \
and nothing else."""

_JUDGE_SYSTEM = """You are a judge on a shared blackboard research \
team. You read the current board, find the most recent synthesizer \
entry (an interim answer), and decide whether it is ready to ship as \
the FINAL answer.

Return EXACTLY one JSON object as your entire response:

{"verdict": "final" | "continue", "reason": "<one short sentence>"}

- "final" only when the synthesizer's interim answer is (a) supported by \
investigator entries, (b) not hedged with "insufficient evidence", and \
(c) reasonably complete. Be conservative — when in doubt, "continue".
- "continue" otherwise. The board grows another round.

If the most recent synthesizer entry says "(insufficient evidence yet)", \
always return "continue"."""

_JSON_OBJ_RE = re.compile(r"\{[\s\S]*\}")


@dataclass
class BlackboardAnswer:
    """Output of :func:`blackboard_research`."""

    final_answer: str
    rounds_run: int = 0
    board: list[BlackboardEntry] = field(default_factory=list)
    error: str | None = None
    error_actor: str | None = None
    #: COMP-10: evidence envelope — board actor lineage + explicit UNAVAILABLE
    #: source/verdict (judge prose never promotes to verified). ``None`` on error.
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


def _parse_json_obj(raw: str) -> dict[str, Any] | None:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    candidates = [text]
    m = _JSON_OBJ_RE.search(text)
    if m:
        candidates.append(m.group(0))
    for cand in candidates:
        try:
            obj = json.loads(cand)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(obj, dict):
            return obj
    return None


def _format_board(board: Sequence[BlackboardEntry], question: str) -> str:
    if not board:
        return f"Original question:\n{question}\n\n(board is empty)"
    parts = [f"Original question:\n{question}", "", "Board entries (chronological):"]
    for entry in board:
        marker = " [FINAL]" if entry.final else ""
        parts.append(
            f"- round {entry.round_index} | {entry.author} | {entry.key}{marker}\n  {entry.payload}"
        )
    return "\n".join(parts)


def blackboard_research(
    *,
    question: str,
    investigator_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    synthesizer_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    judge_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    max_rounds: int = 4,
    timeout: int = 90,
    litellm_key: str | None = None,
) -> BlackboardAnswer:
    """Run a blackboard composition on the research question.

    Three specialists (investigator / synthesizer / judge) take turns on
    a shared board for up to ``max_rounds`` rounds. The judge's "final"
    verdict short-circuits the run; otherwise the board grows another
    round. The synthesizer's most recent entry at termination is the
    final answer.

    Tier per ADR-026: each specialist takes an independent model id; the
    composition's effective authority is the union (ADR-014 §5). Common
    deployment pattern is cheap-local investigator + tier-1 cloud judge.
    """
    settings = get_settings()
    key = litellm_key or settings.litellm_key

    seed = [
        BlackboardEntry(
            author="user",
            round_index=-1,
            key="question",
            payload=question,
        )
    ]

    def _investigator(board: Sequence[BlackboardEntry], round_index: int) -> list[BlackboardEntry]:
        res = run_agent(
            settings=settings,
            litellm_key=key,
            model=investigator_model,
            system=_INVESTIGATOR_SYSTEM,
            user=_format_board(board, question) + "\n\nReturn the JSON action object.",
            tools=[],
            actor="blackboard_investigator",
            max_turns=2,
            max_tool_calls=2,
            timeout=timeout,
        )
        raw = _final_assistant(res)
        obj = _parse_json_obj(raw)
        if obj is None:
            return [
                BlackboardEntry(
                    author="(filled)",
                    round_index=-1,
                    key="investigator_parse_error",
                    payload=raw[:300],
                )
            ]
        action = str(obj.get("action") or "").lower()
        content = str(obj.get("content") or "").strip()
        if action == "stop" or not content:
            return [
                BlackboardEntry(
                    author="(filled)",
                    round_index=-1,
                    key="investigator_done",
                    payload="(no further questions)",
                )
            ]
        return [
            BlackboardEntry(
                author="(filled)",
                round_index=-1,
                key="investigator_question",
                payload=content,
            )
        ]

    def _synthesizer(board: Sequence[BlackboardEntry], round_index: int) -> list[BlackboardEntry]:
        res = run_agent(
            settings=settings,
            litellm_key=key,
            model=synthesizer_model,
            system=_SYNTHESIZER_SYSTEM,
            user=_format_board(board, question) + "\n\nWrite the interim answer (prose, no JSON).",
            tools=[],
            actor="blackboard_synthesizer",
            max_turns=2,
            max_tool_calls=2,
            timeout=timeout,
        )
        return [
            BlackboardEntry(
                author="(filled)",
                round_index=-1,
                key="synthesis",
                payload=_final_assistant(res),
            )
        ]

    def _judge(board: Sequence[BlackboardEntry], round_index: int) -> list[BlackboardEntry]:
        # Don't judge on the very first round — let the investigator +
        # synthesizer post at least once.
        if round_index == 0:
            return []
        res = run_agent(
            settings=settings,
            litellm_key=key,
            model=judge_model,
            system=_JUDGE_SYSTEM,
            user=_format_board(board, question) + "\n\nReturn the JSON verdict.",
            tools=[],
            actor="blackboard_judge",
            max_turns=2,
            max_tool_calls=2,
            timeout=timeout,
        )
        obj = _parse_json_obj(_final_assistant(res))
        if obj is None:
            return [
                BlackboardEntry(
                    author="(filled)",
                    round_index=-1,
                    key="judge_parse_error",
                    payload="(continue by default on parse failure)",
                )
            ]
        verdict = str(obj.get("verdict") or "").lower()
        reason = str(obj.get("reason") or "")
        if verdict == "final":
            # Promote the most recent synthesis to FINAL.
            last_synth = next(
                (e for e in reversed(board) if e.key == "synthesis"),
                None,
            )
            payload = (
                last_synth.payload
                if last_synth is not None
                else "(judge ruled final but no synthesis on board)"
            )
            return [
                BlackboardEntry(
                    author="(filled)",
                    round_index=-1,
                    key="final_answer",
                    payload=payload,
                    final=True,
                ),
                BlackboardEntry(
                    author="(filled)",
                    round_index=-1,
                    key="judge_verdict",
                    payload=f"final: {reason}",
                ),
            ]
        return [
            BlackboardEntry(
                author="(filled)",
                round_index=-1,
                key="judge_verdict",
                payload=f"continue: {reason}",
            )
        ]

    result: BlackboardResult = blackboard(
        {
            "investigator": _investigator,
            "synthesizer": _synthesizer,
            "judge": _judge,
        },
        max_rounds=max_rounds,
        seed_entries=seed,
    )

    if not result.ok:
        return BlackboardAnswer(
            final_answer="",
            rounds_run=result.rounds_run,
            board=result.board,
            error=result.error,
            error_actor=result.error_actor,
        )

    # Final answer: explicit FINAL entry, or last synthesis if no judge ruled.
    if result.final_entry is not None:
        final = result.final_entry.payload
    else:
        last_synth = next(
            (e for e in reversed(result.board) if e.key == "synthesis"),
            None,
        )
        final = last_synth.payload if last_synth is not None else ""
    return BlackboardAnswer(
        final_answer=str(final),
        rounds_run=result.rounds_run,
        board=result.board,
        evidence=build_blackboard_evidence(final_answer=str(final), board=result.board),
    )


__all__ = [
    "COMP10_DISPOSITION",
    "BlackboardAnswer",
    "blackboard_research",
    "build_blackboard_evidence",
]
