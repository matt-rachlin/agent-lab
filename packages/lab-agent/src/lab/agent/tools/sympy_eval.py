"""`sympy_eval` — symbolic mathematics via SymPy.

The model emits a SymPy expression (or a system + target) as a string. The
tool parses it with the locked-down ``sympy.parsing.sympy_parser`` and runs
one of a small set of canonical operations: ``simplify``, ``solve``,
``diff``, ``integrate``, ``factor``, ``expand``. No filesystem or network
IO — pure symbolic computation — so ``side_effect="read"``.

Run as a FastMCP stdio server:

    python -m lab.agent.tools.sympy_eval

Why a fixed operation enum (rather than ``sympify`` + free-form
``eval(...)``)?  ``parse_expr`` with the default transformations is already
safer than ``eval``, but a narrow tool surface lets the model pick the right
verb up-front and lets the tool reject malformed requests cleanly.
"""

from __future__ import annotations

import multiprocessing
from typing import Any

from mcp.server.fastmcp import FastMCP

mcp: FastMCP = FastMCP("lab.sympy_eval")

#: Supported operations. Each one's signature is enforced below.
_OPERATIONS = frozenset(
    {
        "simplify",
        "solve",
        "diff",
        "integrate",
        "factor",
        "expand",
        "evalf",
    }
)

#: Hard upper bound on the wall-clock for any single call. SymPy can recurse
#: deep on pathological inputs, so we run in a child process and kill it.
MAX_TIMEOUT_SEC: int = 30

#: Cap on the source length we'll even attempt to parse. SymPy's parser is
#: O(N) but downstream rewrites can blow up exponentially.
MAX_EXPR_LEN: int = 4000


def _worker(
    expr: str,
    operation: str,
    symbol: str | None,
    queue: multiprocessing.Queue,  # type: ignore[type-arg]
) -> None:
    """Run the SymPy operation in a child process and push the result.

    A failure inside the worker is reported as ``{"error": "..."}``; the
    parent process turns that into the tool's standard error shape.
    """

    try:
        import sympy as sp
        from sympy.parsing.sympy_parser import parse_expr

        # ``evaluate=False`` keeps the expression structural; downstream
        # ops will simplify as needed. Default transformations only — no
        # implicit multiplication or function-call expansion that could
        # surprise the model.
        parsed = parse_expr(expr, evaluate=False)

        if operation == "simplify":
            result = sp.simplify(parsed)
        elif operation == "solve":
            if symbol is None:
                # Solve for the first free symbol — matches SymPy's default.
                result = sp.solve(parsed)
            else:
                sym = sp.Symbol(symbol)
                result = sp.solve(parsed, sym)
        elif operation == "diff":
            sym = sp.Symbol(symbol) if symbol else None
            result = sp.diff(parsed, sym) if sym is not None else sp.diff(parsed)
        elif operation == "integrate":
            sym = sp.Symbol(symbol) if symbol else None
            result = sp.integrate(parsed, sym) if sym is not None else sp.integrate(parsed)
        elif operation == "factor":
            result = sp.factor(parsed)
        elif operation == "expand":
            result = sp.expand(parsed)
        elif operation == "evalf":
            result = parsed.evalf()
        else:  # pragma: no cover - guarded above
            raise ValueError(f"unsupported operation {operation!r}")

        queue.put({"result": str(result), "latex": sp.latex(result)})
    except Exception as exc:
        # Surface any SymPy failure as a structured error; the parent
        # process turns this into the tool's standard error shape.
        queue.put({"error": f"{type(exc).__name__}: {exc}"})


@mcp.tool()
def sympy_eval(
    expression: str,
    operation: str = "simplify",
    symbol: str | None = None,
    timeout_sec: int = 5,
) -> dict[str, Any]:
    """Run a SymPy operation on a parsed expression.

    Args:
        expression: SymPy-parsable expression. Parsed with
            ``sympy.parsing.sympy_parser.parse_expr`` and the default
            transformations — no implicit multiplication, no function
            substitution. For ``solve``, pass the equation as ``lhs - rhs``
            (e.g. ``"x**2 - 4"`` to solve ``x**2 == 4``).
        operation: One of ``simplify | solve | diff | integrate | factor |
            expand | evalf``. Default ``simplify``.
        symbol: Variable to differentiate, integrate, or solve for. Optional
            — operations fall back to their SymPy default (first free
            symbol).
        timeout_sec: Wall-clock cap (default 5, max 30). The worker runs in
            a child process and is killed on overrun.

    Returns:
        ``{result: str | None, latex: str | None, error: str | None,
        timed_out: bool}``. ``result`` is the stringified SymPy expression;
        ``latex`` is its LaTeX rendering for downstream display.
    """

    if not isinstance(expression, str) or not expression.strip():
        return {
            "result": None,
            "latex": None,
            "error": "expression must be a non-empty string",
            "timed_out": False,
        }
    if len(expression) > MAX_EXPR_LEN:
        return {
            "result": None,
            "latex": None,
            "error": f"expression exceeds {MAX_EXPR_LEN} chars",
            "timed_out": False,
        }
    if operation not in _OPERATIONS:
        return {
            "result": None,
            "latex": None,
            "error": (f"operation must be one of {sorted(_OPERATIONS)}, got {operation!r}"),
            "timed_out": False,
        }
    try:
        timeout_int = int(timeout_sec)
    except (TypeError, ValueError):
        return {
            "result": None,
            "latex": None,
            "error": f"timeout_sec must be an integer, got {timeout_sec!r}",
            "timed_out": False,
        }
    if timeout_int <= 0 or timeout_int > MAX_TIMEOUT_SEC:
        return {
            "result": None,
            "latex": None,
            "error": f"timeout_sec must be in [1, {MAX_TIMEOUT_SEC}], got {timeout_int}",
            "timed_out": False,
        }
    if symbol is not None and not isinstance(symbol, str):
        return {
            "result": None,
            "latex": None,
            "error": f"symbol must be a string or None, got {type(symbol).__name__}",
            "timed_out": False,
        }

    # Run in a child process so we can wall-clock kill pathological inputs.
    # ``spawn`` keeps the worker free of inherited file descriptors that
    # would otherwise complicate sandbox accounting.
    ctx = multiprocessing.get_context("spawn")
    queue: multiprocessing.Queue = ctx.Queue()  # type: ignore[type-arg]
    proc = ctx.Process(target=_worker, args=(expression, operation, symbol, queue))
    proc.start()
    proc.join(timeout=timeout_int)

    if proc.is_alive():
        proc.terminate()
        proc.join(timeout=1.0)
        if proc.is_alive():  # pragma: no cover - defensive
            proc.kill()
            proc.join()
        return {
            "result": None,
            "latex": None,
            "error": f"timeout after {timeout_int}s",
            "timed_out": True,
        }

    if queue.empty():
        return {
            "result": None,
            "latex": None,
            "error": f"worker exited without result (exit_code={proc.exitcode})",
            "timed_out": False,
        }

    payload: dict[str, Any] = queue.get()
    if "error" in payload:
        return {
            "result": None,
            "latex": None,
            "error": payload["error"],
            "timed_out": False,
        }
    return {
        "result": payload["result"],
        "latex": payload["latex"],
        "error": None,
        "timed_out": False,
    }


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
