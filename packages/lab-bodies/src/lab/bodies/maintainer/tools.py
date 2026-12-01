"""NS-2 Code Maintainer — in-process WRITE tools (Tool ABI, ADR-012 / ADR-013).

These are the maintainer's tool implementations: plain in-process callables (NOT
the sandboxed FastMCP `lab.agent.tools` MCP-subprocess backend — that is the
"#13 future" seam). Every tool is bound to a single WORKSPACE directory that the
caller guarantees is a git-tracked scratch repo, so each mutation is diff-able
and revertible — ADR-013's `write_local` ("reversible local mutation in a
git-tracked workspace").

Safety properties enforced HERE (not by the LLM):
  * PATH CONFINEMENT — every path argument is resolved and must stay inside the
    workspace root; a `..` / absolute-path escape returns an error and never
    touches the filesystem (`_resolve` raises `PathEscape`).
  * COMMAND ALLOWLIST — `mtn_run` only executes a fixed allowlist of program
    heads (pytest / ruff / python). Anything else is refused. The command runs
    with `cwd=workspace`, `shell=False` (argv, no shell metacharacters), and a
    timeout. An allowlist is strictly safer than arbitrary shell, so v0 uses one.

Side-effect classes (drive the ADR-013 gate in run_agent):
  * mtn_read  -> "read"        (no mutation)
  * mtn_write -> "write_local" (reversible file write in the git workspace)
  * mtn_run   -> "write_local" (an allowlisted command MAY mutate the workspace,
                  e.g. write caches / fixtures; classified as write_local, not
                  read, so it goes through the WRITE gate)
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

from lab.platform.agent_runtime import Tool

#: The actor identity the maintainer runs under (must match the authz grant key).
MAINTAINER_ACTOR = "maintainer"

#: Allowlisted program heads for mtn_run. An allowlist (not arbitrary shell) is
#: the safer v0 choice; extend deliberately. `uv` is included so the agent can
#: run `uv run pytest` against a uv-managed scratch repo.
_CMD_ALLOWLIST: frozenset[str] = frozenset({"pytest", "ruff", "python", "python3", "uv"})

#: Modules an interpreter (`python -m <mod>`) may run. Checking only argv[0]'s
#: basename let `python -c "..."` and `python -m http.server` sail through the
#: allowlist (audit correctness #12 / ADR-013). We block `-c` outright and
#: restrict `-m` to these known-safe tool modules.
_INTERP_MODULE_ALLOWLIST: frozenset[str] = frozenset({"pytest", "ruff"})

#: Cap captured output so a single tool result cannot blow the context budget.
_OUTPUT_CAP = 8000


class PathEscape(ValueError):
    """Raised when a path argument resolves outside the workspace root."""


def _resolve(workspace: Path, path: str) -> Path:
    """Resolve `path` relative to `workspace` and assert it stays inside.

    Rejects absolute paths and `..` traversal that would escape the workspace —
    the path-confinement boundary. Does not require the file to exist (writes
    create new files)."""
    root = workspace.resolve()
    candidate = (root / path).resolve()
    if candidate != root and root not in candidate.parents:
        raise PathEscape(f"path escapes workspace: {path!r}")
    return candidate


def _effective_program(parts: list[str]) -> tuple[str, list[str]]:
    """Unwrap ``uv run [opts] <prog> ...`` to the program actually executed.

    Returns ``(program_basename, args_after_program)``. For a bare
    ``python -c ...`` the program is ``python``; for ``uv run pytest -q`` it is
    ``pytest``. Falls back to argv[0] when the shape is unexpected.
    """
    head = Path(parts[0]).name
    if head != "uv":
        return head, parts[1:]
    try:
        idx = parts.index("run") + 1
    except ValueError:
        return head, parts[1:]
    # Skip options passed to `uv run` itself (e.g. --no-sync, --with pkg).
    while idx < len(parts) and parts[idx].startswith("-"):
        idx += 1
    if idx >= len(parts):
        return head, parts[1:]
    return Path(parts[idx]).name, parts[idx + 1 :]


def _logical_program(parts: list[str]) -> str:
    """The logical tool a command runs, unwrapping both ``uv run`` and
    ``python -m <mod>``. So ``python -m pytest -q`` and ``uv run pytest -q`` and
    ``pytest -q`` all map to ``pytest`` — used to match the designated test
    command regardless of how the agent chose to invoke it."""
    prog, rest = _effective_program(parts)
    if prog in ("python", "python3"):
        i = 0
        while i < len(rest):
            tok = rest[i]
            if tok == "-m" and i + 1 < len(rest):
                return Path(rest[i + 1]).name
            if tok.startswith("-m") and len(tok) > 2:
                return Path(tok[2:]).name
            i += 1
    return prog


def _interp_escape_reason(parts: list[str]) -> str | None:
    """Reject interpreter escape hatches: ``python -c <code>`` and
    ``python -m <module>`` for any module not in the module allowlist.

    Only applies when the *effective* program (after unwrapping ``uv run``) is a
    Python interpreter — ``pytest -c pytest.ini`` (a config file, not inline
    code) is left to the path-confinement check. Returns a reason string to
    reject, or None to allow.
    """
    prog, rest = _effective_program(parts)
    if prog not in ("python", "python3"):
        return None
    i = 0
    while i < len(rest):
        tok = rest[i]
        if tok == "-c" or tok.startswith("-c"):
            return "interpreter escape blocked: `python -c` inline code is not allowed"
        if tok == "-m" or tok.startswith("-m"):
            mod = rest[i + 1] if tok == "-m" and i + 1 < len(rest) else tok[2:]
            if mod not in _INTERP_MODULE_ALLOWLIST:
                return (
                    f"interpreter escape blocked: `python -m {mod}` is not allowed "
                    f"(allowed modules: {sorted(_INTERP_MODULE_ALLOWLIST)})"
                )
            i += 2 if tok == "-m" else 1
            continue
        i += 1
    return None


def _confine_path_args(workspace: Path, parts: list[str]) -> str | None:
    """Resolve and confine every path-like argument to the workspace.

    A token is treated as a path when it is absolute (``/x``), home-relative
    (``~/x``), or contains a separator (``sub/dir``). Bare words (flags,
    pytest keywords, module names) are left alone. Any path resolving outside
    the workspace root is rejected. Returns a reason string, or None to allow.
    """
    for tok in parts[1:]:
        if tok.startswith("-"):
            continue
        if not (tok.startswith(("/", "~", "./", "../")) or "/" in tok):
            continue
        expanded = os.path.expanduser(tok)
        try:
            _resolve(workspace, expanded)
        except PathEscape:
            return f"path argument escapes workspace: {tok!r}"
    return None


def make_read(workspace: Path) -> Callable[[str], dict[str, Any]]:
    def mtn_read(path: str) -> dict[str, Any]:
        """Read a file inside the workspace. side_effect="read"."""
        try:
            target = _resolve(workspace, path)
        except PathEscape as exc:
            return {"error": str(exc)}
        if not target.is_file():
            return {"error": f"not a file: {path!r}"}
        return {"path": path, "content": target.read_text(encoding="utf-8")}

    return mtn_read


def make_write(workspace: Path) -> Callable[[str, str], dict[str, Any]]:
    def mtn_write(path: str, content: str) -> dict[str, Any]:
        """Write (overwrite) a file inside the workspace. side_effect="write_local"
        — reversible because the workspace is git-tracked."""
        try:
            target = _resolve(workspace, path)
        except PathEscape as exc:
            return {"error": str(exc)}
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return {"path": path, "bytes_written": len(content.encode("utf-8"))}

    return mtn_write


def make_run(workspace: Path) -> Callable[[str], dict[str, Any]]:
    def mtn_run(cmd: str) -> dict[str, Any]:
        """Run an ALLOWLISTED command (pytest/ruff/python/uv) in the workspace and
        capture its output. side_effect="write_local" (the command may mutate the
        workspace). shell=False, cwd=workspace, timeout-bounded. Returns
        {returncode, stdout, stderr} — returncode==0 is the objective pass signal.
        """
        parts = cmd.split()
        if not parts:
            return {"error": "empty command"}
        head = Path(parts[0]).name  # tolerate e.g. "./python" -> "python"
        if head not in _CMD_ALLOWLIST:
            return {
                "error": (f"command not allowed: {head!r}; allowlist = {sorted(_CMD_ALLOWLIST)}")
            }
        escape = _interp_escape_reason(parts)
        if escape is not None:
            return {"error": escape}
        path_reason = _confine_path_args(workspace, parts)
        if path_reason is not None:
            return {"error": path_reason}
        try:
            proc = subprocess.run(
                parts,
                cwd=str(workspace.resolve()),
                capture_output=True,
                text=True,
                timeout=300,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {"error": "command timed out", "returncode": -1}
        except FileNotFoundError as exc:
            return {"error": f"command not found: {exc}", "returncode": -1}
        return {
            "returncode": proc.returncode,
            "stdout": proc.stdout[-_OUTPUT_CAP:],
            "stderr": proc.stderr[-_OUTPUT_CAP:],
        }

    return mtn_run


# Module-level mtn_run wrapper for re-export/introspection (uses no fixed
# workspace; the real bound impls come from build_tools). Kept for the public
# `lab.maintainer.mtn_run` symbol referenced by callers/tests.
def mtn_run(cmd: str, *, workspace: str) -> dict[str, Any]:
    """Standalone allowlisted run against an explicit workspace path."""
    return make_run(Path(workspace))(cmd)


_READ_PARAMS: dict[str, Any] = {
    "type": "object",
    "properties": {"path": {"type": "string"}},
    "required": ["path"],
}
_WRITE_PARAMS: dict[str, Any] = {
    "type": "object",
    "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
    "required": ["path", "content"],
}
_RUN_PARAMS: dict[str, Any] = {
    "type": "object",
    "properties": {"cmd": {"type": "string"}},
    "required": ["cmd"],
}


def build_tools(workspace: str) -> list[Tool]:
    """The maintainer's three tools, all path-confined to `workspace`.

    side_effects: mtn_read=read, mtn_write=write_local, mtn_run=write_local.
    The workspace MUST be a git-tracked scratch repo so write_local mutations are
    reversible (ADR-013)."""
    root = Path(workspace)
    return [
        Tool(
            name="mtn_read",
            description=(
                "Read a UTF-8 text file inside the workspace (path relative to the "
                "workspace root). Read-only."
            ),
            parameters=_READ_PARAMS,
            impl=make_read(root),
            side_effect="read",
            capability="fs_read",
        ),
        Tool(
            name="mtn_write",
            description=(
                "Overwrite a file inside the workspace with the given content "
                "(creates parent dirs). Reversible: the workspace is git-tracked."
            ),
            parameters=_WRITE_PARAMS,
            impl=make_write(root),
            side_effect="write_local",
            capability="fs_write",
        ),
        Tool(
            name="mtn_run",
            description=(
                "Run an allowlisted command (pytest / ruff / python / uv) in the "
                "workspace and capture stdout/stderr/returncode. returncode==0 "
                "means the tests passed."
            ),
            parameters=_RUN_PARAMS,
            impl=make_run(root),
            side_effect="write_local",
            capability="run_cmd",
        ),
    ]


__all__ = [
    "MAINTAINER_ACTOR",
    "PathEscape",
    "build_tools",
    "make_read",
    "make_run",
    "make_write",
    "mtn_run",
]
