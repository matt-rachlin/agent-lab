"""Plan-then-execute body — planner LAR + executor LAR with sequential step run.

COMP-09 disposition: **honest reasoning_only by default; verifier-wireable via an
injected executor**. The default stage-2 "executor" runs a toolless LAR — it
produces *reasoning*, not a real action, so it emits no execution receipt and is
recorded as ``reasoning_only`` with UNAVAILABLE receipt/verdict evidence: toolless
step prose can NEVER be promoted to "verified execution". A caller that supplies a
real receipt-bearing ``executor`` seam gets those tool receipts preserved through
into the synthesis envelope.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from lab.bodies._episodic_types import PriorMemory, format_prior_memory_preamble
from lab.core.settings import get_settings
from lab.platform.agent_runtime import AgentResult, run_agent
from lab.platform.composition_evidence import (
    Envelope,
    EvidenceFamily,
    EvidenceItem,
)

#: COMP-09 machine-readable disposition for the default (toolless) path.
COMP09_DISPOSITION = "reasoning_only: toolless steps emit no execution receipt"

#: An injected executor: given a step instruction, returns an evidence Envelope
#: whose TOOL_RECEIPT items are the real execution receipts (the seam a caller
#: wires to a containerized, tool-bearing runtime).
ExecutorSeam = Callable[[str], Envelope]

_PLANNER_SYSTEM = """You are the lab's planner. The user brings a \
task; you decompose it into a sequence of 2 to 5 SELF-CONTAINED \
execution steps. Each step is a single concrete instruction the \
executor can carry out without context from the other steps (steps \
will run independently).

Return EXACTLY one JSON object as your entire response:

{"steps": [
  {"id": "step1", "instruction": "<concrete single-action instruction>"},
  ...
]}

Rules:
- 2 to 5 steps. Fewer is better.
- Steps are independent: do not write "see step 1" or rely on results \
between steps. Each step instruction must be self-explanatory.
- Concrete: each instruction should be answerable in a few sentences."""

_EXECUTOR_SYSTEM = """You are the lab's executor. You receive ONE \
step from a larger plan. Execute it concretely and concisely. Skip \
preamble; output only the answer to this single step."""

_SYNTHESIZER_SYSTEM = """You are the lab's synthesizer. You receive \
the user's original task plus the executor's per-step outputs. \
Combine them into the unified final answer the user wanted. Skip \
preamble; output only the answer."""

_JSON_OBJ_RE = re.compile(r"\{[\s\S]*\}")


@dataclass
class PlanStep:
    """A single step in the plan + its execution result."""

    step_id: str
    instruction: str
    output: str = ""
    ok: bool = True
    error: str | None = None
    #: COMP-09: True when the step ran as toolless reasoning (no execution
    #: receipt). False only when a receipt-bearing executor seam produced it.
    reasoning_only: bool = True
    #: COMP-09: the executor seam's evidence envelope (real tool receipts) when
    #: one was injected; ``None`` for the default reasoning-only path.
    evidence: Envelope | None = None


@dataclass
class PlanThenExecuteResult:
    """Output of :func:`plan_then_execute`."""

    final_answer: str
    plan_raw: str = ""
    plan_parse_ok: bool = True
    steps: list[PlanStep] = field(default_factory=list)
    planner_stop: str = ""
    synthesizer_stop: str = ""
    #: COMP-09: synthesis evidence — execution receipts preserved from an injected
    #: executor, or an explicit UNAVAILABLE receipt + verdict on the default
    #: reasoning-only path (cannot promote toolless prose to verified execution).
    evidence: Envelope | None = None


