"""Supervisor body — decompose / dispatch / aggregate (ADR-014 §3).

Three logical stages composed in plain Python around three toolless
LARs (well, two toolless LARs plus the dispatcher, which is pure
Python). The specialists themselves can be ANY callable — including
the other multi-agent bodies — so this body composes the existing
deployable set rather than introducing a parallel architecture.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from lab.core.settings import get_settings
from lab.platform.agent_runtime import AgentResult, run_agent
from lab.platform.composition_evidence import (
    Envelope,
    EvidenceFamily,
    EvidenceItem,
    VerdictEvidence,
)

#: COMP-06 disposition. Supervisor is verifier-*wireable*: it preserves each
#: specialist's evidence envelope through fan-in without cross-binding, and
#: surfaces a final verdict when the caller supplies a real ``final_verifier``.
#: Absent that verifier — and for any specialist that returns a bare legacy
#: string — the aggregate is honestly UNAVAILABLE, never silently verified.
COMP06_DISPOSITION = "verifier_wired_when_final_verifier_supplied"

#: Type of a specialist's return: legacy bare ``str`` OR an evidence Envelope.
SpecialistOutput = str | Envelope

_DECOMPOSER_SYSTEM = """You are the lab's planning supervisor. The user \
brings a non-trivial task; you decompose it into a small list of \
self-contained sub-tasks, each labeled with WHICH specialist should \
handle it.

You will be told the available specialists by name. Use ONLY those names.

Return EXACTLY one JSON object as your entire response — no markdown \
fence, no prose, no preamble:

{"sub_tasks": [
  {"specialist": "<one of the available names>",
   "sub_task": "<self-contained task for that specialist>"},
  ...
]}

Rules:
- 1 to 6 sub-tasks. Fewer is better if the task doesn't need decomposition.
- Each `sub_task` must be self-contained: the specialist will receive ONLY \
that string + its own system prompt. It cannot see the original task or \
other sub-tasks.
- Don't invent specialists. If the available list doesn't fit, write a \
single sub-task addressed to the closest specialist with a note in the \
sub_task string.
- Order matters: list dependencies first (e.g., research before write)."""

_AGGREGATOR_SYSTEM = """You are the lab's synthesis agent. You receive \
the user's original task plus the output of each specialist sub-task. \
Write the unified final answer the user actually wanted.

Be concrete. Don't introduce uncited claims. If a specialist failed \
(its output starts with "[error]"), say so plainly and proceed with \
what you have. Skip preamble. End with the answer itself."""

_JSON_OBJECT_RE = re.compile(r"\{[\s\S]*\}")


@dataclass
class SubTaskResult:
    """One specialist's contribution."""

    specialist: str
    sub_task: str
    output: str
    ok: bool
    error: str | None = None
    #: COMP-06: the specialist's evidence envelope when it returned one; ``None``
    #: for a legacy bare-string specialist (whose evidence is UNAVAILABLE).
    evidence: Envelope | None = None


@dataclass
class SupervisorPlan:
    """The decomposer's plan, surfaced for inspection."""

    sub_tasks: list[dict[str, str]] = field(default_factory=list)
    parse_ok: bool = True
    raw: str = ""


@dataclass
class SupervisorResult:
    """Final output of `supervise`."""

    final_answer: str
    plan: SupervisorPlan
    sub_results: list[SubTaskResult] = field(default_factory=list)
    decomposer_stop: str = ""
    aggregator_stop: str = ""
    #: COMP-06: fan-in evidence envelope — each specialist's evidence preserved
    #: (actor-bound, no cross-binding) plus the final verdict state. ``None``
    #: until :func:`supervise` builds it (always built when the body runs).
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


