"""PDDL-planner body — NL → PDDL → Fast Downward → verbalize.

The body is the classical-planning analogue of :mod:`lab.bodies.logic_lm`:
the LLM is the translator and the verbalizer, the planner is the
reasoner. The underlying ``pddl_solve`` primitive is
``side_effect="external_read"`` per ADR-013 (subprocess to Fast
Downward); the body itself performs no filesystem or network IO
directly.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

from lab.agent.tools.pddl_solve import pddl_solve
from lab.bodies._verifier_wiring import VERIFIER_STAGE, assert_verifier_wired, verify_emission
from lab.core.settings import get_settings
from lab.platform.agent_runtime import AgentResult, run_agent
from lab.platform.composition import Verdict, VerifierBackend

_PIPELINE_STAGES = ["pddl_planner", VERIFIER_STAGE]

if TYPE_CHECKING:
    # ADR-017 DAG: lab-eval sits ABOVE lab-bodies (ARCH-1). `Judge` is a
    # type-annotation-only symbol; import it under TYPE_CHECKING to avoid a
    # forbidden upward runtime edge (import-linter: exclude_type_checking_imports).
    from lab.eval.framework import Judge

# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

_FORMALIZE_SYSTEM = (
    "You translate natural-language planning problems into a pair of "
    "PDDL source files for a classical planner. Emit ONLY the PDDL "
    "source — no prose, no fenced markdown. Wrap the domain between "
    "`BEGIN_DOMAIN` and `END_DOMAIN` markers and the problem between "
    "`BEGIN_PROBLEM` and `END_PROBLEM` markers. The domain must "
    "`(define (domain <name>) ...)` with `:requirements`, `:predicates`, "
    "and `:action` blocks. The problem must `(define (problem <name>) "
    "(:domain <name>) (:objects ...) (:init ...) (:goal ...))`. Lower-"
    "case everything. Skip preamble."
)

_VERBALIZE_SYSTEM = (
    "You translate a classical planner's output back into a single "
    "paragraph of natural language for the user who described the "
    "planning problem. If a plan was found, walk through the action "
    "sequence in plain prose and explain what the agent does at each "
    "step. If the planner reported no plan, a timeout, a parse error, "
    "or that it was unavailable, explain the failure without inventing "
    "a plan. Do not solve the problem yourself. Skip preamble."
)

_DOMAIN_RE = re.compile(r"BEGIN_DOMAIN\s*(.*?)\s*END_DOMAIN", re.DOTALL)
_PROBLEM_RE = re.compile(r"BEGIN_PROBLEM\s*(.*?)\s*END_PROBLEM", re.DOTALL)


# ---------------------------------------------------------------------------
# Result model
# ---------------------------------------------------------------------------


class PDDLPlannerResult(BaseModel):
    """Output of :func:`pddl_planner`.

    ``status`` mirrors the underlying ``pddl_solve`` status verbatim:
    ``"plan_found"`` / ``"no_plan"`` / ``"timeout"`` / ``"parse_error"``
    / ``"unavailable"``. Callers should treat ``status != "plan_found"``
    as "no actionable plan" and rely on ``verbalized`` for the user-
    facing explanation.
    """

    domain: str = Field(description="LLM-generated PDDL domain source.")
    problem: str = Field(description="LLM-generated PDDL problem source.")
    plan: list[str] | None = Field(
        default=None,
        description=("Action sequence from the planner; None when no plan was found."),
    )
    status: str = Field(
        description=(
            "Mirror of pddl_solve status: plan_found | no_plan | timeout | "
            "parse_error | unavailable."
        )
    )
    verbalized: str = Field(description="LLM-verbalized natural-language plan or failure.")
    verifier_verdict: Verdict | None = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _final_assistant(res: AgentResult) -> str:
    """Pluck the last non-empty assistant message string. Mirrors logic_lm."""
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


def _split_domain_problem(raw: str) -> tuple[str, str]:
    """Pluck the PDDL domain + problem out of the LLM output.

    Falls back to splitting on bare ``(define (domain`` /
    ``(define (problem`` headers when the markers are missing — better
    to hand a likely-malformed string to the planner and let it report
    a parse error than to silently drop.
    """
    dom_match = _DOMAIN_RE.search(raw)
    prob_match = _PROBLEM_RE.search(raw)
    if dom_match and prob_match:
        return dom_match.group(1).strip(), prob_match.group(1).strip()

    # Fallback: split on the second `(define` header.
    define_indices = [m.start() for m in re.finditer(r"\(define\s+\(", raw)]
    if len(define_indices) >= 2:
        first = raw[define_indices[0] : define_indices[1]].strip()
        second = raw[define_indices[1] :].strip()
        if "domain" in first[:200].lower():
            return first, second
        if "problem" in first[:200].lower():
            return second, first
    # Last-ditch: hand the whole raw text to the planner as the domain
    # and an empty problem; the planner will surface parse_error.
    return raw.strip(), ""


def _formalize(
    *,
    goal_nl: str,
    world_state_nl: str,
    model: str,
    timeout: int,
    litellm_key: str | None,
) -> str:
    """Run the formalizer agent. Returns the raw assistant text."""
    settings = get_settings()
    key = litellm_key if litellm_key is not None else settings.litellm_key
    user = (
        f"Goal:\n-----\n{goal_nl}\n-----\n\n"
        f"World state:\n-----\n{world_state_nl}\n-----\n\n"
        "Emit the PDDL domain and problem between the markers."
    )
    res = run_agent(
        settings=settings,
        litellm_key=key,
        model=model,
        system=_FORMALIZE_SYSTEM,
        user=user,
        tools=[],
        actor="pddl_planner_formalize",
        max_turns=2,
        max_tool_calls=2,
        timeout=timeout,
    )
    return _final_assistant(res)


def _verbalize(
    *,
    goal_nl: str,
    world_state_nl: str,
    status: str,
    plan: list[str] | None,
    model: str,
    timeout: int,
    litellm_key: str | None,
) -> str:
    """Run the verbalizer agent. Returns the final NL plan."""
    settings = get_settings()
    key = litellm_key if litellm_key is not None else settings.litellm_key
    plan_block = ""
    if plan:
        numbered = "\n".join(f"  {i + 1}. {a}" for i, a in enumerate(plan))
        plan_block = f"\nPlan:\n{numbered}\n"
    user = (
        f"Original goal:\n-----\n{goal_nl}\n-----\n\n"
        f"World state:\n-----\n{world_state_nl}\n-----\n\n"
        f"Planner status: {status}{plan_block}\n\n"
        "Verbalize the result as a single paragraph for the user."
    )
    res = run_agent(
        settings=settings,
        litellm_key=key,
        model=model,
        system=_VERBALIZE_SYSTEM,
        user=user,
        tools=[],
        actor="pddl_planner_verbalize",
        max_turns=2,
        max_tool_calls=2,
        timeout=timeout,
    )
    return _final_assistant(res)


def _pddl_verifier_backend(
    *,
    domain: str,
    problem: str,
    expected_status: str,
    expected_plan: list[str] | None,
    timeout_sec: int,
    solver: Callable[..., dict[str, object]] = pddl_solve,
) -> VerifierBackend:
    """Independently re-run Fast Downward over the emitted formalization."""

    def backend(claim: str, _context: str) -> Verdict:
        rerun = solver(domain=domain, problem=problem, timeout_sec=timeout_sec)
        raw_plan = rerun.get("plan")
        plan = [str(a) for a in raw_plan] if isinstance(raw_plan, list) and raw_plan else None
        status = str(rerun.get("status", "parse_error"))
        conclusive = status in {"plan_found", "no_plan"}
        valid = (
            bool(claim.strip())
            and conclusive
            and (status, plan)
            == (
                expected_status,
                expected_plan,
            )
        )
        return Verdict(valid=valid, reason=f"planner re-run status={status}; plan={plan!r}")

    return backend


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def pddl_planner(
    *,
    goal_nl: str,
    world_state_nl: str,
    judge: Judge | None = None,
    formalize_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    verbalize_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    timeout_sec: int = 30,
    timeout: int = 90,
    litellm_key: str | None = None,
) -> PDDLPlannerResult:
    """Run the NL → PDDL → Fast Downward → verbalize pipeline.

    Args:
        goal_nl: Natural-language description of the planning goal.
        world_state_nl: Natural-language description of the initial
            world state (objects, predicates that hold at t=0).
        judge: Reserved for future audit hooks (mirrors
            :func:`lab.bodies.logic_lm.logic_lm`); currently unused but
            kept in the signature so callers wiring symbolic-bdi
            compositions don't have to special-case this body.
        formalize_model: LiteLLM model id for the formalizer agent.
        verbalize_model: LiteLLM model id for the verbalizer agent.
        timeout_sec: Per-call Fast Downward wall-clock cap (seconds).
        timeout: Per-LLM-stage timeout (seconds).
        litellm_key: Optional override for the LiteLLM proxy key.

    Returns:
        :class:`PDDLPlannerResult` with the generated PDDL, the action
        sequence (or ``None`` when no plan was found), the planner
        status, and the verbalized natural-language plan.
    """
    del judge  # reserved hook; see docstring.
    assert_verifier_wired(body_name="pddl_planner", stages=_PIPELINE_STAGES)

    raw_encoding = _formalize(
        goal_nl=goal_nl,
        world_state_nl=world_state_nl,
        model=formalize_model,
        timeout=timeout,
        litellm_key=litellm_key,
    )
    domain, problem = _split_domain_problem(raw_encoding)

    solver_out = pddl_solve(
        domain=domain,
        problem=problem,
        timeout_sec=timeout_sec,
    )
    status = str(solver_out.get("status", "parse_error"))
    raw_plan = solver_out.get("plan")
    plan: list[str] | None = None
    if isinstance(raw_plan, list) and raw_plan:
        plan = [str(a) for a in raw_plan]

    verbalized = _verbalize(
        goal_nl=goal_nl,
        world_state_nl=world_state_nl,
        status=status,
        plan=plan,
        model=verbalize_model,
        timeout=timeout,
        litellm_key=litellm_key,
    )

    verdict = verify_emission(
        backend=_pddl_verifier_backend(
            domain=domain,
            problem=problem,
            expected_status=status,
            expected_plan=plan,
            timeout_sec=timeout_sec,
        ),
        claim=verbalized,
    )
    return PDDLPlannerResult(
        domain=domain,
        problem=problem,
        plan=plan,
        status=status,
        verbalized=verbalized,
        verifier_verdict=verdict,
    )


__all__ = [
    "PDDLPlannerResult",
    "pddl_planner",
]
