"""`lean_check` — sandboxed Lean 4 + Mathlib proof verification.

The model emits a Lean 4 theorem statement and a proof term/tactic block. We
assemble a single ``.lean`` source file in a tmpdir, hand it to the ``lean``
binary, and parse stdout+stderr for the kernel's verdict. No network IO; the
only filesystem touch is the per-call tmpdir that ``TemporaryDirectory``
cleans up. The tool is therefore ``side_effect="external_read"`` per ADR-013
(spawning an external interpreter binary that reads no user state).

Run as a FastMCP stdio server::

    python -m lab.agent.tools.lean_check

Phase 0 #7 of the 2026-06-18 agent-build plan. This is a **tool primitive**,
not a full integration — the strategic Phase 2 ``theorem_prover`` body
(``packages/lab-bodies/src/lab/bodies/theorem_prover/``) will wrap this with
planning + iteration. See ``docs/runbooks/lean-4-integration.md`` for the
broader install/operations notes.

Failure modes (every one returns a clean dict, never raises):

* ``lean`` binary not on PATH: ``{status: "unavailable",
  reason: "lean binary not found", ...}``.
* Mathlib import requested but Lean rejects the import: ``status="unavailable",
  reason="mathlib import failed"``.
* Wall-clock timeout: ``status="timed_out", verified=False``.
* Lean kernel rejects the proof: ``status="rejected", verified=False`` with
  the kernel's diagnostic in ``output``.
* Proof contains ``sorry`` placeholder: ``status="partial", verified=False``.
* Kernel accepts the proof: ``status="accepted", verified=True``.

The contract is "the model always sees a clean dict; missing infra or
syntax errors are results, not exceptions" — matches ``z3_solve`` /
``prolog_query`` / ``sympy_eval``.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

mcp: FastMCP = FastMCP("lab.lean_check")

#: Hard upper bound on the wall-clock the model may request for a single
#: ``lean_check`` invocation. Lean's cold start (especially with Mathlib
#: imports) can be slow; 120s is the operational ceiling.
MAX_TIMEOUT_SEC: int = 120

#: When set to a Mathlib4 project root (containing a ``lean-toolchain``
#: file and a built ``.lake/build/lib/lean/Mathlib/`` tree), the tool
#: invokes ``lake env lean`` from inside that directory instead of bare
#: ``lean``. This is how Mathlib's import search path gets composed —
#: doing it via env var (vs. hardcoding) keeps the host-no-Mathlib path
#: working unchanged. Set by the with-lean container spec; unset on bare
#: hosts.
_MATHLIB_DIR_ENV = "LAB_MATHLIB_DIR"

#: Default imports when none are supplied. Empty by default — non-Mathlib
#: mode keeps the tool fast (sub-second on warm Lean). The model must
#: opt in to ``["Mathlib.Tactic"]`` when it needs ``norm_num`` / ``ring``
#: / ``linarith`` etc.
_DEFAULT_IMPORTS: list[str] = []


def _lean_available() -> bool:
    """Return True iff a ``lean`` binary is discoverable on PATH.

    Pure ``shutil.which`` check — no subprocess call. Used by the soft-
    degrade contract and by the test suite's skipif guard.
    """

    return shutil.which("lean") is not None


def _assemble_source(*, theorem: str, proof: str, imports: list[str]) -> str:
    """Concatenate imports + theorem + proof into a single Lean source.

    No sanitization beyond joining text — the subprocess boundary plus
    Lean's own parser are the real isolation. Trailing newline ensures
    Lean treats the proof as a complete declaration.
    """

    lines: list[str] = []
    for imp in imports:
        lines.append(f"import {imp}")
    if imports:
        lines.append("")
    lines.append(theorem.rstrip())
    lines.append(proof.rstrip())
    return "\n".join(lines) + "\n"


#: Lean's canonical "this proof skipped a goal" warning. Lean 4.31+
#: emits this with backticks; older docs/examples show straight quotes.
#: We accept either to be forward-compatible.
_SORRY_WARNING_MARKERS = (
    "declaration uses `sorry`",
    "declaration uses 'sorry'",
)


def _classify_output(*, returncode: int, output: str) -> tuple[bool, str]:
    """Map Lean's exit + diagnostics to ``(verified, status)``.

    Lean's exit code is the only authoritative signal:

    * exit 0 → kernel typechecked the file → ``accepted``, unless the
      proof used ``sorry`` (Lean still exits 0; it emits a specific
      warning ``declaration uses \\`sorry\\``` so we can detect it and
      downgrade to ``partial``).
    * non-zero exit → kernel rejected → ``rejected``.

    Other warnings (linter, deprecation, ``unusedSimpArgs``,
    ``Mathlib`` style hints, etc.) do NOT downgrade ``accepted``. Earlier
    the classifier conflated "any output containing 'warning'" with
    failure, which silently dropped proofs that Lean had verified —
    surfaced by the EXP-046 smoke on 2026-06-20.
    """

    if returncode == 0:
        low = output.lower()
        if any(marker in low for marker in _SORRY_WARNING_MARKERS):
            return False, "partial"
        return True, "accepted"
    return False, "rejected"


@mcp.tool()
def lean_check(
    theorem: str,
    proof: str,
    *,
    timeout_sec: int = 30,
    imports: list[str] | None = None,
) -> dict[str, Any]:
    """Verify a Lean 4 theorem + proof via the host ``lean`` binary.

    Args:
        theorem: A Lean 4 theorem declaration, e.g.
            ``"theorem ex1 : 1 + 1 = 2"``. The ``:= ...`` proof body may
            be included here or supplied separately via ``proof``.
        proof: The proof term or tactic block, e.g. ``":= rfl"`` or
            ``":= by norm_num"``. If ``theorem`` already terminates the
            declaration, ``proof`` may be empty.
        timeout_sec: Wall-clock cap on the ``lean`` invocation (default
            30, max 120). Cold Lean + Mathlib can exceed 30s; bump if
            ``Mathlib.Tactic`` is in ``imports``.
        imports: Optional list of Lean module paths to ``import`` before
            the theorem (e.g. ``["Mathlib.Tactic"]``). Empty by default
            so non-Mathlib checks stay fast.

    Returns:
        ``{verified: bool, status: str, output: str, elapsed_ms: int,
        reason: str | None}``. ``status`` is one of:

        * ``"accepted"`` — kernel verified the proof.
        * ``"rejected"`` — kernel rejected the proof (typecheck error).
        * ``"partial"`` — proof contains ``sorry``; not a verification.
        * ``"timed_out"`` — wall-clock hit before Lean returned.
        * ``"unavailable"`` — ``lean`` not on PATH, or required Mathlib
          imports could not be resolved on this host. ``reason``
          carries the explanation; soft-degrade contract.
        * ``"error"`` — input validation failed (empty theorem etc).

    Examples:
        >>> lean_check("theorem ex : 1 + 1 = 2", ":= rfl")
        {"verified": True, "status": "accepted", "output": "",
         "elapsed_ms": 412, "reason": None}
    """

    if not isinstance(theorem, str) or not theorem.strip():
        return {
            "verified": False,
            "status": "error",
            "output": "",
            "elapsed_ms": 0,
            "reason": "theorem must be a non-empty string",
        }
    if not isinstance(proof, str):
        return {
            "verified": False,
            "status": "error",
            "output": "",
            "elapsed_ms": 0,
            "reason": "proof must be a string (may be empty if theorem self-terminates)",
        }
    try:
        timeout_int = int(timeout_sec)
    except (TypeError, ValueError):
        return {
            "verified": False,
            "status": "error",
            "output": "",
            "elapsed_ms": 0,
            "reason": f"timeout_sec must be an integer, got {timeout_sec!r}",
        }
    if timeout_int <= 0 or timeout_int > MAX_TIMEOUT_SEC:
        return {
            "verified": False,
            "status": "error",
            "output": "",
            "elapsed_ms": 0,
            "reason": f"timeout_sec must be in [1, {MAX_TIMEOUT_SEC}], got {timeout_int}",
        }

    resolved_imports = list(imports) if imports else list(_DEFAULT_IMPORTS)
    if not all(isinstance(imp, str) and imp.strip() for imp in resolved_imports):
        return {
            "verified": False,
            "status": "error",
            "output": "",
            "elapsed_ms": 0,
            "reason": "imports must be a list of non-empty strings",
        }

    lean_bin = shutil.which("lean")
    if lean_bin is None:
        return {
            "verified": False,
            "status": "unavailable",
            "output": "",
            "elapsed_ms": 0,
            "reason": "lean binary not found",
        }

    # If LAB_MATHLIB_DIR is set + present, run via `lake env lean` so the
    # mathlib4 project's transitive search path resolves Mathlib imports.
    # Otherwise fall through to bare `lean` (legacy / no-mathlib hosts).
    mathlib_dir: Path | None = None
    lake_bin: str | None = None
    mathlib_env = os.environ.get(_MATHLIB_DIR_ENV)
    if mathlib_env:
        candidate = Path(mathlib_env)
        if (candidate / "lean-toolchain").is_file():
            mathlib_dir = candidate
            lake_bin = shutil.which("lake")
            if lake_bin is None:
                return {
                    "verified": False,
                    "status": "unavailable",
                    "output": "",
                    "elapsed_ms": 0,
                    "reason": (f"{_MATHLIB_DIR_ENV} is set but `lake` binary not on PATH"),
                }

    source = _assemble_source(theorem=theorem, proof=proof, imports=resolved_imports)

    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="lab-lean-") as td:
        path = Path(td) / "submission.lean"
        path.write_text(source, encoding="utf-8")
        if mathlib_dir is not None and lake_bin is not None:
            cmd = [lake_bin, "env", "lean", str(path)]
            cwd: str = str(mathlib_dir)
        else:
            cmd = [lean_bin, str(path)]
            cwd = td
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout_int,
                check=False,
                cwd=cwd,
            )
        except subprocess.TimeoutExpired as exc:
            # subprocess.TimeoutExpired.stdout/stderr are typed as
            # `bytes | str | None` in typeshed; narrow via str() coercion
            # for the timeout-message text we surface (Lean's failure mode
            # is interactive prompt, output is ASCII text either way).
            output_text = str(exc.stdout or "") + str(exc.stderr or "")
            return {
                "verified": False,
                "status": "timed_out",
                "output": output_text,
                "elapsed_ms": int((time.monotonic() - started) * 1000),
                "reason": f"lean exceeded {timeout_int}s",
            }
        except OSError as exc:  # pragma: no cover - defensive
            return {
                "verified": False,
                "status": "unavailable",
                "output": "",
                "elapsed_ms": int((time.monotonic() - started) * 1000),
                "reason": f"failed to spawn lean: {exc}",
            }

    elapsed_ms = int((time.monotonic() - started) * 1000)
    output = (result.stdout or "") + (result.stderr or "")

    # Mathlib import failure → soft-degrade to "unavailable" so callers can
    # route around a host that lacks Mathlib without us mis-classifying it
    # as a rejected proof.
    low = output.lower()
    if resolved_imports and ("unknown module" in low or "unknown package" in low):
        return {
            "verified": False,
            "status": "unavailable",
            "output": output,
            "elapsed_ms": elapsed_ms,
            "reason": "mathlib import failed (mathlib not configured on this host)",
        }

    verified, status = _classify_output(returncode=result.returncode, output=output)
    return {
        "verified": verified,
        "status": status,
        "output": output,
        "elapsed_ms": elapsed_ms,
        "reason": None,
    }


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
