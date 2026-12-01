"""Codebase-QA body — fs_grep + fs_read + fs_list with a question→answer LAR."""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lab.core.settings import get_settings
from lab.platform.agent_runtime import AgentResult, Tool, run_agent

_SYSTEM = """You are the lab's codebase Q&A assistant. The user asks a \
question about a software project; you answer it using three read-only \
tools:

- `fs_grep(pattern, path_glob=None, max_results=20)` — ripgrep for the \
pattern under the root. Returns a list of `{file, line, text}` matches. \
Use this to locate symbols, references, or strings.
- `fs_read(path, start_line=1, end_line=80)` — read a slice of a file. \
ALWAYS pass a tight line range — never re-read whole 1000-line files. \
After fs_grep tells you the relevant line, fs_read a +/- 20-line window.
- `fs_list(subdir='')` — list files/directories under the root. Use to \
get oriented before grepping.

Method:
1. Start with fs_grep on the most specific symbol the question implies.
2. fs_read the most-relevant 1-2 matches for context.
3. If still uncertain, fs_grep variants (snake_case ↔ kebab-case, etc.).
4. When you have enough evidence, write the final answer. Cite specific \
files + line numbers `path/to/file.py:LINE` so the user can navigate.

Don't speculate beyond what the files show. If the codebase doesn't \
contain what the user asked about, say so plainly."""


@dataclass
class CodebaseAnswer:
    """Output of :func:`answer_codebase_question`."""

    answer: str
    tool_calls: int = 0
    stop: str = ""
    files_read: list[str] = field(default_factory=list)
    grep_queries: list[str] = field(default_factory=list)


def _resolve_in_root(root: Path, rel: str) -> Path:
    """Resolve `rel` against `root` and refuse paths that escape.

    `rel` is intentionally a string from the LLM — could be absolute,
    could contain `..` segments, could be a symlink. We resolve to an
    absolute path and require the result to start with the canonical
    root prefix. Raises ValueError on traversal.
    """
    candidate = (root / rel).resolve() if not Path(rel).is_absolute() else Path(rel).resolve()
    root_resolved = root.resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError as exc:
        raise ValueError(f"path {rel!r} resolves outside root {root_resolved}") from exc
    return candidate


def _fs_grep_impl(
    *,
    root: Path,
    grep_log: list[str],
) -> Callable[..., dict[str, Any]]:
    rg = shutil.which("rg")

    def impl(pattern: str, path_glob: str | None = None, max_results: int = 20) -> dict[str, Any]:
        grep_log.append(pattern)
        max_results = max(1, min(int(max_results), 200))
        target = root
        if path_glob:
            try:
                target = _resolve_in_root(root, path_glob)
            except ValueError as exc:
                return {"error": str(exc), "matches": []}
        if rg:
            cmd = [
                rg,
                "--no-heading",
                "--line-number",
                "--max-count",
                str(max_results),
                "--with-filename",
                "-S",
                pattern,
                str(target),
            ]
        else:
            cmd = [
                "grep",
                "-rn",
                "--include=*",
                "-m",
                str(max_results),
                pattern,
                str(target),
            ]
        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            return {"error": f"grep failed: {exc}", "matches": []}
        matches: list[dict[str, Any]] = []
        for line in (res.stdout or "").splitlines()[:max_results]:
            parts = line.split(":", 2)
            if len(parts) < 3:
                continue
            file_path, line_no, text = parts
            try:
                rel = str(Path(file_path).resolve().relative_to(root.resolve()))
            except ValueError:
                rel = file_path
            matches.append({"file": rel, "line": int(line_no), "text": text.rstrip()[:300]})
        return {"matches": matches, "count": len(matches)}

    return impl


def _fs_read_impl(
    *,
    root: Path,
    files_read: list[str],
) -> Callable[..., dict[str, Any]]:
    def impl(path: str, start_line: int = 1, end_line: int = 80) -> dict[str, Any]:
        try:
            resolved = _resolve_in_root(root, path)
        except ValueError as exc:
            return {"error": str(exc)}
        if not resolved.is_file():
            return {"error": f"{path!r} is not a file"}
        files_read.append(str(resolved.relative_to(root.resolve())))
        start_line = max(1, int(start_line))
        end_line = max(start_line, min(int(end_line), start_line + 500))
        try:
            text = resolved.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return {"error": f"read failed: {exc}"}
        lines = text.splitlines()
        slice_ = lines[start_line - 1 : end_line]
        numbered = "\n".join(f"{start_line + i}: {ln}" for i, ln in enumerate(slice_))
        return {
            "path": str(resolved.relative_to(root.resolve())),
            "start_line": start_line,
            "end_line": min(end_line, len(lines)),
            "total_lines": len(lines),
            "text": numbered,
        }

    return impl


