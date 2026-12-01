"""Reflective-writer body — write → critique → revise loop (ADR-014 §4).

Two toolless LARs in a cycle:

1. Writer drafts prose for the task.
2. Critic returns a JSON object ``{"satisfied": bool, "feedback": str}``.
3. If satisfied: done. Else: writer revises with the critic's feedback
   in the user message; repeat.

Cap at ``max_revisions``. The final ``ReflectionResult`` carries every
intermediate draft + critique so callers can inspect the revision
trajectory (the diagnostic surface that makes this body deployable —
the user can see WHY the critic kept rejecting).

JSON parsing is tolerant: the critic may emit fenced or unfenced JSON,
or fall back to prose. When parse fails we treat the critique as
"satisfied=False with the prose as feedback" — the safer default
(another revision is cheap; a bad parse silently accepting a draft is
not).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from lab.bodies.synthesizer.synthesizer import kb_query_tool
from lab.core.settings import get_settings
from lab.platform.agent_runtime import AgentResult, Tool, run_agent


def default_writer_tools() -> list[Tool]:
    """Default tool list for the writer LAR.

    Currently `kb_query` only — gives the writer a deterministic lookup
    into the lab's own KBs (charter, findings, runbooks) when drafting
    findings / ADRs / runbook prose. Side-effect: read. F-028 #2 /
    2026-06-18 agent-build plan Phase 0 #1.
    """
    return [kb_query_tool()]


_WRITER_SYSTEM_DEFAULT = """You are the lab's writer. Produce a complete, \
polished draft of whatever the user asks for. Be concrete and specific. \
Skip preamble. End the response with the draft itself — no postscript, no \
metacommentary, no "let me know if you'd like..." trailer."""

_CRITIC_SYSTEM_DEFAULT = """You are the lab's editorial critic. The user \
will show you (a) the writing task and (b) the writer's current draft. \
Your job is to decide whether the draft is good enough to ship.

Return EXACTLY this JSON object as your entire response — no markdown \
fence, no prose, just the JSON:

{"satisfied": <true|false>, "feedback": "<short critique or empty>"}

- `satisfied: true` only when the draft is ready to ship. Be honest but \
not picky — minor stylistic preferences are not grounds for refusal.
- `satisfied: false` when the draft has a real defect: wrong, missing a \
required section, internally contradictory, off-topic, factually \
suspect, or so unclear the reader couldn't act on it.
- `feedback` is one or two sentences naming the SPECIFIC defect the \
writer should fix in the revision. Empty string when satisfied."""

_JSON_OBJECT_RE = re.compile(r"\{[\s\S]*?\}")


@dataclass
class CritiqueRound:
    """One iteration of the write→critique cycle."""

    iteration: int
    draft: str
    critique_raw: str
    satisfied: bool
    feedback: str
    parse_ok: bool


@dataclass
class ReflectionResult:
    """Output of :func:`reflective_write`."""

    final_draft: str
    iterations: int
    satisfied: bool
    rounds: list[CritiqueRound] = field(default_factory=list)
    writer_tool_calls: int = 0
    critic_tool_calls: int = 0
    stop: str = ""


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


def _parse_critique(raw: str) -> tuple[bool, str, bool]:
    """Return ``(satisfied, feedback, parse_ok)``.

    Tolerant of fenced JSON, leading/trailing prose, and bare strings.
    On total parse failure: ``(False, raw[:500], False)`` — fail-closed.
    """
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    candidates: list[str] = [text]
    match = _JSON_OBJECT_RE.search(text)
    if match:
        candidates.append(match.group(0))
    for cand in candidates:
        try:
            obj = json.loads(cand)
        except (json.JSONDecodeError, ValueError):
            continue
        if not isinstance(obj, dict):
            continue
        satisfied = bool(obj.get("satisfied", False))
        feedback = str(obj.get("feedback") or "")
        return satisfied, feedback, True
    return False, raw[:500], False


def _revision_prompt(
    *,
    task: str,
    previous_draft: str,
    feedback: str,
    iteration: int,
) -> str:
    return (
        f"Task:\n{task}\n\n"
        f"Your previous draft (revision {iteration - 1}):\n"
        f"-----\n{previous_draft}\n-----\n\n"
        f"The critic's feedback:\n{feedback}\n\n"
        "Address the feedback. Return the full revised draft — not a diff, "
        "not a changelog, just the new draft."
    )


def _critic_prompt(*, task: str, draft: str) -> str:
    return (
        f"Task:\n{task}\n\n"
        f"Draft to evaluate:\n-----\n{draft}\n-----\n\n"
        "Return the JSON verdict object."
    )


