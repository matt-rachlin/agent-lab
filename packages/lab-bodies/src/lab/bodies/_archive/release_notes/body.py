"""Release-notes body — CHANGELOG [Unreleased] + commits since last tag → notes."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from lab.core.settings import get_settings
from lab.platform.agent_runtime import AgentResult, run_agent

_SYSTEM = """You are the lab's release-notes writer. The user is \
cutting a release. You have two inputs:

1. The current `[Unreleased]` block from CHANGELOG.md — the curated \
intent.
2. The list of commit subjects since the most recent git tag — the \
ground truth of what actually shipped.

Your job: produce a polished release-notes markdown block, grouped \
under standard headings, that reflects WHAT LANDED. Use the CHANGELOG \
entries as a starting point but cross-reference against commits:

- A commit with no matching CHANGELOG line: ADD it under the right \
heading.
- A CHANGELOG line with no matching commit: skip it (it didn't ship).
- Group under: Added, Changed, Fixed, Removed, Deprecated, Internal.

Format (Markdown, no fences in the output):

  ## <version-placeholder>

  ### Added
  - one-line description (commit-style)
  ### Changed
  - ...
  ### Fixed
  - ...

Omit any heading with zero entries. Start with the `## <version-...>` \
line; do NOT add preamble. The user fills in the version after."""


@dataclass
class ReleaseNotes:
    """Output of :func:`generate_release_notes`."""

    notes: str
    last_tag: str = ""
    commit_count: int = 0
    commits: list[str] = field(default_factory=list)
    unreleased_block: str = ""
    stop: str = ""


def _last_tag(*, repo_root: Path) -> str:
    """Return the most recent annotated/lightweight tag, or empty string."""
    try:
        res = subprocess.run(
            ["git", "-C", str(repo_root), "describe", "--tags", "--abbrev=0"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return ""
    if res.returncode != 0:
        return ""
    return (res.stdout or "").strip()


def _commits_since(*, repo_root: Path, ref: str, max_count: int = 300) -> list[str]:
    """Return commit subjects in ``ref..HEAD`` order (oldest first), or
    ``[]`` if the ref is empty (no tag yet — caller handles the
    no-tag fallback path)."""
    if not ref:
        cmd = [
            "git",
            "-C",
            str(repo_root),
            "log",
            f"-n{max_count}",
            "--reverse",
            "--pretty=format:%h %s",
        ]
    else:
        cmd = [
            "git",
            "-C",
            str(repo_root),
            "log",
            f"-n{max_count}",
            "--reverse",
            f"{ref}..HEAD",
            "--pretty=format:%h %s",
        ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)
    except (subprocess.TimeoutExpired, OSError):
        return []
    if res.returncode != 0:
        return []
    return [line for line in (res.stdout or "").splitlines() if line.strip()]


def _changelog_unreleased(*, repo_root: Path) -> str:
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
    last_tag: str,
    commits: list[str],
    unreleased_block: str,
) -> str:
    parts: list[str] = []
    parts.append(
        f"Most recent tag: `{last_tag}`"
        if last_tag
        else "Most recent tag: (none — this is the first release)"
    )
    if commits:
        parts.append(
            f"\n## Commits since {last_tag or 'repo creation'} ({len(commits)})\n"
            + "\n".join(commits)
        )
    else:
        parts.append("\n## Commits\n(none)")
    if unreleased_block:
        parts.append(f"\n## CHANGELOG [Unreleased]\n```\n{unreleased_block}\n```")
    else:
        parts.append("\n## CHANGELOG [Unreleased]\n(empty)")
    parts.append("\nProduce the release notes markdown block.")
    return "\n".join(parts)


def generate_release_notes(
    *,
    repo_root: Path | str | None = None,
    model: str = "qwen3-4b-ft-toolcall-q4-latest",
    max_turns: int = 4,
    timeout: int = 120,
    litellm_key: str | None = None,
) -> ReleaseNotes:
    """Produce categorised release notes for the changes since the last
    git tag.

    Returns :class:`ReleaseNotes` with the LAR's output plus the raw
    inputs (commits + unreleased block) so the caller can audit what
    the model was given.
    """
    settings = get_settings()
    key = litellm_key or settings.litellm_key
    resolved = Path(repo_root) if repo_root is not None else settings.code_root
    root = Path(resolved).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"repo_root {root} is not a directory")

    last = _last_tag(repo_root=root)
    commits = _commits_since(repo_root=root, ref=last)
    unreleased = _changelog_unreleased(repo_root=root)

    user_msg = _build_user_message(last_tag=last, commits=commits, unreleased_block=unreleased)

    res = run_agent(
        settings=settings,
        litellm_key=key,
        model=model,
        system=_SYSTEM,
        user=user_msg,
        tools=[],
        actor="release_notes",
        max_turns=max_turns,
        max_tool_calls=max_turns,
        timeout=timeout,
    )

    return ReleaseNotes(
        notes=_final_assistant(res),
        last_tag=last,
        commit_count=len(commits),
        commits=commits,
        unreleased_block=unreleased,
        stop=res.stop_reason,
    )


__all__ = ["ReleaseNotes", "generate_release_notes"]
