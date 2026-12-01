"""Tools for the stats_consultant body.

The single tool ``python_consult`` runs a Python snippet via
``python3 -c "<code>"`` with cwd=$TMPDIR (no project mounts), no stdin,
and a strict timeout. The subprocess inherits the parent's Python
environment, so scipy/numpy are usable (statsmodels too if installed).

This is **NOT a sandbox** — it runs in-process under the lab user. The
authority-union safety story is that the body is documented + tested as
``side_effect="read"``, so a generalist orchestrator wrapping this body
via ``agent_as_tool`` cannot escalate its trust tier through the call.
For a real sandbox (Wave 2: gVisor + numpy/scipy image), see ADR-022 +
the master plan §12 sandboxed tool execution item.
"""

from __future__ import annotations

import subprocess
import tempfile
from typing import Any

from lab.platform.agent_runtime import Tool

#: Hard ceiling — even if the model asks for longer, we cap here.
_MAX_TIMEOUT_SEC = 60

_PYTHON_CONSULT_PARAMS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "code": {
            "type": "string",
            "description": (
                "Python source passed as `-c`. Has access to the lab venv's "
                "scipy + numpy (and statsmodels if installed). cwd is a "
                "fresh tmpdir; no project files visible. Print results to "
                "stdout — the consultant reads stdout to interpret."
            ),
        },
        "timeout_sec": {
            "type": "integer",
            "description": ("Hard kill after this many seconds (default 20, max 60)."),
        },
    },
    "required": ["code"],
}


def python_consult(code: str, timeout_sec: int = 20) -> dict[str, Any]:
    """Run ``python3 -c "<code>"`` in a tmp cwd, capturing stdout/stderr.

    Returns ``{stdout, stderr, exit_code, timed_out}``. No filesystem
    writes outside the per-call tmpdir, which is removed on exit.
    """
    if not code:
        raise ValueError("code must not be empty")
    if timeout_sec <= 0:
        raise ValueError("timeout_sec must be positive")
    if timeout_sec > _MAX_TIMEOUT_SEC:
        timeout_sec = _MAX_TIMEOUT_SEC

    timed_out = False
    with tempfile.TemporaryDirectory(prefix="stats-consult-") as cwd:
        try:
            proc = subprocess.run(
                ["python3", "-c", code],
                cwd=cwd,
                capture_output=True,
                check=False,
                timeout=timeout_sec,
            )
            stdout_b = proc.stdout or b""
            stderr_b = proc.stderr or b""
            exit_code = proc.returncode
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            stdout_b = exc.stdout or b""
            stderr_b = exc.stderr or b""
            exit_code = 124  # GNU `timeout` convention
    return {
        "stdout": stdout_b.decode("utf-8", errors="replace"),
        "stderr": stderr_b.decode("utf-8", errors="replace"),
        "exit_code": exit_code,
        "timed_out": timed_out,
    }


def consult_tools() -> list[Tool]:
    """The stats_consultant's tool list — currently just ``python_consult``."""
    return [
        Tool(
            name="python_consult",
            description=(
                "Run a Python snippet (scipy/numpy available) to compute a "
                "statistical test or sanity-check a result. No filesystem "
                "writes; no network; per-call timeout."
            ),
            parameters=_PYTHON_CONSULT_PARAMS,
            impl=python_consult,
            side_effect="read",
            capability="stats_compute",
        ),
    ]
