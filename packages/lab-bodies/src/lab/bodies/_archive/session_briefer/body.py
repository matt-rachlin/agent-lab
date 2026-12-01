"""Session-briefer body — git + daily log + CHANGELOG → 1-paragraph brief."""

from __future__ import annotations

import datetime as _dt
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from lab.core.settings import get_settings
from lab.platform.agent_runtime import AgentResult, run_agent

_SYSTEM = """You are the lab's session briefer. The user just sat back \
down at the terminal and wants to know what changed while they were \
away. You'll receive three things:

1. Recent commit subjects (one per line, newest first).
2. The tail of today's daily log.
3. The `[Unreleased]` block of CHANGELOG.md.

Write a 4-6 sentence brief, then a short bulleted "look at next" list \
(2-4 items). Be concrete: name commits by subject, name what's blocked \
and why, name what's next. Do NOT invent details that aren't in the \
inputs. Skip preamble — start with the brief."""


@dataclass
class SessionBrief:
    """Output of :func:`brief_session`."""

    brief: str
    commit_count: int = 0
    commits: list[str] = field(default_factory=list)
    daily_log_path: str = ""
    daily_log_tail: str = ""
    unreleased_block: str = ""
    since: str = ""
    stop: str = ""


def _git_log_since(*, repo_root: Path, since: str, max_count: int = 60) -> list[str]:
    """Return commit subjects since `since`. `since` is git's --since
    accepted form (ISO timestamp, '8 hours ago', etc.)."""
    try:
        res = subprocess.run(
            [
                "git",
                "-C",
                str(repo_root),
                "log",
                f"--since={since}",
                f"-n{max_count}",
                "--pretty=format:%h %s",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return []
    if res.returncode != 0:
        return []
    return [line for line in (res.stdout or "").splitlines() if line.strip()]


def _todays_daily_log(*, repo_root: Path, tail_lines: int = 80) -> tuple[Path | None, str]:
    """Find today's docs/log/YYYY-MM-DD.md if it exists; return its tail."""
    today = _dt.date.today().isoformat()
    candidate = repo_root / "docs" / "log" / f"{today}.md"
    if not candidate.is_file():
        return None, ""
    try:
        text = candidate.read_text(encoding="utf-8")
    except OSError:
        return candidate, ""
    lines = text.splitlines()
    return candidate, "\n".join(lines[-tail_lines:])


def _changelog_unreleased(*, repo_root: Path) -> str:
    """Return the [Unreleased] section of CHANGELOG.md, empty if absent."""
    cl = repo_root / "CHANGELOG.md"
    if not cl.is_file():
        return ""
    try:
        text = cl.read_text(encoding="utf-8")
    except OSError:
        return ""
    in_section = False
    out: list[str] = []
    for line in text.splitlines():
        if line.startswith(("## [Unreleased]", "## Unreleased")):
            in_section = True
            continue
        if in_section and line.startswith("## "):
            break
        if in_section:
            out.append(line)
    return "\n".join(out).strip()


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


def _build_user_message(
    *,
    commits: list[str],
    daily_log_path: Path | None,
    daily_log_tail: str,
    unreleased_block: str,
    since: str,
) -> str:
    sections: list[str] = [f"Time window: commits since `{since}`."]
    if commits:
        sections.append(f"\n## Recent commits ({len(commits)})\n" + "\n".join(commits))
    else:
        sections.append("\n## Recent commits\n(none in this window)")
    if daily_log_path is not None and daily_log_tail:
        sections.append(
            f"\n## Today's daily log tail ({daily_log_path.name})\n```\n{daily_log_tail}\n```"
        )
    else:
        sections.append("\n## Today's daily log\n(no daily log file for today)")
    if unreleased_block:
        sections.append(f"\n## CHANGELOG [Unreleased]\n```\n{unreleased_block}\n```")
    else:
        sections.append("\n## CHANGELOG [Unreleased]\n(empty)")
    sections.append("\nWrite the brief.")
    return "\n".join(sections)


def brief_session(
    *,
    repo_root: Path | str | None = None,
    since: str = "8 hours ago",
    model: str = "qwen3-4b-ft-toolcall-q4-latest",
    max_turns: int = 2,
    timeout: int = 60,
    litellm_key: str | None = None,
) -> SessionBrief:
    """Produce a "what's new since you were away" brief for ``repo_root``.

    ``since`` accepts git's natural-language ``--since`` formats
    (``"8 hours ago"``, ``"2 days ago"``, ``"2026-06-16T00:00"``).
    """
    settings = get_settings()
    key = litellm_key or settings.litellm_key
    resolved = Path(repo_root) if repo_root is not None else settings.code_root
    root = Path(resolved).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"repo_root {root} is not a directory")

    commits = _git_log_since(repo_root=root, since=since)
    log_path, log_tail = _todays_daily_log(repo_root=root)
    unreleased = _changelog_unreleased(repo_root=root)

    user_msg = _build_user_message(
        commits=commits,
        daily_log_path=log_path,
        daily_log_tail=log_tail,
        unreleased_block=unreleased,
        since=since,
    )

    res = run_agent(
        settings=settings,
        litellm_key=key,
        model=model,
        system=_SYSTEM,
        user=user_msg,
        tools=[],
        actor="session_briefer",
        max_turns=max_turns,
        max_tool_calls=max_turns,
        timeout=timeout,
    )

    return SessionBrief(
        brief=_final_assistant(res),
        commit_count=len(commits),
        commits=commits,
        daily_log_path=str(log_path) if log_path else "",
        daily_log_tail=log_tail,
        unreleased_block=unreleased,
        since=since,
        stop=res.stop_reason,
    )


__all__ = ["SessionBrief", "brief_session"]
