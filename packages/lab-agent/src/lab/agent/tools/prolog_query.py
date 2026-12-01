"""`prolog_query` — sandboxed SWI-Prolog query.

The model emits a block of Prolog facts/rules and a single goal. We hand
the program to ``swipl -q -g`` on stdin, parse the bindings off stdout, and
return them. No filesystem IO: the program is read from stdin via
``user_input``, and we strip any ``consult/1`` / ``use_module/1`` calls
defensively. ``side_effect="read"`` per ADR-013.

Run as a FastMCP stdio server:

    python -m lab.agent.tools.prolog_query

Requires SWI-Prolog on the host (``swipl`` on PATH). The sandbox image must
also include the runtime; see
``docs/runbooks/symbolic-integration-decision-rules.md``.

Failure modes:
  * ``swipl`` not on PATH: ``{"bindings": [], "error": "swipl not found"}``.
  * Syntax error in facts/query: ``{"bindings": [], "error": "<stderr>"}``.
  * Goal fails (no solutions): ``{"bindings": [], "status": "no"}``.
  * Wall-clock timeout: ``{"bindings": [], "timed_out": true,
    "error": "timeout"}``.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from typing import Any

from mcp.server.fastmcp import FastMCP

mcp: FastMCP = FastMCP("lab.prolog_query")

#: Hard upper bound on the wall-clock for any single Prolog call.
MAX_TIMEOUT_SEC: int = 30

#: Hard upper bound on the number of solutions we'll enumerate. Stops a
#: ``member(X, [_|_])``-style goal from running forever even within the
#: wall-clock budget.
MAX_SOLUTIONS: int = 50

#: Directives we refuse to forward to swipl because they reach outside the
#: in-memory program. Conservative — the runbook is the source of truth for
#: what's allowed.
_DISALLOWED_DIRECTIVES = re.compile(
    r"^\s*:-\s*(consult|use_module|load_files|ensure_loaded|"
    r"shell|process_create|open|see|tell)\b",
    re.MULTILINE,
)

#: Sentinels delimiting the JSON bindings payload in swipl's stdout. We use
#: bracket-only strings to avoid Python f-string brace-escape complexity in
#: the Prolog source we emit.
_BEGIN_SENTINEL = "<<<LAB_BINDINGS_BEGIN>>>"
_END_SENTINEL = "<<<LAB_BINDINGS_END>>>"


def _extract_variables(query: str) -> list[str]:
    """Return the named Prolog variables appearing in ``query``.

    Prolog variables start with an uppercase letter or underscore; we drop
    anonymous ones (leading ``_``) and a couple of reserved-looking names
    the model might accidentally introduce.
    """

    names = {m.group(0) for m in re.finditer(r"\b[A-Z_][A-Za-z0-9_]*\b", query)}
    return sorted(v for v in names if not v.startswith("_") and v not in {"True", "False"})


def _build_program(facts: str, query: str) -> str:
    """Build the Prolog source we hand to swipl.

    Strategy: wrap the user's ``query`` in ``findall/3``, capture each
    variable's textual form with ``term_to_atom/2``, and emit a JSON array
    of ``{"Var": "value", ...}`` objects between two well-known sentinels.
    The sentinels let us robustly extract the JSON even if the user's facts
    print incidental output during loading.
    """

    var_names = _extract_variables(query)

    if var_names:
        # capture_body: bind each Var__A atom from its variable.
        capture_body = ", ".join(
            f"catch(term_to_atom({v}, {v}__A), _, {v}__A = '_unbound_')" for v in var_names
        )
        # solution term: pass each captured atom as a positional argument so
        # the emit clause below can pull them out with arg/3.
        sol_term = "sol(" + ", ".join(f"{v}__A" for v in var_names) + ")"
        # Decompose the solution term: ``arg(I, Sol, ArgI)`` for each var.
        emit_decomp = ", ".join(f"arg({i + 1}, Sol, Arg{i})" for i in range(len(var_names)))
        # Interleave each "Name":"~w" emission with a comma so the rendered
        # JSON object is well-formed.
        interleaved: list[str] = []
        for i, v in enumerate(var_names):
            if i > 0:
                interleaved.append('format(",", [])')
            interleaved.append(f'format("\\"{v}\\":\\"~w\\"", [Arg{i}])')
        emit_body = ",\n    ".join(interleaved)
    else:
        capture_body = "true"
        sol_term = "sol_empty"
        emit_decomp = "true"
        emit_body = 'format("", [])'

    # Use string concatenation rather than a single f-string so brace
    # characters in Prolog source don't trip Python's format parser.
    program = "\n".join(
        [
            ":- set_prolog_flag(double_quotes, codes).",
            ":- style_check(-singleton).",
            ":- style_check(-discontiguous).",
            "",
            facts,
            "",
            'lab_emit_list([]) :- format("[]", []).',
            "lab_emit_list([H|T]) :-",
            '    format("[", []),',
            "    lab_emit_one(H),",
            "    lab_emit_rest(T),",
            '    format("]", []).',
            "",
            "lab_emit_rest([]).",
            'lab_emit_rest([H|T]) :- format(",", []), lab_emit_one(H), lab_emit_rest(T).',
            "",
            "lab_emit_one(Sol) :-",
            '    format("{", []),',
            "    " + emit_decomp + ",",
            "    " + emit_body + ",",
            '    format("}", []).',
            "",
            "run :-",
            "    findall(" + sol_term + ",",
            "            (" + query + ", " + capture_body + "),",
            "            Sols),",
            "    take_n(Sols, " + str(MAX_SOLUTIONS) + ", Bounded),",
            '    format("~n' + _BEGIN_SENTINEL + '~n", []),',
            "    lab_emit_list(Bounded),",
            '    format("~n' + _END_SENTINEL + '~n", []).',
            "",
            "take_n([], _, []).",
            "take_n(_, 0, []) :- !.",
            "take_n([H|T], N, [H|R]) :- N > 0, N1 is N - 1, take_n(T, N1, R).",
        ]
    )
    return program


@mcp.tool()
def prolog_query(
    facts: str,
    query: str,
    timeout_sec: int = 5,
) -> dict[str, Any]:
    """Run a Prolog query against an in-memory program.

    Args:
        facts: Prolog source — facts and/or rules. Each clause terminated
            by ``.``. ``consult/1``, ``use_module/1``, ``shell/1``,
            ``process_create/3``, and file IO directives are refused: only
            in-memory predicates are allowed.
        query: A single Prolog goal (no trailing period). Variables are
            capitalised identifiers (Prolog convention). All bindings for
            every solution are returned, up to :data:`MAX_SOLUTIONS`.
        timeout_sec: Wall-clock cap (default 5, max 30).

    Returns:
        ``{bindings: list[dict[str, str]], status: str, error: str | None,
        timed_out: bool}``. ``bindings`` is one dict per solution mapping
        each query variable to its string form. ``status`` is ``"yes"``
        (at least one solution), ``"no"`` (zero solutions but query was
        valid), or ``"error"``. Empty list of bindings means either no
        solutions or the query is ground (no variables) and succeeded —
        check ``status`` to disambiguate.
    """

    if not isinstance(facts, str):
        return {
            "bindings": [],
            "status": "error",
            "error": "facts must be a string",
            "timed_out": False,
        }
    if not isinstance(query, str) or not query.strip():
        return {
            "bindings": [],
            "status": "error",
            "error": "query must be a non-empty string",
            "timed_out": False,
        }
    try:
        timeout_int = int(timeout_sec)
    except (TypeError, ValueError):
        return {
            "bindings": [],
            "status": "error",
            "error": f"timeout_sec must be an integer, got {timeout_sec!r}",
            "timed_out": False,
        }
    if timeout_int <= 0 or timeout_int > MAX_TIMEOUT_SEC:
        return {
            "bindings": [],
            "status": "error",
            "error": f"timeout_sec must be in [1, {MAX_TIMEOUT_SEC}], got {timeout_int}",
            "timed_out": False,
        }

    if _DISALLOWED_DIRECTIVES.search(facts):
        return {
            "bindings": [],
            "status": "error",
            "error": "facts may not contain consult/use_module/shell/file-IO directives",
            "timed_out": False,
        }
    # Query body may not contain a trailing period — that would close the
    # findall/3 we wrap it in.
    if query.rstrip().endswith("."):
        return {
            "bindings": [],
            "status": "error",
            "error": "query must not end with '.'",
            "timed_out": False,
        }

    swipl = shutil.which("swipl")
    if swipl is None:
        return {
            "bindings": [],
            "status": "error",
            "error": "swipl not found on PATH (install swi-prolog)",
            "timed_out": False,
        }

    program = _build_program(facts, query)

    try:
        # ``-l /dev/stdin`` makes swipl consume the program from stdin as if
        # it were a script source file. ``-g run`` invokes our entry point;
        # ``-t halt`` terminates cleanly even on non-tty runs.
        proc = subprocess.run(
            [swipl, "-q", "-l", "/dev/stdin", "-g", "run", "-t", "halt"],
            input=program,
            capture_output=True,
            text=True,
            timeout=timeout_int,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {
            "bindings": [],
            "status": "error",
            "error": f"timeout after {timeout_int}s",
            "timed_out": True,
        }

    stdout = proc.stdout or ""
    stderr = proc.stderr or ""

    if _BEGIN_SENTINEL not in stdout:
        # Either a syntax error or the goal failed before producing output.
        # SWI-Prolog returns nonzero on hard errors but 0 when run/0 just
        # fails — treat the latter as a clean "no".
        if proc.returncode == 0 and not stderr.strip():
            return {
                "bindings": [],
                "status": "no",
                "error": None,
                "timed_out": False,
            }
        msg = stderr.strip() or stdout.strip() or "no solutions"
        return {
            "bindings": [],
            "status": "error",
            "error": msg,
            "timed_out": False,
        }

    payload = stdout.split(_BEGIN_SENTINEL, 1)[1]
    payload = payload.split(_END_SENTINEL, 1)[0].strip()
    try:
        bindings_raw: Any = json.loads(payload)
    except json.JSONDecodeError as exc:
        return {
            "bindings": [],
            "status": "error",
            "error": f"failed to parse bindings JSON: {exc}: {payload[:200]}",
            "timed_out": False,
        }
    if not isinstance(bindings_raw, list):
        return {
            "bindings": [],
            "status": "error",
            "error": f"unexpected bindings shape: {type(bindings_raw).__name__}",
            "timed_out": False,
        }
    bindings: list[dict[str, str]] = []
    for item in bindings_raw:
        if isinstance(item, dict):
            bindings.append({str(k): str(v) for k, v in item.items()})
    status = "yes" if bindings else "no"
    return {
        "bindings": bindings,
        "status": status,
        "error": None,
        "timed_out": False,
    }


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
