"""Resolve *this* session's crew identity — the fix for nexus's broken model.

nexus keyed identity on the tmux session name and returned ``None`` for the bare
(non-tmux) Claude Code sessions that are the norm here. crew instead keys on the
**session UUID**, which is available both to a hook (``.session_id`` on stdin)
and to any Bash tool call (``$CLAUDE_CODE_SESSION_ID``), and is stable across
``/clear`` and ``--resume``.

The ``-n`` launch/display name is never exposed back to a running session, so
crew *owns* the name: a deterministic friendly name seeded by the session id,
overridable by ``$CREW_SELF_NAME`` (or the tmux session name when present, or
``crew rename``). The SessionStart hook reflects the chosen name back into the
Claude UI via ``sessionTitle`` so the human and crew agree on one handle.

Kept dependency-light (stdlib only) — ``resolve_self`` runs in the hook.
"""

from __future__ import annotations

import hashlib
import os
import socket
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

# Small curated wordlists → ~2.7k stable, readable combinations.
_ADJECTIVES = (
    "swift",
    "amber",
    "cobalt",
    "quiet",
    "bright",
    "clever",
    "brisk",
    "lunar",
    "solar",
    "nimble",
    "vivid",
    "stark",
    "keen",
    "bold",
    "calm",
    "deft",
    "eager",
    "fleet",
    "gilded",
    "hardy",
    "ivory",
    "jolly",
    "lucid",
    "merry",
    "noble",
    "opal",
    "prime",
    "rapid",
    "sable",
    "terse",
    "umber",
    "wily",
)
_NOUNS = (
    "otter",
    "falcon",
    "cedar",
    "quartz",
    "raven",
    "lynx",
    "heron",
    "maple",
    "onyx",
    "sparrow",
    "willow",
    "badger",
    "comet",
    "delta",
    "ember",
    "fjord",
    "grove",
    "harbor",
    "isotope",
    "juniper",
    "kestrel",
    "lantern",
    "meadow",
    "nimbus",
    "orchid",
    "pinnacle",
    "quiver",
    "reef",
    "summit",
    "tundra",
    "vertex",
    "walrus",
)


def friendly_name(session_id: str) -> str:
    """Deterministic ``adjective-noun`` handle seeded by the session id.

    Same session id → same name for the life of the session (and across
    ``--resume``), so a human sees a stable label without crew having to persist
    a mapping before the first write.
    """
    digest = hashlib.sha256(session_id.encode("utf-8")).digest()
    adj = _ADJECTIVES[digest[0] % len(_ADJECTIVES)]
    noun = _NOUNS[digest[1] % len(_NOUNS)]
    return f"{adj}-{noun}"


def _run(cmd: list[str], cwd: str) -> str | None:
    try:
        out = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=2, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    val = out.stdout.strip()
    return val or None


def _derive_role(cwd: str) -> str:
    """Best-effort role from the working zone (overridable via CREW_SELF_ROLE)."""
    explicit = os.environ.get("CREW_SELF_ROLE")
    if explicit:
        return explicit
    if cwd.startswith(("/data/lab", "/home/user/lab")):
        return "lab"
    return "agent"


@dataclass(slots=True)
class SelfIdentity:
    """The current session's coordination identity."""

    session_id: str
    name: str
    role: str
    host: str
    cwd: str
    worktree: str | None = None
    branch: str | None = None
    pid: int | None = None
    tmux_session: str | None = None
    transcript_path: str | None = None
    meta: dict[str, str] = field(default_factory=dict)


def resolve_self(payload: dict[str, object] | None = None) -> SelfIdentity | None:
    """Resolve identity from a hook payload (preferred) or the environment.

    Returns ``None`` only when no session id can be found at all (e.g. invoked
    outside Claude Code with no ``--session-id``) — callers treat that as
    "not a registerable session" and no-op.
    """
    payload = payload or {}

    sid = payload.get("session_id") or os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not sid:
        return None
    session_id = str(sid)

    cwd_val = payload.get("cwd") or os.environ.get("PWD") or os.getcwd()
    cwd = str(cwd_val)

    tmux_name = _tmux_session_name()
    name = os.environ.get("CREW_SELF_NAME") or tmux_name or friendly_name(session_id)

    transcript = payload.get("transcript_path")
    transcript_path = str(transcript) if transcript else _transcript_for(session_id, cwd)

    worktree = _run(["git", "rev-parse", "--show-toplevel"], cwd)
    branch = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd)

    # Durable liveness anchors. Two independent ones, in preference order:
    #
    #   1. the owning **agent process** — found by walking /proc ancestry up from
    #      this hook to the nearest `claude` process (§_agent_pid_and_start). It
    #      outlives every turn and exists for BARE agents, which is the case that
    #      has no tmux pane;
    #   2. the tmux *pane id* ($TMUX_PANE, e.g. "%3") + the pane's process pid.
    #
    # NEVER os.getpid(): this hook (and the detached durable-heartbeat child that
    # also calls resolve_self) dies milliseconds later, so recording its pid made
    # the pid anchor dead-on-arrival for every session — collapsing liveness onto
    # the 30-minute transcript timestamp, i.e. the exact TTL-liveness ADR-069
    # exists to abolish (diagnosed 2026-07-15: every session's stored pid dead,
    # including live ones; crashed sessions lingered 30 min then reaped en masse).
    pane_id = os.environ.get("TMUX_PANE") or None
    pane_pid, pane_start = _pane_pid_and_start(pane_id, cwd)
    agent_pid, agent_start = _agent_pid_and_start()

    anchor_pid = agent_pid if agent_pid is not None else pane_pid
    anchor_start = agent_start if agent_pid is not None else pane_start

    meta: dict[str, str] = {}
    if tmux_name:
        meta["tmux_name"] = tmux_name
    if pane_pid is not None:
        meta["pane_pid"] = str(pane_pid)
        if pane_start is not None:
            meta["pane_pid_starttime"] = str(pane_start)
    if anchor_pid is not None:
        # The reaper's PID-reuse guard. `boot_id` voids every pid anchor across a
        # reboot, where /proc start-times restart and a pid could coincide.
        meta["anchor_kind"] = "agent" if agent_pid is not None else "pane"
        if anchor_start is not None:
            meta["pane_pid_starttime"] = str(anchor_start)
        boot = boot_id()
        if boot:
            meta["boot_id"] = boot

    return SelfIdentity(
        session_id=session_id,
        name=name,
        role=_derive_role(cwd),
        host=socket.gethostname(),
        cwd=cwd,
        worktree=worktree,
        branch=branch,
        # None (not a lie) when no durable anchor is resolvable — the reaper then
        # falls back to the transcript/heartbeat anchors for this session only.
        pid=anchor_pid,
        tmux_session=pane_id or tmux_name,
        transcript_path=transcript_path,
        meta=meta,
    )


