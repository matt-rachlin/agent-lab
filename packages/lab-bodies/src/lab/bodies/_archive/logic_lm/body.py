"""Logic-LM body — NL → formal → solver → verbalize, with premise audit.

Mirrors Pan et al. 2023 "Logic-LM": the model is the translator and the
verbalizer, the solver is the reasoner. We add the
:mod:`lab.bodies.premise_capture` audit step so a solver verdict on a
malformed encoding doesn't sneak past as ground truth.

The body is intentionally side-effect-free aside from LLM calls and the
in-memory solver calls — both ``z3_solve`` and ``sympy_eval`` are
``side_effect="read"`` per ADR-013, and no filesystem / network IO is
performed by this module directly.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from lab.agent.tools.sympy_eval import sympy_eval
from lab.agent.tools.z3_solve import z3_solve
from lab.core.settings import get_settings
from lab.eval.framework import Judge
from lab.platform.agent_runtime import AgentResult, run_agent

#: Solver backends. ``auto`` lets the formalize step pick: SMT-LIB
#: triggers Z3, anything else routes to SymPy.
SolverBackend = Literal["z3", "sympy", "auto"]

# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

_FORMALIZE_SYSTEM_Z3 = (
    "You translate natural-language problems into SMT-LIB v2 source "
    "for the Z3 theorem prover. Emit ONLY the SMT-LIB program — no "
    "prose, no fenced markdown — between `BEGIN_SMTLIB` and "
    "`END_SMTLIB` markers. Declare every variable with "
    "`(declare-const ...)` or `(declare-fun ...)` before use. Encode "
    "every premise as a separate `(assert ...)`. End with "
    "`(check-sat)`. Skip preamble."
)

_FORMALIZE_SYSTEM_SYMPY = (
    "You translate natural-language problems into a SymPy expression "
    "string suitable for `sympy.parsing.sympy_parser.parse_expr`. Emit "
    "ONLY the expression between `BEGIN_SYMPY` and `END_SYMPY` "
    "markers, followed by a single `OPERATION: <op>` line where `<op>` "
    "is one of simplify / solve / diff / integrate / factor / expand / "
    "evalf, and optionally a `SYMBOL: <name>` line. For equations of "
    "the form `lhs == rhs`, emit `lhs - rhs` and `OPERATION: solve`. "
    "No prose, no fenced markdown. Skip preamble."
)

_FORMALIZE_SYSTEM_AUTO = (
    "You translate natural-language problems into a formal logic "
    "encoding. If the problem is satisfiability / boolean / "
    "constraint-style, emit SMT-LIB v2 between `BEGIN_SMTLIB` and "
    "`END_SMTLIB` markers. If it is symbolic-mathematics (solve an "
    "equation, simplify, differentiate, integrate, factor, expand), "
    "emit a SymPy expression between `BEGIN_SYMPY` and `END_SYMPY` "
    "markers, followed by an `OPERATION: <op>` line and optionally a "
    "`SYMBOL: <name>` line. No prose, no fenced markdown. Skip "
    "preamble."
)

_VERBALIZE_SYSTEM = (
    "You translate a formal solver's verdict back into a single "
    "paragraph of natural language for the user who asked the original "
    "problem. State the verdict plainly, cite the satisfying model or "
    "the symbolic result when relevant, and — if the solver returned "
    "an error or timeout — explain the failure without inventing an "
    "answer. Do not solve the problem yourself. Skip preamble."
)

_SMTLIB_RE = re.compile(r"BEGIN_SMTLIB\s*(.*?)\s*END_SMTLIB", re.DOTALL)
_SYMPY_RE = re.compile(r"BEGIN_SYMPY\s*(.*?)\s*END_SYMPY", re.DOTALL)
_OP_RE = re.compile(r"^OPERATION:\s*(\w+)\s*$", re.MULTILINE)
_SYM_RE = re.compile(r"^SYMBOL:\s*(\S+)\s*$", re.MULTILINE)


# ---------------------------------------------------------------------------
# Result model
# ---------------------------------------------------------------------------


class LogicLMResult(BaseModel):
    """Output of :func:`logic_lm`.

    ``trusted`` is ``True`` iff (a) the solver returned a clean verdict
    (i.e. not ``ERROR`` / ``TIMEOUT``) AND (b) the premise-capture audit
    either passed or was skipped via ``audit=False``. Downstream callers
    should refuse to act on ``verbalized`` when ``trusted`` is False.
    """

    formal_encoding: str = Field(description="LLM-emitted formal encoding (SMT-LIB or sympy).")
    backend: str = Field(description="Resolved solver backend: 'z3' or 'sympy'.")
    solver_verdict: str = Field(description="One of SAT | UNSAT | VALID | TIMEOUT | ERROR.")
    solver_model: dict[str, Any] | None = Field(
        default=None,
        description="Satisfying model (Z3) or symbolic result (SymPy); None otherwise.",
    )
    verbalized: str = Field(description="LLM-verbalized natural-language answer.")
    trusted: bool = Field(
        description=("Joint trust: solver verdict is clean AND (audit passed OR audit skipped).")
    )
    premise_capture: Any | None = Field(
        default=None,
        description=("PremiseCaptureResult (or None when audit=False / module unavailable)."),
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _final_assistant(res: AgentResult) -> str:
    """Pluck the last non-empty assistant message string. Mirrors CoVe."""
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


def _resolve_backend(raw: str, backend: SolverBackend) -> tuple[str, str]:
    """Pick the backend and pluck the encoding string from the LLM output.

    Returns ``(backend, payload)`` where ``payload`` is the SMT-LIB source
    or the SymPy line-block. Falls back to the whole assistant message
    when no markers are present — better to hand a likely-malformed string
    to the solver and let it report a parse error than to silently drop.
    """
    smt_match = _SMTLIB_RE.search(raw)
    sympy_match = _SYMPY_RE.search(raw)

    if backend == "z3":
        payload = smt_match.group(1).strip() if smt_match else raw.strip()
        return "z3", payload
    if backend == "sympy":
        payload = sympy_match.group(0).strip() if sympy_match else raw.strip()
        return "sympy", payload
    # auto
    if smt_match:
        return "z3", smt_match.group(1).strip()
    if sympy_match:
        return "sympy", sympy_match.group(0).strip()
    return "sympy", raw.strip()


def _parse_sympy_block(payload: str) -> tuple[str, str, str | None]:
    """Pluck expression / operation / symbol out of the SymPy block."""
    expr_match = _SYMPY_RE.search(payload)
    expression = expr_match.group(1).strip() if expr_match else payload.strip()
    op_match = _OP_RE.search(payload)
    operation = op_match.group(1).strip() if op_match else "simplify"
    sym_match = _SYM_RE.search(payload)
    symbol = sym_match.group(1).strip() if sym_match else None
    return expression, operation, symbol


def _z3_verdict(out: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
    """Z3 dict → ``(verdict, model)``."""
    if out.get("error") and out.get("status") != "unsat":
        if out.get("timed_out"):
            return "TIMEOUT", None
        return "ERROR", None
    sat = out.get("sat")
    if sat is True:
        model = out.get("model")
        return "SAT", model if isinstance(model, dict) else None
    if sat is False:
        return "UNSAT", None
    if out.get("timed_out"):
        return "TIMEOUT", None
    return "ERROR", None


def _sympy_verdict(out: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
    """SymPy dict → ``(verdict, model)``.

    SymPy is not a SAT solver — its "verdict" is the symbolic result.
    We map success → ``VALID`` (the computation produced an answer) and
    surface the result under ``solver_model`` so the verbalizer has
    something concrete to cite.
    """
    if out.get("error"):
        if out.get("timed_out"):
            return "TIMEOUT", None
        return "ERROR", None
    result = out.get("result")
    if result is None:
        return "ERROR", None
    return "VALID", {"result": str(result), "latex": str(out.get("latex") or "")}


def _formalize(
    *,
    problem_nl: str,
    backend: SolverBackend,
    model: str,
    timeout: int,
    litellm_key: str | None,
) -> str:
    """Run the formalizer agent. Returns the raw assistant text."""
    settings = get_settings()
    key = litellm_key if litellm_key is not None else settings.litellm_key
    system = {
        "z3": _FORMALIZE_SYSTEM_Z3,
        "sympy": _FORMALIZE_SYSTEM_SYMPY,
        "auto": _FORMALIZE_SYSTEM_AUTO,
    }[backend]
    res = run_agent(
        settings=settings,
        litellm_key=key,
        model=model,
        system=system,
        user=f"Problem:\n-----\n{problem_nl}\n-----\n\nEmit the formal encoding.",
        tools=[],
        actor="logic_lm_formalize",
        max_turns=2,
        max_tool_calls=2,
        timeout=timeout,
    )
    return _final_assistant(res)


def _verbalize(
    *,
    problem_nl: str,
    backend: str,
    verdict: str,
    solver_model: dict[str, Any] | None,
    model: str,
    timeout: int,
    litellm_key: str | None,
) -> str:
    """Run the verbalizer agent. Returns the final NL answer."""
    settings = get_settings()
    key = litellm_key if litellm_key is not None else settings.litellm_key
    model_block = ""
    if solver_model:
        items = ", ".join(f"{k}={v}" for k, v in solver_model.items())
        model_block = f"\nSolver model / result: {items}"
    user = (
        f"Original problem:\n-----\n{problem_nl}\n-----\n\n"
        f"Solver backend: {backend}\n"
        f"Solver verdict: {verdict}{model_block}\n\n"
        "Verbalize the verdict as a single paragraph for the user."
    )
    res = run_agent(
        settings=settings,
        litellm_key=key,
        model=model,
        system=_VERBALIZE_SYSTEM,
        user=user,
        tools=[],
        actor="logic_lm_verbalize",
        max_turns=2,
        max_tool_calls=2,
        timeout=timeout,
    )
    return _final_assistant(res)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def logic_lm(
    *,
    problem_nl: str,
    backend: SolverBackend = "auto",
    audit: bool = True,
    judge: Judge | None = None,
    formalize_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    verbalize_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    judge_model: str = "gpt-oss-20b-cloud",
    z3_timeout_sec: int = 10,
    sympy_timeout_sec: int = 5,
    timeout: int = 90,
    litellm_key: str | None = None,
) -> LogicLMResult:
    """Run the Logic-LM pipeline on ``problem_nl``.

    Args:
        problem_nl: The natural-language problem statement.
        backend: ``"z3"`` (SMT-LIB → Z3), ``"sympy"`` (symbolic math),
            or ``"auto"`` (the formalizer picks).
        audit: If ``True``, run :func:`premise_capture` against the
            ``(problem_nl, formal_encoding, solver_verdict)`` triple.
            ``trusted`` requires the audit to pass.
        judge: Optional :class:`lab.eval.framework.Judge` for the audit
            step. Ignored when ``audit=False``.
        formalize_model: LiteLLM model id for the formalizer agent.
        verbalize_model: LiteLLM model id for the verbalizer agent.
        judge_model: LiteLLM model id for the default audit judge.
        z3_timeout_sec: Per-call Z3 wall-clock cap (seconds).
        sympy_timeout_sec: Per-call SymPy wall-clock cap (seconds).
        timeout: Per-LLM-stage timeout (seconds).
        litellm_key: Optional override for the LiteLLM proxy key.

    Returns:
        :class:`LogicLMResult` with the formal encoding, solver
        verdict, satisfying model (if any), verbalized answer, the
        ``trusted`` joint, and the underlying premise-capture result
        when the audit ran.
    """
    raw_encoding = _formalize(
        problem_nl=problem_nl,
        backend=backend,
        model=formalize_model,
        timeout=timeout,
        litellm_key=litellm_key,
    )
    resolved_backend, payload = _resolve_backend(raw_encoding, backend)

    solver_model: dict[str, Any] | None = None
    if resolved_backend == "z3":
        out = z3_solve(smtlib=payload, timeout_sec=z3_timeout_sec)
        verdict, solver_model = _z3_verdict(out)
        formal_for_audit = payload
    else:
        expression, operation, symbol = _parse_sympy_block(payload)
        out = sympy_eval(
            expression=expression,
            operation=operation,
            symbol=symbol,
            timeout_sec=sympy_timeout_sec,
        )
        verdict, solver_model = _sympy_verdict(out)
        # Audit sees the SymPy expression + operation header — the
        # premise_capture flavor detector falls back to ``fol`` for
        # non-SMT-LIB inputs, which is the right loosest prompt.
        formal_for_audit = payload

    verbalized = _verbalize(
        problem_nl=problem_nl,
        backend=resolved_backend,
        verdict=verdict,
        solver_model=solver_model,
        model=verbalize_model,
        timeout=timeout,
        litellm_key=litellm_key,
    )

    premise_capture_result: Any | None = None
    audit_trusted = True
    if audit:
        try:
            from lab.bodies._archive.premise_capture import premise_capture as _pc
        except ImportError:
            # Soft handle — if the sibling body is unavailable we skip
            # the audit and refuse to claim trust. Matches Phase 2's
            # "fail closed on missing audit" stance.
            premise_capture_result = None
            audit_trusted = False
        else:
            premise_capture_result = _pc(
                original_nl=problem_nl,
                formal_encoding=formal_for_audit,
                solver_verdict=verdict,
                judge=judge,
                judge_model=judge_model,
                timeout=timeout,
                litellm_key=litellm_key,
            )
            audit_trusted = bool(getattr(premise_capture_result, "trust_verdict", False))

    solver_clean = verdict not in {"ERROR", "TIMEOUT"}
    trusted = solver_clean and audit_trusted

    return LogicLMResult(
        formal_encoding=payload,
        backend=resolved_backend,
        solver_verdict=verdict,
        solver_model=solver_model,
        verbalized=verbalized,
        trusted=trusted,
        premise_capture=premise_capture_result,
    )


__all__ = [
    "LogicLMResult",
    "SolverBackend",
    "logic_lm",
]