def _parse_plan(raw: str, available: list[str]) -> SupervisorPlan:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    candidates = [text]
    match = _JSON_OBJECT_RE.search(text)
    if match:
        candidates.append(match.group(0))
    avail_set = set(available)
    for cand in candidates:
        try:
            obj = json.loads(cand)
        except (json.JSONDecodeError, ValueError):
            continue
        if not isinstance(obj, dict):
            continue
        sub_tasks_raw = obj.get("sub_tasks")
        if not isinstance(sub_tasks_raw, list):
            continue
        clean: list[dict[str, str]] = []
        for entry in sub_tasks_raw:
            if not isinstance(entry, dict):
                continue
            specialist = str(entry.get("specialist") or "").strip()
            sub_task = str(entry.get("sub_task") or "").strip()
            if not specialist or not sub_task:
                continue
            if specialist not in avail_set:
                continue
            clean.append({"specialist": specialist, "sub_task": sub_task})
        if clean:
            return SupervisorPlan(sub_tasks=clean[:6], parse_ok=True, raw=raw)
    return SupervisorPlan(sub_tasks=[], parse_ok=False, raw=raw)


def _decomposer_user_message(*, task: str, available: list[str]) -> str:
    return (
        f"Available specialists: {', '.join(available)}\n\nTask:\n{task}\n\nReturn the JSON plan."
    )


def _aggregator_user_message(*, task: str, sub_results: list[SubTaskResult]) -> str:
    parts = [f"Original task:\n{task}", "", "Specialist outputs:"]
    for idx, sr in enumerate(sub_results, start=1):
        status = "ok" if sr.ok else f"error: {sr.error}"
        parts.append(
            f"\n[{idx}] specialist={sr.specialist} ({status})\n"
            f"sub_task: {sr.sub_task}\n"
            f"output:\n{sr.output}"
        )
    parts.append("\nWrite the unified final answer.")
    return "\n".join(parts)


def _dispatch(
    plan: SupervisorPlan,
    specialists: dict[str, Callable[[str], SpecialistOutput]],
) -> list[SubTaskResult]:
    out: list[SubTaskResult] = []
    for entry in plan.sub_tasks:
        name = entry["specialist"]
        sub_task = entry["sub_task"]
        fn = specialists.get(name)
        if fn is None:
            out.append(
                SubTaskResult(
                    specialist=name,
                    sub_task=sub_task,
                    output=f"[error] specialist {name!r} not in registry",
                    ok=False,
                    error="specialist_not_in_registry",
                )
            )
            continue
        try:
            result = fn(sub_task)
            # COMP-06: an Envelope-returning specialist keeps its evidence bound
            # to its own actor; a legacy bare string carries no evidence.
            if isinstance(result, Envelope):
                out.append(
                    SubTaskResult(
                        specialist=name,
                        sub_task=sub_task,
                        output=str(result.content),
                        ok=True,
                        evidence=result,
                    )
                )
            else:
                out.append(
                    SubTaskResult(specialist=name, sub_task=sub_task, output=str(result), ok=True)
                )
        except Exception as exc:
            out.append(
                SubTaskResult(
                    specialist=name,
                    sub_task=sub_task,
                    output=f"[error] {type(exc).__name__}: {exc}",
                    ok=False,
                    error=f"{type(exc).__name__}: {exc}",
                )
            )
    return out


def build_supervisor_evidence(
    *,
    final_answer: str,
    sub_results: list[SubTaskResult],
    final_verifier: Callable[[str], VerdictEvidence] | None,
) -> Envelope:
    """Fan-in the specialists' evidence + surface an honest final verdict.

    COMP-06 contract:

    - Each specialist's evidence is preserved under **its own** actor (the
      per-specialist envelope items are copied in verbatim), so aggregation
      cannot cite one specialist while inheriting another's evidence.
    - A specialist that returned a legacy bare string is recorded as an
      ``UNAVAILABLE`` source-span item — it cannot be silently promoted.
    - The final verdict is ``PRESENT`` only when the caller supplies a real
      ``final_verifier`` (a grounded check over the aggregation); otherwise the
      aggregate carries an ``UNAVAILABLE`` verdict and is not ``verified``.
    """
    env = Envelope.of(final_answer, actor="supervisor_aggregator")
    for sr in sub_results:
        if sr.evidence is not None:
            env = env.add(*sr.evidence.items)
        else:
            env = env.add(
                EvidenceItem.unavailable(
                    EvidenceFamily.SOURCE_SPAN,
                    reason=f"specialist {sr.specialist!r} returned a bare string (no evidence)",
                    actor=sr.specialist,
                )
            )
    if final_verifier is not None:
        verdict = final_verifier(final_answer)
        env = env.add(EvidenceItem.verdict_present(verdict))
    else:
        env = env.add(
            EvidenceItem.unavailable(
                EvidenceFamily.VERDICT,
                reason="no final_verifier supplied; aggregate claim is unverified",
                actor="supervisor_aggregator",
            )
        )
    return env


