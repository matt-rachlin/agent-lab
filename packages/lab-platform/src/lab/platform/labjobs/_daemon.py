"""labjobsd — the single labjobs v2 daemon (ADR-077 §5, plan §1.4).

One loop, 2 s tick, each subsystem try/except-isolated so one failure never
stalls the others. Replaces the v1 sidecar sprawl (``board.py`` presence daemon,
``scripts/lab_pueue_mirror.py``, the ghost-TUI health checker):

1. presence          — hold ``labjobs:tui:alive`` (v1-client back-compat).
2. pueue join        — poll ``pueue status --json`` (both pueue≥3 shapes), join
                       onto ``links.pueue_task``, drive queued/starting/terminated
                       transitions, surface unregistered tasks, stop orphan
                       ``lab-pueue-<id>`` containers.
3. snapshotter       — fold Valkey bar/box state into ``labjob.progress`` (≤1/5 s).
4. reaper            — derived-stale → failed once the process is provably gone.
5. callbacks         — deliver terminal callbacks exactly once (PG-guarded).
6. autoclear         — clear finished jobs (done/failed/terminated) off the board
                       once their callback is delivered; history lives in the
                       job-log pane and `labjobs list --cleared`.
7. retention         — purge cleared rows older than the retention window.
8. reconciliation    — Valkey job hashes with no PG row → backfill (degraded).

Every store touch is fail-soft: a subsystem that hits a down PG/Valkey logs and
skips its tick, never crashes the loop.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import subprocess
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

from lab.platform.labjobs import _protocol as P

logger = logging.getLogger("labjobsd")


@lru_cache(maxsize=1)
def _boot_time() -> float | None:
    """Unix time of the current boot (``/proc/stat`` btime), or None.

    Constant for the process's life, hence cached. Used to void pid anchors
    recorded before this boot — a pid number outlives nothing, but the kernel
    happily reissues it.
    """
    try:
        for line in Path("/proc/stat").read_text(encoding="utf-8").splitlines():
            if line.startswith("btime "):
                return float(line.split()[1])
    except (OSError, ValueError, IndexError):
        return None
    return None


# systemd-user's PATH omits ~/.local/bin, so a bare "pueue" lookup fails.
PUEUE_BIN = os.environ.get("LAB_PUEUE_BIN", "/home/user/.local/bin/pueue")
PODMAN_BIN = os.environ.get("LAB_PODMAN_BIN", "podman")

TICK_SECONDS = 2.0
PRESENCE_EVERY = 3.0
PUEUE_EVERY = 3.0
SNAPSHOT_EVERY = 5.0
LIVE_RETRY_SECONDS = 30.0
RETENTION_EVERY = 3600.0

# pueue status name → labjob status (for the pueue-join subsystem).
_PUEUE_ACTIVE = {"Queued": P.STATUS_QUEUED, "Stashed": P.STATUS_QUEUED, "Paused": P.STATUS_PAUSED}


# ── pure pueue-shape helpers (unit-tested; no subprocess) ─────────────────────
def extract_pueue_status(task: dict[str, Any]) -> str:
    """The pueue task status name, handling both pueue≥3 shapes.

    pueue emits either a bare string (``"Running"``) or a single-key object
    (``{"Done": {"result": "Success"}}`` / ``{"Running": {"start": ...}}``); the
    key *is* the status name in the object form.
    """
    st = task.get("status")
    if isinstance(st, dict):
        return next(iter(st.keys()), "")
    return str(st or "").strip()


def extract_pueue_result(task: dict[str, Any]) -> str | None:
    """For a ``Done`` task, the nested ``result`` (``Success`` / ``Failed`` / …)."""
    st = task.get("status")
    if isinstance(st, dict):
        nested = next(iter(st.values()), None)
        if isinstance(nested, dict):
            res = nested.get("result")
            if isinstance(res, dict):
                return next(iter(res.keys()), None)
            if res is not None:
                return str(res)
    return None


def pueue_to_labjob_status(pueue_status: str, result: str | None) -> str:
    """Map a pueue status (+ Done result) to a labjob status."""
    if pueue_status in _PUEUE_ACTIVE:
        return _PUEUE_ACTIVE[pueue_status]
    if pueue_status == "Running":
        return P.STATUS_RUNNING
    if pueue_status == "Done":
        return P.STATUS_DONE if (result in (None, "Success")) else P.STATUS_FAILED
    if pueue_status in ("Failed", "Killed"):
        return P.STATUS_FAILED
    return pueue_status.lower()


def task_map(status_json: dict[str, Any]) -> dict[int, dict[str, Any]]:
    """Normalize ``pueue status --json`` ``tasks`` (list OR id-keyed object)."""
    tasks = status_json.get("tasks") or {}
    if isinstance(tasks, list):
        return {int(t["id"]): t for t in tasks}
    return {int(k): v for k, v in tasks.items()}


# ── the daemon ────────────────────────────────────────────────────────────────
class Daemon:
    def __init__(self) -> None:
        from lab.platform.labjobs._live import Live

        self._live = Live()
        self._live_warned = False
        self._last: dict[str, float] = {}
        self._snap_at: dict[str, float] = {}
        self._stale_flagged: set[str] = set()
        self._unregistered: dict[int, str] = {}  # pueue task id → labjob id

    def _due(self, name: str, every: float) -> bool:
        now = time.monotonic()
        if now - self._last.get(name, 0.0) >= every:
            self._last[name] = now
            return True
        return False

    # ── subsystem: presence ───────────────────────────────────────────────────
    def _presence(self) -> None:
        if self._due("presence", PRESENCE_EVERY):
            self._live.setex(P.KEY_TUI_ALIVE, P.TUI_ALIVE_TTL_SECONDS, "labjobsd")

    # ── subsystem: pueue join ─────────────────────────────────────────────────
    def _fetch_pueue(self) -> dict[str, Any]:
        try:
            out = subprocess.check_output(
                [PUEUE_BIN, "status", "--json"], stderr=subprocess.PIPE, timeout=10
            )
            return json.loads(out)  # type: ignore[no-any-return]
        except Exception as exc:
            logger.debug("pueue status failed: %s", exc)
            return {}

    def _pueue_join(self) -> None:
        if not self._due("pueue", PUEUE_EVERY):
            return
        from lab.platform.labjobs import _store

        status = self._fetch_pueue()
        if not status:
            return
        tasks = task_map(status)

        jobs = _store.running_jobs()
        by_task: dict[int, Any] = {}
        for job in jobs:
            t = job.links.get("pueue_task")
            if t is not None:
                try:
                    by_task[int(t)] = job
                except (TypeError, ValueError):
                    continue

        for tid, task in tasks.items():
            ps = extract_pueue_status(task)
            result = extract_pueue_result(task)
            target = pueue_to_labjob_status(ps, result)
            matched = by_task.get(tid)
            if matched is not None:
                self._drive_registered(_store, matched, target)
            elif ps in ("Queued", "Stashed", "Running", "Paused"):
                self._track_unregistered(_store, tid, task, target)

        # Auto-clear unregistered rows whose pueue task has left the queue.
        for tid in list(self._unregistered):
            if tid not in tasks:
                _store.clear_job(self._unregistered.pop(tid), "labjobsd")

        self._orphan_container_check(tasks)

    def _drive_registered(self, store: Any, job: Any, target: str) -> None:
        if job.status == target or target not in (
            P.STATUS_STARTING,
            P.STATUS_RUNNING,
            P.STATUS_FAILED,
            P.STATUS_TERMINATED,
        ):
            return
        # Only advance queued→running/starting and drive kills; a job that already
        # reported its own terminal status is left alone.
        if job.status in P.TERMINAL_STATUSES:
            return
        if P.can_transition(job.status, target):
            store.set_status(job.job_id, target, mark_started=target == P.STATUS_RUNNING)
            store.append_event(job.job_id, P.EVT_JOB_UPDATE, {"status": target, "via": "pueue"})
            self._live.publish(
                P.CHANNEL_EVENTS,
                {"type": P.EVT_JOB_UPDATE, "job_id": job.job_id, "status": target},
            )

    def _track_unregistered(self, store: Any, tid: int, task: dict[str, Any], target: str) -> None:
        job_id = self._unregistered.get(tid) or f"pueue-{tid}"
        cmd = str(task.get("command", "")).strip()
        title = (task.get("label") or os.path.basename(cmd.split()[0]) if cmd else f"pueue#{tid}")[
            :80
        ]
        if tid not in self._unregistered:
            store.submit_job(
                job_id=job_id,
                title=f"pueue#{tid}: {title}",
                kind="unregistered",
                issuer="pueue",
                host="m-box",
                status=target,
                links={"pueue_task": tid, "container": f"lab-pueue-{tid}"},
            )
            store.append_event(job_id, P.EVT_JOB_START, {"kind": "unregistered", "pueue_task": tid})
            self._unregistered[tid] = job_id
        else:
            existing = store.get_job(job_id)
            if (
                existing is not None
                and existing.status != target
                and P.can_transition(existing.status, target)
            ):
                store.set_status(job_id, target)

    def _orphan_container_check(self, tasks: dict[int, dict[str, Any]]) -> None:
        try:
            out = subprocess.check_output(
                [PODMAN_BIN, "ps", "--format", "{{.Names}}"], stderr=subprocess.DEVNULL, timeout=10
            ).decode()
        except Exception:
            return
        for name in out.splitlines():
            name = name.strip()
            if not name.startswith("lab-pueue-"):
                continue
            try:
                tid = int(name.removeprefix("lab-pueue-"))
            except ValueError:
                continue
            if tid not in tasks:
                logger.info("stopping orphan container %s (pueue task gone)", name)
                with contextlib.suppress(Exception):
                    subprocess.run(
                        [PODMAN_BIN, "stop", "--time", "10", name],
                        check=False,
                        capture_output=True,
                        timeout=20,
                    )

    # ── subsystem: snapshotter ────────────────────────────────────────────────
    def _snapshot(self) -> None:
        if not self._live.enabled:
            return
        from lab.platform.labjobs import _store

        now = time.monotonic()
        for job in _store.running_jobs():
            if now - self._snap_at.get(job.job_id, 0.0) < SNAPSHOT_EVERY:
                continue
            self._snap_at[job.job_id] = now
            progress = self._collect_progress(job.job_id)
            if progress:
                _store.set_progress(job.job_id, progress)
            # Mirror Valkey-side heartbeats (bash client, gpuw) into PG so
            # those jobs don't read as stale (verifier Finding D companion).
            raw_hb = self._live.hgetall(P.KEY_JOB_HASH.format(job_id=job.job_id)).get("last_hb")
            if raw_hb:
                try:
                    if time.time() - float(raw_hb) < P.STALE_AFTER_SECONDS:
                        _store.heartbeat(job.job_id)
                except (TypeError, ValueError):
                    pass

    def _collect_progress(self, job_id: str) -> dict[str, Any]:
        bars: dict[str, Any] = {}
        for name in self._live.smembers(P.KEY_BARS_SET.format(job_id=job_id)):
            h = self._live.hgetall(P.KEY_BAR_HASH.format(job_id=job_id, bar_id=name))
            if not h:
                continue
            bars[name] = {
                "current": int(h.get("current", 0) or 0),
                "total": int(h.get("total", 1) or 1),
                "failed": int(h.get("failed", 0) or 0),
                "message": h.get("message", ""),
            }
        log_tail: list[str] = []
        for name in self._live.smembers(P.KEY_BOXES_SET.format(job_id=job_id)):
            log_tail.extend(
                self._live.lrange(P.KEY_BOX_LOG.format(job_id=job_id, box_id=name), -5, -1)
            )
        out: dict[str, Any] = {}
        if bars:
            out["bars"] = bars
        if log_tail:
            out["log_tail"] = log_tail[-5:]
        return out

    # ── subsystem: reaper ─────────────────────────────────────────────────────
    def _reaper(self) -> None:
        from lab.platform.labjobs import _store

        for job in _store.stale_candidates(threshold_seconds=P.STALE_AFTER_SECONDS):
            age = self._hb_age(job)
            if age is not None and age > P.STALE_REAP_SECONDS and self._provably_gone(job):
                _store.set_status(job.job_id, P.STATUS_FAILED, error="heartbeat lost")
                _store.append_event(
                    job.job_id,
                    P.EVT_JOB_UPDATE,
                    {"status": P.STATUS_FAILED, "reason": "stale-reap"},
                )
                self._live.publish(
                    P.CHANNEL_EVENTS,
                    {"type": P.EVT_JOB_FAIL, "job_id": job.job_id, "error": "heartbeat lost"},
                )
                self._stale_flagged.discard(job.job_id)
            elif job.job_id not in self._stale_flagged:
                self._stale_flagged.add(job.job_id)
                _store.append_event(job.job_id, P.EVT_JOB_UPDATE, {"derived": P.STATUS_STALE})

    @staticmethod
    def _hb_age(job: Any) -> float | None:
        ref = job.last_hb or job.started_at
        if ref is None:
            return None
        from datetime import UTC, datetime

        return float((datetime.now(UTC) - ref).total_seconds())

    def _provably_gone(self, job: Any) -> bool:
        # Same-host pid probe; a remote host is treated as unknown → not reaped.
        import socket as _socket

        if job.host and job.host not in ("", _socket.gethostname(), "m-box"):
            return False
        # Boot guard: no process survives a reboot, so a job that started before
        # the current boot is dead by definition — and its recorded pid is worse
        # than useless, because the kernel may have handed that number to an
        # unrelated process. Without this the pid probe below reads the impostor
        # as life and the card is immortal (observed 2026-07-15 right after a
        # reboot: a pre-boot "heddle serve" card held pid 13099, by then a live
        # `claude`). Crew hit the identical trap; see ADR-069 §Amendment.
        started = job.started_at or job.created_at
        boot = _boot_time()
        if boot is not None and started is not None and started.timestamp() < boot:
            return True
        if not job.pid:
            return True
        try:
            os.kill(int(job.pid), 0)
            return False
        except (ProcessLookupError, ValueError):
            return True
        except PermissionError:
            return False

    # ── subsystem: callbacks ──────────────────────────────────────────────────
    def _callbacks(self) -> None:
        from lab.platform.labjobs import _callbacks, _store

        ntfy_on_fail = os.environ.get("LABJOBS_NTFY_ON_FAIL")
        for job in _store.undelivered_terminal():
            specs = job.callback if isinstance(job.callback, list) else [job.callback]
            if ntfy_on_fail and job.status == P.STATUS_FAILED:
                specs = [*specs, {"kind": "ntfy", "topic": ntfy_on_fail}]
            for spec in specs:
                if not isinstance(spec, dict):
                    continue
                try:
                    _callbacks.deliver(spec, job)
                    _store.append_event(job.job_id, P.EVT_CALLBACK_DELIVERED, {"spec": spec})
                except Exception as exc:
                    _store.append_event(
                        job.job_id, P.EVT_CALLBACK_ERROR, {"spec": spec, "error": str(exc)[:500]}
                    )
            _store.mark_callback_delivered(job.job_id)

    # ── subsystem: autoclear ──────────────────────────────────────────────────
    def _autoclear(self) -> None:
        """Drop finished jobs off the board — done, failed, or killed alike.

        Runs immediately after ``_callbacks`` in the tick order, never before:
        the clear is gated on callback delivery, so running it first would just
        no-op for a tick and delay every ending by 2 s for no reason.
        """
        from lab.platform.labjobs import _store

        cleared = _store.autoclear_finished()
        if cleared:
            logger.info("auto-cleared %d finished job(s) off the board", cleared)

    # ── subsystem: retention ──────────────────────────────────────────────────
    def _retention(self) -> None:
        if not self._due("retention", RETENTION_EVERY):
            return
        from lab.platform.labjobs import _store

        purged = _store.purge_cleared(days=P.RETENTION_DAYS)
        if purged:
            logger.info("purged %d cleared job(s) past retention", purged)

    # ── subsystem: reconciliation ─────────────────────────────────────────────
    def _reconcile(self) -> None:
        if not self._live.enabled or not self._due("reconcile", PUEUE_EVERY):
            return
        from lab.platform.labjobs import _store

        for member in self._live.smembers(P.KEY_JOBS_SET):
            h = self._live.hgetall(P.KEY_JOB_HASH.format(job_id=member))
            if not h:
                # Hash TTL-expired (or v1 leftover): prune the SET member so
                # Heddle's adapter stops surfacing ghosts (verifier Finding E).
                self._live.srem(P.KEY_JOBS_SET, member)
                continue
            if member.startswith("pueue-"):
                continue
            if _store.get_job(member) is not None:
                continue
            # Liveness before import (crew's resource-existence rule): a hash is
            # only evidence of a live job if its process still exists. A leaked
            # v1 heartbeat subshell keeps a dead job's hash warm forever, and
            # importing it minted an immortal `running` card that the heartbeat
            # mirror then kept fresh — 37 zombies on the board (2026-07-15).
            # Recover only what is provably alive; drop the rest from the SET.
            if self._hash_provably_gone(h):
                self._live.srem(P.KEY_JOBS_SET, member)
                continue
            _store.submit_job(
                job_id=member,
                title=h.get("title") or h.get("label") or "(recovered)",
                kind=h.get("kind", "adhoc"),
                issuer=h.get("issuer") or None,
                host=h.get("host", ""),
                pid=int(h["pid"]) if str(h.get("pid", "")).isdigit() else None,
                status=h.get("status", P.STATUS_RUNNING),
                degraded=True,
            )
            _store.append_event(member, P.EVT_JOB_START, {"recovered": True})

    def _hash_provably_gone(self, h: dict[str, str]) -> bool:
        """True if a Valkey job hash's owning process is provably dead here.

        Mirrors :meth:`_provably_gone` but reads the raw hash (no PG row yet).
        A hash from another host, or one carrying no pid, is *unknown* rather
        than dead — never recovered-and-reaped on a guess.
        """
        import socket as _socket

        host = h.get("host") or ""
        if host and host not in ("", _socket.gethostname(), "m-box"):
            return False
        pid = h.get("pid")
        if not pid or not str(pid).isdigit():
            return False
        try:
            os.kill(int(pid), 0)
            return False
        except ProcessLookupError:
            return True
        except (PermissionError, ValueError):
            return False

    # ── loop ──────────────────────────────────────────────────────────────────
    def tick(self) -> None:
        for name, fn in (
            ("presence", self._presence),
            ("pueue_join", self._pueue_join),
            ("snapshot", self._snapshot),
            ("reaper", self._reaper),
            ("callbacks", self._callbacks),
            # Strictly after callbacks: autoclear is gated on delivery.
            ("autoclear", self._autoclear),
            ("retention", self._retention),
            ("reconcile", self._reconcile),
        ):
            try:
                fn()
            except Exception as exc:
                logger.warning("subsystem %s failed this tick: %s", name, exc)

    def _check_live_layer(self) -> None:
        """Log the live layer's state loudly and retry a disabled one.

        The client-side ``_safe`` wrapper degrades silently by design, but the
        daemon is the one place a dead Valkey MUST be visible (2026-07-15
        verifier Finding A: labjobsd ran for hours with a broken AUTH and zero
        journal lines) — and the daemon must also RECOVER when Valkey returns
        (ADR-077 §5.7), which a disable-on-first-failure client never does.
        """
        from lab.platform.labjobs._live import Live

        if self._live.enabled:
            if not self._live_warned:
                return
            self._live_warned = False
            logger.info("live layer (valkey) recovered")
            return
        if not self._live_warned:
            self._live_warned = True
            logger.warning(
                "live layer (valkey) UNAVAILABLE — bars/snapshots/presence degraded; "
                "check LAB_VALKEY_PASSWORD / LABJOBS_REDIS_URL (retrying every %ss)",
                LIVE_RETRY_SECONDS,
            )
        if self._due("live_retry", LIVE_RETRY_SECONDS):
            candidate = Live()
            if candidate.enabled:
                self._live = candidate
                self._live_warned = False
                logger.info("live layer (valkey) recovered")

    def run(self) -> int:
        from lab.platform.labjobs import _store

        try:
            _store.ensure_schema()
        except Exception as exc:
            logger.warning("ensure_schema failed (continuing, will retry via reconcile): %s", exc)
        logger.info(
            "labjobsd up (pueue=%s, valkey=%s)",
            PUEUE_BIN,
            "up" if self._live.enabled else "DOWN",
        )
        while True:
            try:
                self._check_live_layer()
                self.tick()
            except KeyboardInterrupt:
                logger.info("labjobsd stopping")
                return 0
            time.sleep(TICK_SECONDS)


def main(argv: list[str] | None = None) -> int:
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="labjobsd — the labjobs v2 daemon")
    parser.add_argument("--once", action="store_true", help="run a single tick and exit")
    args = parser.parse_args(argv)
    daemon = Daemon()
    if args.once:
        daemon.tick()
        return 0
    return daemon.run()


if __name__ == "__main__":
    raise SystemExit(main())