#: comm values of the durable agent process a hook runs beneath.
_AGENT_COMMS = frozenset({"claude", "node"})
#: Depth cap for the ancestry walk (hook → bash → claude is typically 2).
_ANCESTRY_MAX_DEPTH = 12


def _proc_field(pid: int, field: int) -> str | None:
    """Read a 1-indexed field of ``/proc/<pid>/stat`` (comm-safe)."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except OSError:
        return None
    # comm (field 2) is parenthesised and may contain spaces — split on the last ')'.
    close = raw.rfind(")")
    if close == -1:
        return None
    if field == 2:
        open_paren = raw.find("(")
        return raw[open_paren + 1 : close] if open_paren != -1 else None
    rest = raw[close + 2 :].split()
    idx = field - 3  # fields 3.. live in `rest`
    return rest[idx] if 0 <= idx < len(rest) else None


def _agent_pid_and_start() -> tuple[int | None, int | None]:
    """Walk /proc ancestry to the owning ``claude`` process; return (pid, start).

    The hook runs as a short-lived descendant of the durable agent process
    (typically hook → bash → claude). Walking up to it yields an anchor that
    lives exactly as long as the session and needs no tmux — the bare-agent case
    nexus got wrong. ``(None, None)`` when no agent ancestor is found, so the
    caller records no pid rather than a lie.
    """
    pid = os.getpid()
    for _ in range(_ANCESTRY_MAX_DEPTH):
        ppid_raw = _proc_field(pid, 4)  # field 4 = ppid
        if not ppid_raw:
            return None, None
        try:
            ppid = int(ppid_raw)
        except ValueError:
            return None, None
        if ppid <= 1:
            return None, None
        comm = _proc_field(ppid, 2)
        if comm in _AGENT_COMMS:
            return ppid, proc_starttime(ppid)
        pid = ppid
    return None, None


def boot_id() -> str | None:
    """This boot's kernel id — pid anchors from an earlier boot are meaningless."""
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def _tmux_session_name() -> str | None:
    if not os.environ.get("TMUX"):
        return None
    return _run(["tmux", "display-message", "-p", "#{session_name}"], os.getcwd())


def proc_starttime(pid: int) -> int | None:
    """Field 22 of ``/proc/<pid>/stat`` — the process start time in clock ticks.

    Host-local and stable for the life of a process, so pairing it with the pid
    guards against PID reuse (a recycled pid has a different start-time). Returns
    ``None`` when the process is gone or ``/proc`` is unavailable (non-Linux).
    """
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as fh:
            data = fh.read()
    except OSError:
        return None
    # comm (field 2) is parenthesised and may itself contain ') ' — split on the
    # LAST ')' so the remaining space-separated fields line up. starttime is the
    # 22nd overall field, i.e. the 20th after the ')' (state is field 3).
    rparen = data.rfind(")")
    if rparen == -1:
        return None
    rest = data[rparen + 2 :].split()
    if len(rest) < 20:
        return None
    try:
        return int(rest[19])
    except ValueError:
        return None


def _pane_pid_and_start(pane_id: str | None, cwd: str) -> tuple[int | None, int | None]:
    """Resolve the tmux pane's process pid and its /proc start-time.

    ``tmux display -p -t <pane> '#{pane_pid}'`` returns the pid of the process
    running in the pane (the durable Claude launcher), which outlives this hook.
    """
    if not pane_id:
        return None, None
    raw = _run(["tmux", "display", "-p", "-t", pane_id, "#{pane_pid}"], cwd)
    if not raw:
        return None, None
    try:
        pane_pid = int(raw)
    except ValueError:
        return None, None
    return pane_pid, proc_starttime(pane_pid)


def _transcript_for(session_id: str, cwd: str) -> str | None:
    """Locate ``~/.claude/projects/<slug>/<session_id>.jsonl`` if it exists.

    The transcript's mtime is the reaper's Valkey-independent liveness proxy.
    """
    projects = Path.home() / ".claude" / "projects"
    if not projects.is_dir():
        return None
    for proj in projects.iterdir():
        candidate = proj / f"{session_id}.jsonl"
        if candidate.exists():
            return str(candidate)
    return None
