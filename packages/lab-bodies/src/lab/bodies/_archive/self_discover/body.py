"""Self-Discover body — SELECT atomic reasoning modules, ADAPT, EXECUTE."""

from __future__ import annotations

from dataclasses import dataclass, field

from lab.bodies._episodic_types import PriorMemory, format_prior_memory_preamble
from lab.core.settings import get_settings
from lab.platform.agent_runtime import AgentResult, run_agent

# Default atomic reasoning module bank, per Zhou et al. NeurIPS 2024
# arXiv:2402.03620 Table 14 (39 modules). The lab ships a focused
# subset chosen for the research-question domain — callers can pass
# a custom bank via the ``module_bank`` parameter.
_DEFAULT_MODULES: list[str] = [
    "Decompose the problem into a sequence of sub-problems.",
    "Use first-principles reasoning from the underlying definitions.",
    "Reason by analogy to a well-known similar problem.",
    "Consider edge cases and counterexamples before answering.",
    "Identify what evidence would distinguish the right answer from a wrong one.",
    "Reflect on what could make the chosen approach incorrect.",
    "Draw a quick sketch / outline of the answer structure first.",
    "List the relevant entities and their relationships.",
    "Identify which information is given vs which needs to be inferred.",
    "Translate the problem into a different representation (formula / diagram / table).",
    "Apply a step-by-step procedure (algorithm) rather than holistic intuition.",
    "Consider both qualitative reasoning and quantitative checks.",
]

_SELECT_SYSTEM = """You are a meta-reasoning planner. Given a task and \
a bank of atomic reasoning modules, SELECT the 3-5 modules most \
relevant to this task.

Return a numbered list of 3-5 module names (verbatim from the bank), \
one per line. No preamble, no commentary."""

_ADAPT_SYSTEM = """You are a meta-reasoning planner. Given a task and \
the set of selected reasoning modules, ADAPT each module to be \
task-specific. The adaptation should rephrase the abstract module into \
a concrete instruction for THIS task.

Return a numbered list of adapted modules, one per line, in the same \
order as the input. No preamble."""

_EXECUTE_SYSTEM = """You are a problem solver. You have been given a \
task and a sequence of adapted reasoning steps. Execute each step in \
order, showing your work concisely. After the final step, write the \
answer.

Output format:
Step 1: <step content + your reasoning>
Step 2: ...
...
Answer: <final answer>
"""


@dataclass
class SelfDiscoverResult:
    """Output of :func:`self_discover`."""

    final_answer: str
    selected_modules: list[str] = field(default_factory=list)
    adapted_modules: list[str] = field(default_factory=list)
    full_trace: str = ""
    stop_select: str = ""
    stop_adapt: str = ""
    stop_execute: str = ""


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


def _parse_numbered_list(text: str) -> list[str]:
    out: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        # Strip leading "1. " / "1) " / "- " / etc.
        for prefix_len in (3, 4, 5):
            if stripped[:prefix_len].rstrip().endswith((".", ")", ":")):
                stripped = stripped[prefix_len:].strip()
                break
        if stripped.startswith("- "):
            stripped = stripped[2:].strip()
        if stripped:
            out.append(stripped)
    return out


def _extract_final_answer(execute_output: str) -> str:
    """Pull the 'Answer:' line(s) from the executor's output."""
    if "Answer:" in execute_output:
        return execute_output.split("Answer:", 1)[1].strip()
    return execute_output


def self_discover(
    *,
    task: str,
    model: str = "qwen3-4b-ft-toolcall-q4-latest",
    select_model: str | None = None,
    adapt_model: str | None = None,
    execute_model: str | None = None,
    module_bank: list[str] | None = None,
    timeout: int = 90,
    litellm_key: str | None = None,
    prior_memory: PriorMemory = None,
) -> SelfDiscoverResult:
    """Run Self-Discover on ``task``.

    Three sequential stages: SELECT, ADAPT, EXECUTE. Each stage can use
    a different model (defaults to ``model``); ``module_bank`` overrides
    the default reasoning module list.

    Returns :class:`SelfDiscoverResult` with the selected/adapted
    modules and the full executor trace plus the extracted final
    answer.

    ``prior_memory`` follows the ``lab.bodies._episodic_types`` convention:
    ``None`` / empty → byte-identical to the pre-convention body;
    non-empty → prepend the standard preamble to the **SELECT** stage's
    user prompt only. Module selection is the natural injection point —
    prior tasks tell SELECT which atomic modules tend to apply; ADAPT
    and EXECUTE work off the selection without re-seeing the preamble.
    """
    settings = get_settings()
    key = litellm_key or settings.litellm_key
    bank = module_bank if module_bank else _DEFAULT_MODULES
    s_model = select_model or model
    a_model = adapt_model or model
    e_model = execute_model or model

    bank_text = "\n".join(f"- {m}" for m in bank)
    preamble = format_prior_memory_preamble(prior_memory)
    select_user = f"Task:\n{task}\n\nModule bank:\n{bank_text}\n\nSelect 3-5 modules. Return the numbered list."
    if preamble:
        select_user = f"{preamble}{select_user}"

    # Stage 1 — SELECT.
    s_res = run_agent(
        settings=settings,
        litellm_key=key,
        model=s_model,
        system=_SELECT_SYSTEM,
        user=select_user,
        tools=[],
        actor="self_discover_select",
        max_turns=2,
        max_tool_calls=2,
        timeout=timeout,
    )
    selected = _parse_numbered_list(_final_assistant(s_res))[:5]

    # Stage 2 — ADAPT.
    a_res = run_agent(
        settings=settings,
        litellm_key=key,
        model=a_model,
        system=_ADAPT_SYSTEM,
        user=(
            f"Task:\n{task}\n\n"
            f"Selected modules:\n"
            + "\n".join(f"- {m}" for m in selected)
            + "\n\nAdapt each module to this task. Return the numbered list."
        ),
        tools=[],
        actor="self_discover_adapt",
        max_turns=2,
        max_tool_calls=2,
        timeout=timeout,
    )
    adapted = _parse_numbered_list(_final_assistant(a_res))[:5]

    # Stage 3 — EXECUTE.
    e_res = run_agent(
        settings=settings,
        litellm_key=key,
        model=e_model,
        system=_EXECUTE_SYSTEM,
        user=(
            f"Task:\n{task}\n\n"
            f"Adapted reasoning steps:\n"
            + "\n".join(f"{i + 1}. {m}" for i, m in enumerate(adapted or selected))
            + "\n\nExecute the steps and produce the final answer."
        ),
        tools=[],
        actor="self_discover_execute",
        max_turns=4,
        max_tool_calls=4,
        timeout=timeout,
    )
    full_trace = _final_assistant(e_res)

    return SelfDiscoverResult(
        final_answer=_extract_final_answer(full_trace),
        selected_modules=selected,
        adapted_modules=adapted,
        full_trace=full_trace,
        stop_select=s_res.stop_reason,
        stop_adapt=a_res.stop_reason,
        stop_execute=e_res.stop_reason,
    )


__all__ = ["SelfDiscoverResult", "self_discover"]