def supervise(
    *,
    task: str,
    specialists: dict[str, Callable[[str], SpecialistOutput]],
    decomposer_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    aggregator_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    decomposer_max_turns: int = 2,
    aggregator_max_turns: int = 4,
    decomposer_timeout: int = 60,
    aggregator_timeout: int = 90,
    litellm_key: str | None = None,
    final_verifier: Callable[[str], VerdictEvidence] | None = None,
) -> SupervisorResult:
    """Run the decompose → dispatch → aggregate hierarchy on ``task``.

    ``specialists`` maps a name (must match what the decomposer can
    choose from) to a callable ``(sub_task: str) -> str``. The simplest
    wiring is to pass closures over existing body entry points, e.g.::

        from lab.bodies.research_pipeline import answer as research_answer

        def _research(sub_task: str) -> str:
            return research_answer(question=sub_task).answer

        supervise(task="...", specialists={"research": _research})

    Returns :class:`SupervisorResult`. If the decomposer's plan won't
    parse OR is empty, ``sub_results`` is empty and the aggregator is
    skipped — ``final_answer`` carries a fallback error message that
    names the specialists offered.
    """
    settings = get_settings()
    key = litellm_key or settings.litellm_key
    available = sorted(specialists.keys())

    if not available:
        return SupervisorResult(
            final_answer=(
                "[supervisor] no specialists registered — pass at least one in "
                "the `specialists` dict."
            ),
            plan=SupervisorPlan(parse_ok=False, raw="(skipped: empty registry)"),
        )

    d_res = run_agent(
        settings=settings,
        litellm_key=key,
        model=decomposer_model,
        system=_DECOMPOSER_SYSTEM,
        user=_decomposer_user_message(task=task, available=available),
        tools=[],
        actor="supervisor_decomposer",
        max_turns=decomposer_max_turns,
        max_tool_calls=decomposer_max_turns,
        timeout=decomposer_timeout,
    )
    plan_raw = _final_assistant(d_res)
    plan = _parse_plan(plan_raw, available)

    if not plan.sub_tasks:
        return SupervisorResult(
            final_answer=(
                "[supervisor] decomposer returned no usable sub-tasks; available "
                f"specialists were: {', '.join(available)}"
            ),
            plan=plan,
            decomposer_stop=d_res.stop_reason,
        )

    sub_results = _dispatch(plan, specialists)

    a_res = run_agent(
        settings=settings,
        litellm_key=key,
        model=aggregator_model,
        system=_AGGREGATOR_SYSTEM,
        user=_aggregator_user_message(task=task, sub_results=sub_results),
        tools=[],
        actor="supervisor_aggregator",
        max_turns=aggregator_max_turns,
        max_tool_calls=aggregator_max_turns,
        timeout=aggregator_timeout,
    )
    final_answer = _final_assistant(a_res)

    return SupervisorResult(
        final_answer=final_answer,
        plan=plan,
        sub_results=sub_results,
        decomposer_stop=d_res.stop_reason,
        aggregator_stop=a_res.stop_reason,
        evidence=build_supervisor_evidence(
            final_answer=final_answer,
            sub_results=sub_results,
            final_verifier=final_verifier,
        ),
    )


__all__ = [
    "COMP06_DISPOSITION",
    "SpecialistOutput",
    "SubTaskResult",
    "SupervisorPlan",
    "SupervisorResult",
    "build_supervisor_evidence",
    "supervise",
]
