"""`pddl_solve` — classical-planning bridge via Fast Downward.

The model emits a PDDL domain and problem; we hand both to the host's
Fast Downward binary as a subprocess, parse the plan output, and return
the action sequence. No network IO; the only filesystem touch is the
per-call tmpdir that ``TemporaryDirectory`` cleans up. The tool is
``side_effect="external_read"`` per ADR-013 (spawning an external
planner binary that reads no user state).

Run as a FastMCP stdio server::

    python -m lab.agent.tools.pddl_solve

Phase 2 of the 2026-06-18 agent-build plan. This is a **tool primitive**,
not a full integration — the strategic ``pddl_planner`` body
(``packages/lab-bodies/src/lab/bodies/pddl_planner/``) wraps this with
NL → PDDL formalization, solver call, and plan verbalization.

Failure modes (every one returns a clean dict, never raises):

* ``downward`` / ``fast-downward`` binary not on PATH:
  ``status="unavailable", reason="downward binary not found"``.
* PDDL parse failure: ``status="parse_error"`` with the planner's
  diagnostic in ``raw_output``.
* Planner determines no plan exists for the problem: ``status="no_plan"``.
* Wall-clock timeout: ``status="timeout", plan=None``.
* Plan found: ``status="plan_found"`` with the action sequence in
  ``plan`` (list of strings, lowercased, parens stripped).

The contract is "the model always sees a clean dict; missing infra or
parse errors are results, not exceptions" — matches ``lean_check`` /
``prolog_query`` / ``z3_solve`` / ``sympy_eval``.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

mcp: FastMCP = FastMCP("lab.pddl_solve")

#: Hard upper bound on the wall-clock the model may request for a single
#: ``pddl_solve`` invocation. Fast Downward's astar(lmcut()) can be
#: expensive on large blocksworld instances; 300s is the ceiling.
MAX_TIMEOUT_SEC: int = 300

#: Candidate binary names for Fast Downward. Different distros and pip
#: wrappers ship the planner under different names; we try them in this
#: order. The first one found on PATH wins.
_DOWNWARD_CANDIDATES: tuple[str, ...] = ("downward", "fast-downward", "fast_downward")

#: Default search configuration. ``astar(lmcut())`` is the canonical
#: optimal-planning baseline — admissible heuristic, A*, guaranteed
#: optimal plan when one exists. The body can override via search_config.
_DEFAULT_SEARCH: str = "astar(lmcut())"


def _downward_binary() -> str | None:
    """Return the first Fast Downward binary found on PATH, else None.

    Pure ``shutil.which`` check — no subprocess call. Used by the soft-
    degrade contract and by the test suite's skipif guard.
    """

    for name in _DOWNWARD_CANDIDATES:
        path = shutil.which(name)
        if path is not None:
            return path
    return None


def _downward_available() -> bool:
    """Return True iff a Fast Downward binary is discoverable on PATH."""

    return _downward_binary() is not None


def _parse_plan_file(plan_path: Path) -> list[str]:
    """Parse a Fast Downward ``sas_plan`` file into a list of action strings.

    Fast Downward writes one action per line in parenthesized form,
    e.g. ``(pick-up a)`` / ``(stack a b)``. Comments (``;``) and blank
    lines are skipped. We strip the outer parens and normalise
    whitespace so downstream consumers get a clean ``"pick-up a"`` form.
    """

    actions: list[str] = []
    for raw_line in plan_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("(") and line.endswith(")"):
            inner = line[1:-1].strip()
            if inner:
                actions.append(" ".join(inner.split()))
        else:
            actions.append(line)
    return actions


def _classify_output(
    *, returncode: int, output: str, plan: list[str] | None
) -> tuple[str, str | None]:
    """Map planner exit + diagnostics to ``(status, reason)``.

    Fast Downward exit codes are documented but vary by build; we lean
    on the output text for the bright lines (parse error / no plan)
    and fall back to "no_plan" on a clean exit with no plan file.
    """

    low = output.lower()
    if plan is not None:
        return "plan_found", None
    if "parsing problem" in low and ("error" in low or "syntax error" in low):
        return "parse_error", "PDDL parse failure"
    if "translate" in low and "error" in low:
        return "parse_error", "PDDL translate failure"
    if "search stopped without finding a solution" in low or "task is provably unsolvable" in low:
        return "no_plan", "planner proved no solution exists"
    if returncode != 0:
        return "parse_error", f"planner exited with code {returncode}"
    return "no_plan", "no plan emitted"


@mcp.tool()
def pddl_solve(
    *,
    domain: str,
    problem: str,
    timeout_sec: int = 30,
    search_config: str | None = None,
) -> dict[str, Any]:
    """Solve a PDDL planning problem via the host Fast Downward binary.

    Args:
        domain: PDDL domain source (``(define (domain ...) ...)``).
        problem: PDDL problem source (``(define (problem ...) ...)``).
        timeout_sec: Wall-clock cap on the planner invocation (default
            30, max 300). Optimal planning with ``lmcut`` can be
            expensive on instances with deep goal stacks.
        search_config: Optional Fast Downward search config string
            (e.g. ``"astar(lmcut())"``, ``"lazy_greedy([ff()])"``).
            Defaults to ``"astar(lmcut())"`` — the canonical optimal
            baseline.

    Returns:
        ``{status, plan, runtime_sec, raw_output, reason}``.

        * ``status`` — one of ``"plan_found"``, ``"no_plan"``,
          ``"timeout"``, ``"parse_error"``, ``"unavailable"``.
        * ``plan`` — list of action strings (without surrounding parens)
          when ``status == "plan_found"``, else ``None``.
        * ``runtime_sec`` — wall-clock seconds the planner spent.
        * ``raw_output`` — combined stdout+stderr from the planner,
          truncated to 8 KiB.
        * ``reason`` — short human-readable explanation when not
          ``"plan_found"``, else ``None``.

    Examples:
        >>> pddl_solve(domain=BLOCKS_DOMAIN, problem=BLOCKS_PROBLEM)
        {"status": "plan_found", "plan": ["pick-up a", "stack a b"],
         "runtime_sec": 0.21, "raw_output": "...", "reason": None}
    """

    if not isinstance(domain, str) or not domain.strip():
        return {
            "status": "parse_error",
            "plan": None,
            "runtime_sec": 0.0,
            "raw_output": "",
            "reason": "domain must be a non-empty string",
        }
    if not isinstance(problem, str) or not problem.strip():
        return {
            "status": "parse_error",
            "plan": None,
            "runtime_sec": 0.0,
            "raw_output": "",
            "reason": "problem must be a non-empty string",
        }
    try:
        timeout_int = int(timeout_sec)
    except (TypeError, ValueError):
        return {
            "status": "parse_error",
            "plan": None,
            "runtime_sec": 0.0,
            "raw_output": "",
            "reason": f"timeout_sec must be an integer, got {timeout_sec!r}",
        }
    if timeout_int <= 0 or timeout_int > MAX_TIMEOUT_SEC:
        return {
            "status": "parse_error",
            "plan": None,
            "runtime_sec": 0.0,
            "raw_output": "",
            "reason": f"timeout_sec must be in [1, {MAX_TIMEOUT_SEC}], got {timeout_int}",
        }

    search = search_config if (search_config and search_config.strip()) else _DEFAULT_SEARCH

    binary = _downward_binary()
    if binary is None:
        return {
            "status": "unavailable",
            "plan": None,
            "runtime_sec": 0.0,
            "raw_output": "",
            "reason": "downward binary not found",
        }

    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="lab-pddl-") as td:
        tdpath = Path(td)
        domain_path = tdpath / "domain.pddl"
        problem_path = tdpath / "problem.pddl"
        plan_path = tdpath / "sas_plan"
        domain_path.write_text(domain, encoding="utf-8")
        problem_path.write_text(problem, encoding="utf-8")

        argv = [
            binary,
            "--plan-file",
            str(plan_path),
            str(domain_path),
            str(problem_path),
            "--search",
            search,
        ]
        try:
            result = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                timeout=timeout_int,
                check=False,
                cwd=td,
            )
        except subprocess.TimeoutExpired as exc:
            output = ""
            if isinstance(exc.stdout, str):
                output += exc.stdout
            if isinstance(exc.stderr, str):
                output += exc.stderr
            return {
                "status": "timeout",
                "plan": None,
                "runtime_sec": time.monotonic() - started,
                "raw_output": output[:8192],
                "reason": f"downward exceeded {timeout_int}s",
            }
        except OSError as exc:  # pragma: no cover - defensive
            return {
                "status": "unavailable",
                "plan": None,
                "runtime_sec": time.monotonic() - started,
                "raw_output": "",
                "reason": f"failed to spawn downward: {exc}",
            }

        runtime = time.monotonic() - started
        output = (result.stdout or "") + (result.stderr or "")

        plan: list[str] | None = None
        if plan_path.exists():
            try:
                parsed = _parse_plan_file(plan_path)
            except OSError:
                parsed = []
            if parsed:
                plan = parsed

        # Some Fast Downward builds emit ``sas_plan.1``, ``sas_plan.2``, ...
        # when running anytime search; pick the last one (best plan).
        if plan is None:
            siblings = sorted(
                (p for p in tdpath.glob("sas_plan*") if p.is_file()),
                key=lambda p: p.name,
            )
            if siblings:
                try:
                    parsed = _parse_plan_file(siblings[-1])
                except OSError:
                    parsed = []
                if parsed:
                    plan = parsed

    status, reason = _classify_output(returncode=result.returncode, output=output, plan=plan)
    return {
        "status": status,
        "plan": plan,
        "runtime_sec": runtime,
        "raw_output": output[:8192],
        "reason": reason,
    }


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
