"""coder v2 — whitespace-tolerant ``propose_patch`` matching (ADR-056 fork).

EXP-066 found coder scoring 0/8 in-container. Root cause (traced via the
in-container tool_results, not guessed): the model calls ``propose_patch``
repeatedly but every call fails ``old_text not found`` — v1's
:func:`lab.bodies.coder.body._propose_patch_impl` requires an EXACT substring
match of a multi-line ``old_text``, and the model that was coder's default at
the time (``qwen3-4b-ft-toolcall-q4``, since corrected to ``qwen3-coder-30b``)
couldn't reproduce the file's indentation / trailing whitespace exactly. It
burned all 16 tool calls and returned an empty patch even though its
explanation showed it understood the fix. The tolerant matcher is a robustness
improvement independent of model — any model that gets whitespace slightly
wrong now still lands its edit.

v2's only change: when the exact ``old_text`` substring isn't found, fall back
to matching a contiguous block of lines by their *stripped* content and
replacing that span. Everything else (the other four tools, the system prompt,
the run loop, the return shape) is reused verbatim from v1 — v1 stays importable
and unchanged for the EXP-066 v1-vs-v2 comparison.
"""

from __future__ import annotations

import dataclasses
import difflib
from pathlib import Path
from typing import Any

from lab.bodies.coder import body as v1
from lab.bodies.coder.body import CoderResult
from lab.core.settings import get_settings
from lab.platform.agent_runtime import Tool, run_agent

__all__ = ["CoderResult", "code"]


def _tolerant_locate(current: str, old_text: str) -> tuple[int, int] | None:
    """Find the [start, end) char span in ``current`` matching ``old_text``,
    tolerating per-line leading/trailing whitespace differences.

    Returns None if no contiguous run of lines in ``current`` matches
    ``old_text``'s non-blank lines by their stripped content.
    """
    cur_lines = current.splitlines(keepends=True)
    old_stripped = [ln.strip() for ln in old_text.splitlines()]
    # Trim leading/trailing blank lines from the target block.
    while old_stripped and not old_stripped[0]:
        old_stripped.pop(0)
    while old_stripped and not old_stripped[-1]:
        old_stripped.pop()
    if not old_stripped:
        return None
    n = len(old_stripped)
    # Char offsets of each line start.
    offsets = [0]
    for ln in cur_lines:
        offsets.append(offsets[-1] + len(ln))
    for i in range(len(cur_lines) - n + 1):
        if [cur_lines[i + j].strip() for j in range(n)] == old_stripped:
            return offsets[i], offsets[i + n]
    return None


def _propose_patch_impl_v2(*, root: Path, files_touched: list[str], patches: list[str]) -> Any:
    """v1's propose_patch, but with whitespace-tolerant ``old_text`` matching."""

    def impl(file: str, old_text: str, new_text: str) -> dict[str, Any]:
        try:
            resolved = v1._resolve_in_root(root, file)
        except ValueError as exc:
            return {"error": str(exc)}
        rel = str(resolved.relative_to(root.resolve())) if resolved.exists() else file
        if not isinstance(old_text, str) or not isinstance(new_text, str):
            return {"error": "old_text and new_text must be strings"}
        if resolved.exists():
            try:
                current = resolved.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                return {"error": f"read failed: {exc}"}
            if old_text and old_text in current:
                updated = current.replace(old_text, new_text, 1)
            elif old_text:
                span = _tolerant_locate(current, old_text)
                if span is None:
                    return {"error": f"old_text not found in {rel!r}"}
                start, end = span
                # Preserve a trailing newline if the replaced block had one and
                # the replacement doesn't, so the file stays well-formed.
                repl = new_text
                if current[start:end].endswith("\n") and not repl.endswith("\n"):
                    repl += "\n"
                updated = current[:start] + repl + current[end:]
            else:
                updated = current + new_text
            before = current
        else:
            if old_text:
                return {"error": f"file {rel!r} does not exist; old_text must be empty"}
            before = ""
            updated = new_text
        diff = "".join(
            difflib.unified_diff(
                before.splitlines(keepends=True),
                updated.splitlines(keepends=True),
                fromfile=f"a/{rel}",
                tofile=f"b/{rel}",
                n=3,
            )
        )
        if not diff:
            return {"error": "no-op edit (old_text == new_text)", "file": rel, "diff": ""}
        if rel not in files_touched:
            files_touched.append(rel)
        patches.append(diff)
        return {"file": rel, "diff": diff}

    return impl


def _build_tools_v2(*, root: Path, files_touched: list[str], patches: list[str]) -> list[Tool]:
    """v1's tool list with only the ``propose_patch`` impl swapped for the
    tolerant v2 one (same name/description/params, via dataclasses.replace)."""
    tools = v1._build_tools(root=root, files_touched=files_touched, patches=patches)
    pp = _propose_patch_impl_v2(root=root, files_touched=files_touched, patches=patches)
    return [dataclasses.replace(t, impl=pp) if t.name == "propose_patch" else t for t in tools]


def code(
    *,
    task: str,
    repo_root: str,
    model: str = "qwen3-coder-30b",
    max_tool_calls: int = 16,
    timeout: int = 120,
    num_ctx: int | None = None,
    litellm_key: str | None = None,
) -> dict[str, Any]:
    """coder v2 — same contract as v1.code, with tolerant propose_patch."""
    settings = get_settings()
    key = litellm_key or settings.litellm_key
    root_path = Path(repo_root).expanduser().resolve()
    if not root_path.is_dir():
        raise ValueError(f"repo_root {root_path} is not a directory")

    files_touched: list[str] = []
    patches: list[str] = []
    tools = _build_tools_v2(root=root_path, files_touched=files_touched, patches=patches)

    res = run_agent(
        settings=settings,
        litellm_key=key,
        model=model,
        system=v1._SYSTEM,
        user=(
            f"Repo root: {root_path}\n\n"
            f"Task:\n{task}\n\n"
            "Inspect the repo, then call propose_patch for the edit. "
            "Finish with a short explanation of what you changed and why."
        ),
        tools=tools,
        actor="coder",
        allow_side_effects=frozenset({"read"}),
        max_turns=max_tool_calls,
        max_tool_calls=max_tool_calls,
        timeout=timeout,
        num_ctx=num_ctx,
    )
    return {
        "patch": "".join(patches),
        "files_touched": list(dict.fromkeys(files_touched)),
        "explanation": v1._final_answer(res),
        "tool_results": res.tool_results,
        "tool_calls": res.tool_calls,
        "stop": res.stop_reason,
    }
