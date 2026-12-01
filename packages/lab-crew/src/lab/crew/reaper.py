"""Reaper — reconcile ``status`` to computed resource-existence liveness.

The nexus-era reaper judged liveness by ``last_seen`` freshness (a timestamp
TTL) and only ever *reaped* (one-way ``mark_gone``). That false-reaps a long
autonomous agent session: a single turn that runs >``STALE_AFTER`` (a GPU wait,
an overnight idle, a long tool loop) has no turn-boundary to refresh the
timestamp, so the session is marked gone and then — because nothing ever
un-goned a row — vanishes from ``crew list`` / the TUI forever. Diagnosed
2026-07-14 (opal-walrus reaped with a 2-minute-old transcript; eager-maple
reaped while spawning subprocesses).

The fix is **resource-existence liveness**, judged both directions on every
sweep so ``status`` reflects reality rather than a sticky one-way flag.

Anchors are consulted by **precedence**, not OR'd (amended 2026-07-15 — see
ADR-069 §Amendment). An OR let the *weakest* anchor set the death latency:
after a logout killed every session, each was held "alive" by its 30-minute
transcript mtime, lingered on the roster for half an hour, then reaped in a
single batch when the grace lapsed for all of them at once — read by the
operator as `crew evict` nuking the whole roster. Precedence:

  1. **tmux pane** (``tmux list-panes -a`` contains ``tmux_session``) — a live
     pane is proof of life. tmux *unreachable* is "cannot confirm death".
  2. **definitive pid anchor** — a recorded pid on this host, this boot, whose
     /proc start-time matches the stored guard. When present this is
     AUTHORITATIVE IN BOTH DIRECTIONS: a dead pid means dead *now*, and no
     timestamp may override it. This is what makes a crash reap in one sweep
     (~45 s) instead of 30 minutes.
  3. **weak signals**, consulted only when no definitive anchor exists (another
     host, or no pid recorded): transcript mtime within
     ``TRANSCRIPT_GRACE_SECONDS``, then a Valkey heartbeat key.

``last_seen`` is NEVER a death signal. On each sweep: an ``active`` row judged
dead is reaped (``mark_gone``); a ``gone`` row judged alive is resurrected to
``idle`` (the "3 open, none show" fix). Every transition writes a durable
``crew_event`` row carrying the deciding anchor, so a reap is always
explainable after the fact.

The pid anchor is the owning **agent process** (``claude``), found by walking
/proc ancestry from the hook — never ``os.getpid()``, which is the hook itself
and dies milliseconds later. Recording that ephemeral pid was the 2026-07-15
root cause: every session's pid anchor was dead-on-arrival, silently collapsing
liveness onto the transcript timestamp — the very TTL-liveness this module
exists to abolish.

tmux reachability: the reaper runs as a ``systemd --user`` oneshot, so it shares
the user's default tmux socket and ``list-panes -a`` works. If tmux is
unreachable (binary missing, socket gone) ``_tmux_panes`` returns ``None`` and
the pane anchor for any session that recorded one is treated as *live* (we
cannot confirm death) — conservative, never a false reap; a warning is logged.
"""

from __future__ import annotations

import logging
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

from lab.crew import protocol as P
from lab.crew import store
from lab.crew.bus import Bus
from lab.crew.identity import boot_id, proc_starttime

log = logging.getLogger("lab.crew.reaper")


def _transcript_fresh(path: str | None, max_age: float) -> bool:
    if not path:
        return False
    try:
        mtime = Path(path).stat().st_mtime
    except OSError:
        return False
    return (time.time() - mtime) < max_age


