"""Commit-message body — staged-diff → conventional commit message."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from lab.core.settings import get_settings
from lab.platform.agent_runtime import AgentResult, run_agent

_SYSTEM = """You are the lab's commit message writer. Given the staged \
diff, you produce a conventional-commits-style message.

Format your entire response as:

```
<type>(<scope>): <short subject line, imperative mood, ≤70 chars>

<optional body paragraph(s), wrapped at 80 cols, explaining WHY the \
change was made, not WHAT changed (the diff already shows the what)>
```

Types: feat, fix, refactor, perf, test, docs, chore, build, ci.
Scope: a short noun naming the area touched (component name, package, \
file family). Optional — omit `(<scope>)` if the change is broad.

Hard rules:
- Subject line is imperative ("add", not "added").
- No trailing period on the subject line.
- Don't restate the diff. Don't list filenames.
- One blank line between subject and body.
- If the change is genuinely one-line obvious, OMIT the body entirely.
- Skip preamble. Output ONLY the commit message."""


@dataclass
class CommitMessage:
    """Output of :func:`generate_commit_message`."""

    message: str
    diff_lines: int
    repo_root: str
    stop: str = ""


def _staged_diff(*, repo_root: Path, max_lines: int = 800) -> str:
    """Return ``git diff --cached`` for ``repo_root`` (truncated to
    ``max_lines`` lines so very large stages don't blow the context)."""
    try:
        res = subprocess.run(
            ["git", "-C", str(repo_root), "diff", "--cached", "--no-color"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return ""
    if res.returncode != 0:
        return ""
    text = res.stdout or ""
    lines = text.splitlines()
    if len(lines) <= max_lines:
        return text
    truncated = lines[:max_lines]
    truncated.append(f"... [{len(lines) - max_lines} more lines truncated]")
    return "\n".join(truncated)


def _final_assistant(res: AgentResult) -> str:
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


def _strip_fences(text: str) -> str:
    """Remove leading/trailing ``` fences if present."""
    stripped = text.strip()
    if stripped.startswith("```"):
        first_nl = stripped.find("\n")
        if first_nl != -1:
            stripped = stripped[first_nl + 1 :]
        if stripped.endswith("```"):
            stripped = stripped[:-3]
    return stripped.strip()


def generate_commit_message(
    *,
    repo_root: Path | str | None = None,
    diff: str | None = None,
    model: str = "qwen3-4b-ft-toolcall-q4-latest",
    max_turns: int = 2,
    timeout: int = 60,
    litellm_key: str | None = None,
) -> CommitMessage:
    """Produce a conventional-commits message for the staged diff.

    If ``diff`` is passed, use it directly (testing path); otherwise
    shell out to ``git diff --cached`` against ``repo_root``. Returns
    :class:`CommitMessage` with the message stripped of any leading
    code fence the model emitted.
    """
    settings = get_settings()
    key = litellm_key or settings.litellm_key
    resolved = Path(repo_root) if repo_root is not None else settings.code_root
    root = Path(resolved).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"repo_root {root} is not a directory")

    diff_text = diff if diff is not None else _staged_diff(repo_root=root)
    diff_lines = len(diff_text.splitlines()) if diff_text else 0
    if not diff_text.strip():
        return CommitMessage(
            message="(no staged changes)",
            diff_lines=0,
            repo_root=str(root),
            stop="empty_diff",
        )

    res = run_agent(
        settings=settings,
        litellm_key=key,
        model=model,
        system=_SYSTEM,
        user=f"Staged diff:\n```diff\n{diff_text}\n```\n\nWrite the commit message.",
        tools=[],
        actor="commit_msg",
        max_turns=max_turns,
        max_tool_calls=max_turns,
        timeout=timeout,
    )
    raw = _final_assistant(res)
    return CommitMessage(
        message=_strip_fences(raw),
        diff_lines=diff_lines,
        repo_root=str(root),
        stop=res.stop_reason,
    )


__all__ = ["CommitMessage", "generate_commit_message"]
