"""Live prompt-injection into another session's tmux pane (best-effort).

Ported from nexus ``inject.py``: paste a line into a target tmux session and
press Enter, so one Claude can nudge/drive another. This is an *accelerator* for
a live target — the durable path is always the Postgres inbox (``lab.crew.inbox``),
so a target with no tmux address, or one that is offline, still gets the message.
"""

from __future__ import annotations

import shutil
import subprocess


def tmux_available() -> bool:
    return shutil.which("tmux") is not None


def tmux_session_exists(tmux_session: str) -> bool:
    if not tmux_available():
        return False
    return (
        subprocess.run(
            ["tmux", "has-session", "-t", tmux_session],
            capture_output=True,
            check=False,
            timeout=2,
        ).returncode
        == 0
    )


def nudge(tmux_session: str, text: str) -> bool:
    """Inject ``text`` as a prompt into ``tmux_session`` and submit it.

    Returns True on best-effort success. Never raises.
    """
    if not tmux_session or not tmux_session_exists(tmux_session):
        return False
    target = f"{tmux_session}:"
    try:
        subprocess.run(
            ["tmux", "send-keys", "-t", target, text],
            capture_output=True,
            check=False,
            timeout=2,
        )
        subprocess.run(
            ["tmux", "send-keys", "-t", target, "Enter"],
            capture_output=True,
            check=False,
            timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return True