def build_plan_evidence(*, final_answer: str, steps: list[PlanStep]) -> Envelope:
    """Fold per-step execution evidence into the synthesis envelope (COMP-09).

    - A receipt-bearing (non-reasoning_only) step contributes its real
      ``TOOL_RECEIPT`` items — preserved into synthesis.
    - Any reasoning_only step contributes an explicit ``UNAVAILABLE`` receipt
      item; because at least one step lacks execution receipts, the aggregate
      also carries an ``UNAVAILABLE`` verdict — the run cannot be promoted to
      "verified execution".
    """
    env = Envelope.of(final_answer, actor="plan_then_execute_synthesizer")
    any_reasoning_only = False
    for step in steps:
        if step.evidence is not None and not step.reasoning_only:
            receipts = step.evidence.items_for(EvidenceFamily.TOOL_RECEIPT)
            if receipts:
                env = env.add(*receipts)
                continue
        any_reasoning_only = True
        env = env.add(
            EvidenceItem.unavailable(
                EvidenceFamily.TOOL_RECEIPT,
                reason=f"step {step.step_id!r}: {COMP09_DISPOSITION}",
                actor="plan_then_execute_executor",
            )
        )
    if any_reasoning_only:
        env = env.add(
            EvidenceItem.unavailable(
                EvidenceFamily.VERDICT,
                reason="a reasoning_only step has no execution receipt; not verified execution",
                actor="plan_then_execute_synthesizer",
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


def _parse_plan(raw: str) -> tuple[list[dict[str, str]], bool]:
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
        if not isinstance(obj, dict):
            continue
        steps = obj.get("steps")
        if not isinstance(steps, list):
            continue
        clean: list[dict[str, str]] = []
        for s in steps:
            if not isinstance(s, dict):
                continue
            step_id = str(s.get("id") or f"step{len(clean) + 1}")
            instruction = str(s.get("instruction") or "").strip()
            if not instruction:
                continue
            clean.append({"id": step_id, "instruction": instruction})
        if clean:
            return clean[:5], True
    return [], False


def plan_then_execute(
    *,
    task: str,
    planner_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    executor_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    synthesizer_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    timeout: int = 90,
    litellm_key: str | None = None,
    prior_memory: PriorMemory = None,
    executor: ExecutorSeam | None = None,
) -> PlanThenExecuteResult:
    """Run the plan-then-execute pattern on ``task``.

    Planner LAR decomposes the task into 2-5 independent steps; the
    executor LAR runs each step sequentially (v0 — parallelism is a
    future extension when steps are explicitly typed as independent);
    the synthesizer LAR combines results into the final answer.

    Returns :class:`PlanThenExecuteResult` with the plan, per-step
    outputs, and the synthesizer's final answer.

    ``prior_memory`` follows the ``lab.bodies._episodic_types`` convention
    (see that module's docstring): ``None`` or empty → behave identically
    to the pre-convention body; non-empty → prepend the standard preamble
    to the **planner** user prompt only (executor / synthesizer stages
    keep their existing prompts unchanged). This lets
    :class:`lab.bodies.episodic.EpisodicBody` wrap ``plan_then_execute``
    directly without the bespoke recall/record sandwich
    ``plan_with_memory`` used to need.
    """
    settings = get_settings()
    key = litellm_key or settings.litellm_key

    preamble = format_prior_memory_preamble(prior_memory)
    planner_user = (
        f"{preamble}Task:\n{task}\n\nReturn the JSON plan."
        if preamble
        else f"Task:\n{task}\n\nReturn the JSON plan."
    )

    # Stage 1 — planner.
    p_res = run_agent(
        settings=settings,
        litellm_key=key,
        model=planner_model,
        system=_PLANNER_SYSTEM,
        user=planner_user,
        tools=[],
        actor="plan_then_execute_planner",
        max_turns=2,
        max_tool_calls=2,
        timeout=timeout,
    )
    plan_raw = _final_assistant(p_res)
    step_specs, parse_ok = _parse_plan(plan_raw)

    if not step_specs:
        # Planner failed — fall through to executor on the raw task.
        steps = [
            PlanStep(
                step_id="fallback",
                instruction=task,
                output="",
                ok=False,
                error="planner returned no usable steps",
            )
        ]
        return PlanThenExecuteResult(
            final_answer="(planner failed; no plan executed)",
            plan_raw=plan_raw,
            plan_parse_ok=False,
            steps=steps,
            planner_stop=p_res.stop_reason,
        )

    # Stage 2 — executor, one step at a time. Default = a TOOLLESS reasoning LAR
    # (reasoning_only, no execution receipt). An injected receipt-bearing
    # ``executor`` seam runs the step for real and carries its tool receipts.
    executed_steps: list[PlanStep] = []
    for spec in step_specs:
        try:
            if executor is not None:
                step_env = executor(spec["instruction"])
                executed_steps.append(
                    PlanStep(
                        step_id=spec["id"],
                        instruction=spec["instruction"],
                        output=str(step_env.content),
                        ok=True,
                        reasoning_only=False,
                        evidence=step_env,
                    )
                )
            else:
                e_res = run_agent(
                    settings=settings,
                    litellm_key=key,
                    model=executor_model,
                    system=_EXECUTOR_SYSTEM,
                    user=f"Step ({spec['id']}):\n{spec['instruction']}",
                    tools=[],
                    actor="plan_then_execute_executor",
                    max_turns=2,
                    max_tool_calls=2,
                    timeout=timeout,
                )
                output = _final_assistant(e_res)
                executed_steps.append(
                    PlanStep(
                        step_id=spec["id"],
                        instruction=spec["instruction"],
                        output=output,
                        ok=True,
                        reasoning_only=True,
                    )
                )
        except Exception as exc:
            executed_steps.append(
                PlanStep(
                    step_id=spec["id"],
                    instruction=spec["instruction"],
                    output="",
                    ok=False,
                    error=f"{type(exc).__name__}: {exc}",
                )
            )

    # Stage 3 — synthesizer.
    synth_input = [f"Original task:\n{task}", "", "Per-step outputs:"]
    for idx, s in enumerate(executed_steps, start=1):
        marker = "ok" if s.ok else f"error: {s.error}"
        synth_input.append(
            f"\n[{idx}] ({s.step_id}, {marker})\ninstruction: {s.instruction}\noutput: {s.output}"
        )
    synth_input.append("\nProduce the final unified answer.")

    s_res = run_agent(
        settings=settings,
        litellm_key=key,
        model=synthesizer_model,
        system=_SYNTHESIZER_SYSTEM,
        user="\n".join(synth_input),
        tools=[],
        actor="plan_then_execute_synthesizer",
        max_turns=3,
        max_tool_calls=3,
        timeout=timeout,
    )

    final_answer = _final_assistant(s_res)
    return PlanThenExecuteResult(
        final_answer=final_answer,
        plan_raw=plan_raw,
        plan_parse_ok=parse_ok,
        steps=executed_steps,
        planner_stop=p_res.stop_reason,
        synthesizer_stop=s_res.stop_reason,
        evidence=build_plan_evidence(final_answer=final_answer, steps=executed_steps),
    )


__all__ = [
    "COMP09_DISPOSITION",
    "ExecutorSeam",
    "PlanStep",
    "PlanThenExecuteResult",
    "build_plan_evidence",
    "plan_then_execute",
]
