"""`z3_solve` — sandboxed SMT solving via the Z3 theorem prover.

The model emits **SMT-LIB v2** source. We hand it to Z3 with a wall-clock and
memory cap, then return a structured `{sat, model, error}` dict. No filesystem
or network IO is performed — Z3 is run purely on the in-memory string. The
tool is therefore `side_effect="read"` per ADR-013 and the authority-union
runbook.

Run as a FastMCP stdio server:

    python -m lab.agent.tools.z3_solve

Failure modes:
  * Parse / lexer error in SMT-LIB source: return ``{"sat": None,
    "model": None, "error": "<message>"}``.
  * Solver returns ``unknown``: ``sat=None``, ``model=None``,
    ``error=None`` (the model can read ``status`` directly).
  * Wall-clock timeout: ``sat=None``, ``timed_out=True``,
    ``error="timeout"``.

The contract is "the model always sees a clean dict; missing infra or
syntax errors are results, not exceptions."
"""

from __future__ import annotations

from typing import Any

import z3
from mcp.server.fastmcp import FastMCP

mcp: FastMCP = FastMCP("lab.z3_solve")

#: Hard upper bound on the wall-clock timeout the model may request. Keeps a
#: single tool call from holding the runtime indefinitely if Z3 gets stuck.
MAX_TIMEOUT_SEC: int = 60

#: Hard upper bound on the memory cap (in MiB). Z3's ``memory_max_size`` is
#: a soft hint to the allocator, but combined with the wall-clock it keeps
#: pathological inputs from OOMing the sandbox.
MAX_MEMORY_MB: int = 1024


def _model_to_dict(model: z3.ModelRef) -> dict[str, str]:
    """Render a Z3 model as ``{decl_name: value_as_string}``.

    Values are stringified because Z3 sorts (Int, Real, Bool, BitVec, arrays,
    datatypes) don't have a canonical JSON representation. The model can
    re-parse the stringified value if it needs to.
    """

    out: dict[str, str] = {}
    for decl in model.decls():
        try:
            value = model[decl]
        except z3.Z3Exception:  # pragma: no cover - defensive
            continue
        out[decl.name()] = str(value)
    return out


@mcp.tool()
def z3_solve(
    smtlib: str,
    timeout_sec: int = 10,
    memory_mb: int = 256,
) -> dict[str, Any]:
    """Solve an SMT-LIB v2 problem with Z3.

    Args:
        smtlib: SMT-LIB v2 source. The string is parsed in a fresh Z3 context
            and asserted into a fresh solver. Multiple ``assert`` statements
            are supported; ``check-sat`` / ``get-model`` directives are
            ignored (we always run ``check`` and return the model on sat).
        timeout_sec: Wall-clock timeout in seconds (default 10, max 60).
            Passed to Z3 via the per-solver ``timeout`` parameter so the
            solver returns ``unknown`` instead of being killed mid-tactic.
        memory_mb: Soft memory cap in MiB (default 256, max 1024). Forwarded
            to ``z3.set_param('memory_max_size', ...)``.

    Returns:
        ``{sat: bool | None, model: dict[str, str] | None, status: str,
        error: str | None, timed_out: bool}``. ``sat`` is True for ``sat``,
        False for ``unsat``, ``None`` for ``unknown`` (or any error path).
        ``model`` is populated only when ``sat is True``.

    Examples:
        >>> z3_solve("(declare-const x Int) (assert (> x 0)) (assert (< x 5))")
        {"sat": True, "model": {"x": "1"}, "status": "sat",
         "error": None, "timed_out": False}
    """

    if not isinstance(smtlib, str) or not smtlib.strip():
        return {
            "sat": None,
            "model": None,
            "status": "error",
            "error": "smtlib must be a non-empty string",
            "timed_out": False,
        }
    try:
        timeout_int = int(timeout_sec)
    except (TypeError, ValueError):
        return {
            "sat": None,
            "model": None,
            "status": "error",
            "error": f"timeout_sec must be an integer, got {timeout_sec!r}",
            "timed_out": False,
        }
    if timeout_int <= 0 or timeout_int > MAX_TIMEOUT_SEC:
        return {
            "sat": None,
            "model": None,
            "status": "error",
            "error": f"timeout_sec must be in [1, {MAX_TIMEOUT_SEC}], got {timeout_int}",
            "timed_out": False,
        }
    try:
        memory_int = int(memory_mb)
    except (TypeError, ValueError):
        return {
            "sat": None,
            "model": None,
            "status": "error",
            "error": f"memory_mb must be an integer, got {memory_mb!r}",
            "timed_out": False,
        }
    if memory_int <= 0 or memory_int > MAX_MEMORY_MB:
        return {
            "sat": None,
            "model": None,
            "status": "error",
            "error": f"memory_mb must be in [1, {MAX_MEMORY_MB}], got {memory_int}",
            "timed_out": False,
        }

    # Soft memory cap is a process-global Z3 param. We set it on every call;
    # it's cheap and keeps a previous caller's choice from leaking through.
    z3.set_param("memory_max_size", memory_int)

    ctx = z3.Context()
    solver = z3.Solver(ctx=ctx)
    # Z3's timeout parameter is in milliseconds. Convert + clamp.
    solver.set("timeout", timeout_int * 1000)

    try:
        assertions = z3.parse_smt2_string(smtlib, ctx=ctx)
    except z3.Z3Exception as exc:
        return {
            "sat": None,
            "model": None,
            "status": "error",
            "error": f"SMT-LIB parse error: {exc}",
            "timed_out": False,
        }

    solver.add(assertions)

    try:
        result = solver.check()
    except z3.Z3Exception as exc:  # pragma: no cover - defensive
        return {
            "sat": None,
            "model": None,
            "status": "error",
            "error": f"solver error: {exc}",
            "timed_out": False,
        }

    if result == z3.sat:
        try:
            model = solver.model()
            model_dict = _model_to_dict(model)
        except z3.Z3Exception as exc:  # pragma: no cover - defensive
            return {
                "sat": True,
                "model": None,
                "status": "sat",
                "error": f"model extraction failed: {exc}",
                "timed_out": False,
            }
        return {
            "sat": True,
            "model": model_dict,
            "status": "sat",
            "error": None,
            "timed_out": False,
        }
    if result == z3.unsat:
        return {
            "sat": False,
            "model": None,
            "status": "unsat",
            "error": None,
            "timed_out": False,
        }
    # z3.unknown — most often a timeout; check the reason to be sure.
    reason = solver.reason_unknown()
    timed_out = "timeout" in reason.lower() or "canceled" in reason.lower()
    return {
        "sat": None,
        "model": None,
        "status": "unknown",
        "error": f"timeout (reason: {reason})" if timed_out else reason,
        "timed_out": timed_out,
    }


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