def _tmux_panes() -> set[str] | None:
    """All live tmux pane ids (``%N``), or ``None`` when tmux is unreachable.

    ``None`` is the "unknown — cannot confirm death" signal; callers must treat a
    session that recorded a pane as alive in that case (never reap on it).
    """
    if shutil.which("tmux") is None:
        return None
    try:
        out = subprocess.run(
            ["tmux", "list-panes", "-a", "-F", "#{pane_id}"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("crew reaper: tmux unreachable (%s); falling back to pid/transcript", exc)
        return None
    if out.returncode != 0:
        # No server running is a legitimate "no panes" answer, not unreachability.
        stderr = out.stderr.lower()
        if "no server running" in stderr or "no such file" in stderr:
            return set()
        log.warning("crew reaper: tmux list-panes rc=%s (%s)", out.returncode, out.stderr.strip())
        return None
    return {ln.strip() for ln in out.stdout.splitlines() if ln.strip()}


def _pid_is_trustworthy(s: store.Session) -> bool:
    """True iff this row's ``pid`` was recorded from a DURABLE process.

    ``anchor_kind`` — the walked-to agent process (2026-07-15+).
    ``pane_pid``    — a tmux pane's process (older rows; genuinely durable).
    Neither ⇒ the row predates the fix and its pid is this-hook's os.getpid().
    """
    return bool(s.meta.get("anchor_kind") or s.meta.get("pane_pid"))


def _has_definitive_anchor(s: store.Session, host: str) -> bool:
    """True iff this row carries a pid anchor we can judge authoritatively here.

    Requires ALL of:

    * a **trust marker** in meta — ``anchor_kind`` (written by the anchor-aware
      identity code) or ``pane_pid`` (pre-2026-07-15 tmux rows, whose pid was
      the durable tmux pane process and IS trustworthy). **Rows with neither are
      NOT judged by pid**: the old code fell back to ``os.getpid()`` for bare
      (non-tmux) sessions, recording a hook pid that was already dead when
      written — treating that as authoritative instantly reaps live sessions,
      observed for real on rollout (two live peers reaped before this guard
      existed). Such rows fall back to weak signals until their next hook event
      re-registers a real anchor (seconds-to-minutes later).
    * a recorded pid and our own host (``/proc`` is local).
    * a ``boot_id`` matching this boot, when recorded — pids and /proc
      start-times are only meaningful within a boot.

    When True, the pid IS the answer in both directions and no timestamp may
    override it.
    """
    if s.pid is None or (s.host and s.host != host):
        return False
    if not _pid_is_trustworthy(s):
        return False  # legacy bare-agent row: pid is garbage, never judge on it
    recorded_boot = s.meta.get("boot_id")
    return not (recorded_boot and recorded_boot != boot_id())


def _pid_anchor_live(s: store.Session, host: str) -> bool:
    """True iff the recorded pid is alive on THIS host with a matching start-time.

    Host-local only (``/proc`` is local). The start-time guard rejects a recycled
    pid: if the stored ``pane_pid_starttime`` no longer matches, the pid was
    reused by an unrelated process and the session is dead.
    """
    if not _has_definitive_anchor(s, host):
        return False
    assert s.pid is not None  # narrowed by _has_definitive_anchor
    try:
        os.kill(s.pid, 0)
    except (ProcessLookupError, PermissionError, OSError):
        # PermissionError ⇒ the pid exists but is owned by another user; that is
        # not our Claude process, so treat as not-our-anchor.
        return False
    guard = s.meta.get("pane_pid_starttime")
    if guard is None:
        # No stored guard (older row / non-tmux) — pid liveness alone, no reuse
        # protection. Still a positive signal; accept it.
        return True
    now_start = proc_starttime(s.pid)
    if now_start is None:
        return False
    try:
        return int(guard) == now_start
    except (TypeError, ValueError):
        return False


def _superseded_pids(sessions: list[store.Session], host: str) -> dict[str, str]:
    """Map session_id → the session_id that now owns its pid anchor.

    One agent process serves MANY session ids over its life (``/clear``,
    ``--resume``, compaction re-exec all mint a new session id under the same
    ``claude`` pid). So a live pid proves the *process* lives, not that *this
    session* does — without this, every superseded session would sit on the
    roster as ``idle`` forever, which is exactly the "dead sessions stayed in
    crew" report. Rule: for a given (host, pid, boot) the most recently seen row
    owns the anchor; older rows are superseded and must fall back to weak
    signals (they are almost always dead).
    """
    owner: dict[tuple[str, int, str], store.Session] = {}
    for s in sessions:
        if s.pid is None or (s.host and s.host != host) or not _pid_is_trustworthy(s):
            continue
        key = (s.host or host, s.pid, str(s.meta.get("boot_id") or ""))
        cur = owner.get(key)
        if cur is None or s.last_seen > cur.last_seen:
            owner[key] = s
    superseded: dict[str, str] = {}
    for s in sessions:
        if s.pid is None or not _pid_is_trustworthy(s):
            continue
        key = (s.host or host, s.pid, str(s.meta.get("boot_id") or ""))
        holder = owner.get(key)
        if holder is not None and holder.session_id != s.session_id:
            superseded[s.session_id] = holder.session_id
    return superseded


def _is_alive(
    s: store.Session,
    *,
    panes: set[str] | None,
    host: str,
    grace: float,
    bus: Bus,
    superseded: dict[str, str] | None = None,
) -> bool:
    """Liveness by anchor **precedence**, not OR-of-everything.

    An OR over all anchors lets the *weakest* one set the death latency: a
    crashed session kept "alive" by a 30-minute transcript mtime lingered on the
    roster for half an hour and then — when the grace finally lapsed for every
    crashed session at once — was reaped in a batch that looked like a mass
    eviction (reported 2026-07-15 after a logout killed every session).

    So: when a **definitive** anchor exists (a pid we can probe on this host,
    this boot) it is authoritative in BOTH directions — dead pid ⇒ dead now,
    regardless of any timestamp. Timestamps only decide for rows we cannot probe
    (another host, no recorded pid). A live tmux pane still short-circuits, and
    tmux being *unreachable* remains "cannot confirm death" (never a false reap).
    """
    # (a) tmux pane — a live pane is proof of life; unreachable tmux is unknown.
    if s.tmux_session:
        if panes is None:
            return True  # tmux unreachable → cannot confirm death, treat as alive
        if s.tmux_session in panes:
            return True
    # (b) definitive pid anchor — authoritative both ways when we can judge it.
    #     A superseded row does not own its pid (a newer session runs in that
    #     process), so its pid proves nothing either way — fall through.
    if _has_definitive_anchor(s, host) and not (superseded or {}).get(s.session_id):
        return _pid_anchor_live(s, host)
    # No definitive anchor (remote host / no pid / stale boot) — fall back to the
    # weak signals rather than guessing death.
    # (c) fresh transcript within the generous grace.
    if _transcript_fresh(s.transcript_path, grace):
        return True
    # (d) Valkey heartbeat present (positive-only; False when Valkey is down).
    return bool(bus.is_alive(s.session_id))


def reap(
    *,
    stale_after: int = P.STALE_AFTER_SECONDS,  # retained for signature/back-compat
    transcript_grace: int | None = None,
    bus: Bus | None = None,
) -> list[str]:
    """Reconcile every same-host session's status to anchor-liveness.

    Reaps (``mark_gone``) active rows whose anchors are all dead and resurrects
    (``set_status`` → idle) gone rows that have a live anchor again. Returns the
    names reaped (resurrections are logged + emitted, not returned, to preserve
    the historical ``list[str]`` contract the CLI/tests rely on).
    """
    del stale_after  # liveness is anchor-based, not timestamp-TTL based
    bus = bus or Bus()
    host = socket.gethostname()
    if transcript_grace is None:
        transcript_grace = int(os.environ.get("CREW_TRANSCRIPT_GRACE", P.TRANSCRIPT_GRACE_SECONDS))
    panes = _tmux_panes()
    reaped: list[str] = []

    sessions = store.list_sessions(include_gone=True)
    superseded = _superseded_pids(sessions, host)
    for s in sessions:
        if s.host and s.host != host:
            continue  # judge only our own host (anchors are host-local)
        alive = _is_alive(
            s, panes=panes, host=host, grace=transcript_grace, bus=bus, superseded=superseded
        )
        verdict = _verdict(s, host=host, superseded=superseded)
        if alive:
            if s.status == P.STATUS_GONE:
                store.set_status(s.session_id, P.STATUS_IDLE)
                _audit(s.session_id, P.EV_JOIN, {"reason": "resurrected", "anchor": verdict})
                bus.emit(P.EV_JOIN, session_id=s.session_id, name=s.name, role=s.role)
                log.info("crew reaper: resurrected %s (%s)", s.name, verdict)
            continue
        if s.status != P.STATUS_GONE:
            store.mark_gone(s.session_id)
            _audit(s.session_id, P.EV_LEAVE, {"reason": "reaped", "anchor": verdict})
            bus.emit(P.EV_LEAVE, session_id=s.session_id, reason="reaped")
            log.info("crew reaper: reaped %s (%s)", s.name, verdict)
            reaped.append(s.name)

    return reaped


def _verdict(s: store.Session, *, host: str, superseded: dict[str, str] | None = None) -> str:
    """Which anchor decided this row's fate — recorded so a reap is explainable."""
    holder = (superseded or {}).get(s.session_id)
    if holder:
        return f"superseded-by:{holder[:8]}"
    if _has_definitive_anchor(s, host):
        return f"pid:{s.pid}:{'live' if _pid_anchor_live(s, host) else 'dead'}"
    if s.pid is None:
        return "no-pid-anchor"
    if s.host and s.host != host:
        return f"remote-host:{s.host}"
    if not _pid_is_trustworthy(s):
        return "legacy-row:weak-signals"
    return "stale-boot"


def _audit(session_id: str, kind: str, payload: dict[str, object]) -> None:
    """Durable audit row; a logging failure must never break a sweep."""
    import contextlib

    with contextlib.suppress(Exception):
        store.log_event(session_id, kind, payload)