def reflective_write(
    *,
    task: str,
    writer_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    critic_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    max_revisions: int = 3,
    writer_max_turns: int = 4,
    critic_max_turns: int = 2,
    writer_timeout: int = 90,
    critic_timeout: int = 60,
    writer_system: str | None = None,
    critic_system: str | None = None,
    litellm_key: str | None = None,
    apply_critic: bool = True,
) -> ReflectionResult:
    """Write ``task``, critique, revise until satisfied or budget hit.

    Returns :class:`ReflectionResult` with the final draft, the satisfied
    flag, and every intermediate round. ``max_revisions=0`` means "draft
    once, critique once, return whatever came out" — the lower bound of
    the loop (still useful: caller gets a critic verdict for free).

    Tier per ADR-026: writer and critic are scored separately by
    ``classify_tier(model)``. Mixing tiers across the loop is supported
    — the cheap-draft + strong-critic pattern is the natural way to
    use cloud reasoning without paying for the bulk-token writer.

    ``apply_critic`` is the **EXP-031 no-refine control flag**. When
    False, the body returns the writer's single-shot draft without
    invoking the critic at all (no critique, no revision). Per
    Huang et al. 2024 (arXiv:2310.01798), Olausson et al. ICLR'24
    "Is Self-Repair a Silver Bullet?" (arXiv:2306.09896), Zhang et
    al. arXiv:2412.14959, and the Snorkel 2025 visual-reasoning
    stress test, intrinsic Self-Refine is **net-negative on
    correctness** for functional/reasoning outputs without an
    externally-grounded verifier — Snorkel measured 98.1% → 56.9%
    after 5 self-critique loops. Use ``apply_critic=False`` as the
    control arm for EXP-031 measuring whether the critic loop helps
    or hurts on the lab's task suite. Default remains True for
    backwards compatibility on stylistic/prose tasks where the loop
    is empirically defensible.
    """
    settings = get_settings()
    key = litellm_key or settings.litellm_key
    w_sys = writer_system or _WRITER_SYSTEM_DEFAULT
    c_sys = critic_system or _CRITIC_SYSTEM_DEFAULT

    rounds: list[CritiqueRound] = []
    total_writer_calls = 0
    total_critic_calls = 0
    last_stop = ""

    if not apply_critic:
        # EXP-031 control arm: single-shot draft, no critic, no revisions.
        # The result still ships through ReflectionResult so callers can
        # compare with-critic vs without-critic on identical machinery.
        w_res = run_agent(
            settings=settings,
            litellm_key=key,
            model=writer_model,
            system=w_sys,
            user=task,
            tools=default_writer_tools(),
            actor="reflective_writer",
            max_turns=writer_max_turns,
            max_tool_calls=writer_max_turns,
            timeout=writer_timeout,
            force_final_message=True,
        )
        draft = _final_assistant(w_res)
        rounds.append(
            CritiqueRound(
                iteration=0,
                draft=draft,
                critique_raw="(critic skipped: apply_critic=False)",
                satisfied=True,
                feedback="",
                parse_ok=True,
            )
        )
        return ReflectionResult(
            final_draft=draft,
            iterations=1,
            satisfied=True,
            rounds=rounds,
            writer_tool_calls=w_res.tool_calls,
            critic_tool_calls=0,
            stop=w_res.stop_reason,
        )

    writer_user: str = task
    current_draft = ""
    for iteration in range(max_revisions + 1):
        w_res = run_agent(
            settings=settings,
            litellm_key=key,
            model=writer_model,
            system=w_sys,
            user=writer_user,
            tools=default_writer_tools(),
            actor="reflective_writer",
            max_turns=writer_max_turns,
            max_tool_calls=writer_max_turns,
            timeout=writer_timeout,
            force_final_message=True,
        )
        total_writer_calls += w_res.tool_calls
        last_stop = w_res.stop_reason
        current_draft = _final_assistant(w_res)

        c_res = run_agent(
            settings=settings,
            litellm_key=key,
            model=critic_model,
            system=c_sys,
            user=_critic_prompt(task=task, draft=current_draft),
            tools=[],
            actor="reflective_writer_critic",
            max_turns=critic_max_turns,
            max_tool_calls=critic_max_turns,
            timeout=critic_timeout,
        )
        total_critic_calls += c_res.tool_calls
        critique_raw = _final_assistant(c_res)
        satisfied, feedback, parse_ok = _parse_critique(critique_raw)

        rounds.append(
            CritiqueRound(
                iteration=iteration,
                draft=current_draft,
                critique_raw=critique_raw,
                satisfied=satisfied,
                feedback=feedback,
                parse_ok=parse_ok,
            )
        )
        if satisfied:
            break
        if iteration >= max_revisions:
            break
        writer_user = _revision_prompt(
            task=task,
            previous_draft=current_draft,
            feedback=feedback or "(no specific feedback returned)",
            iteration=iteration + 1,
        )

    final_satisfied = rounds[-1].satisfied if rounds else False
    return ReflectionResult(
        final_draft=current_draft,
        iterations=len(rounds),
        satisfied=final_satisfied,
        rounds=rounds,
        writer_tool_calls=total_writer_calls,
        critic_tool_calls=total_critic_calls,
        stop=last_stop,
    )


__all__ = ["CritiqueRound", "ReflectionResult", "default_writer_tools", "reflective_write"]