def _fs_list_impl(*, root: Path) -> Callable[..., dict[str, Any]]:
    def impl(subdir: str = "") -> dict[str, Any]:
        try:
            target = _resolve_in_root(root, subdir or ".")
        except ValueError as exc:
            return {"error": str(exc)}
        if not target.is_dir():
            return {"error": f"{subdir!r} is not a directory"}
        entries: list[dict[str, Any]] = []
        try:
            for child in sorted(target.iterdir()):
                if child.name.startswith("."):
                    continue
                entries.append(
                    {
                        "name": child.name,
                        "kind": "dir" if child.is_dir() else "file",
                    }
                )
                if len(entries) >= 200:
                    break
        except OSError as exc:
            return {"error": f"list failed: {exc}"}
        return {
            "path": str(target.resolve().relative_to(root.resolve())) or ".",
            "entries": entries,
        }

    return impl


def _final_answer(res: AgentResult) -> str:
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


def _build_tools(
    *,
    root: Path,
    files_read: list[str],
    grep_log: list[str],
) -> list[Tool]:
    return [
        Tool(
            name="fs_grep",
            description=(
                "Regex search across files under the codebase root. Returns "
                "{file, line, text} matches. Use specific patterns; the result "
                "is capped at max_results."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "pattern": {"type": "string"},
                    "path_glob": {"type": "string"},
                    "max_results": {"type": "integer", "minimum": 1, "maximum": 200},
                },
                "required": ["pattern"],
            },
            impl=_fs_grep_impl(root=root, grep_log=grep_log),
            side_effect="read",
        ),
        Tool(
            name="fs_read",
            description=(
                "Read a line-numbered slice of a file. ALWAYS pass a tight "
                "[start_line, end_line] window — re-reading whole files wastes "
                "context."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "start_line": {"type": "integer", "minimum": 1},
                    "end_line": {"type": "integer", "minimum": 1},
                },
                "required": ["path"],
            },
            impl=_fs_read_impl(root=root, files_read=files_read),
            side_effect="read",
        ),
        Tool(
            name="fs_list",
            description=(
                "List immediate children of a directory under the codebase "
                "root. Hidden entries (dotfiles) are excluded."
            ),
            parameters={
                "type": "object",
                "properties": {"subdir": {"type": "string"}},
            },
            impl=_fs_list_impl(root=root),
            side_effect="read",
        ),
    ]


def answer_codebase_question(
    *,
    question: str,
    root: Path | str | None = None,
    model: str = "qwen3-4b-ft-toolcall-q4-latest",
    max_tool_calls: int = 12,
    timeout: int = 90,
    litellm_key: str | None = None,
) -> CodebaseAnswer:
    """Answer ``question`` about the codebase at ``root``.

    The LAR is given three read-only tools scoped to ``root`` (path
    traversal is rejected). Returns :class:`CodebaseAnswer` with the
    final answer plus a list of files actually read and grep queries
    issued — useful for the caller to verify the model did real work
    instead of speculating.
    """
    settings = get_settings()
    key = litellm_key or settings.litellm_key
    resolved_root = Path(root) if root is not None else settings.code_root
    root_path = Path(resolved_root).expanduser().resolve()
    if not root_path.is_dir():
        raise ValueError(f"codebase root {root_path} is not a directory")

    files_read: list[str] = []
    grep_log: list[str] = []
    tools = _build_tools(root=root_path, files_read=files_read, grep_log=grep_log)

    res = run_agent(
        settings=settings,
        litellm_key=key,
        model=model,
        system=_SYSTEM,
        user=(
            f"Codebase root: {root_path}\n\n"
            f"Question:\n{question}\n\n"
            "Search + read, then answer with file:line citations."
        ),
        tools=tools,
        actor="codebase_qa",
        max_turns=max_tool_calls,
        max_tool_calls=max_tool_calls,
        timeout=timeout,
    )
    return CodebaseAnswer(
        answer=_final_answer(res),
        tool_calls=res.tool_calls,
        stop=res.stop_reason,
        files_read=list(dict.fromkeys(files_read)),
        grep_queries=list(dict.fromkeys(grep_log)),
    )


__all__ = ["CodebaseAnswer", "answer_codebase_question"]
