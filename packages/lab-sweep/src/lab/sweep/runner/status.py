"""Sweep status, cancel, and preflight helpers (second-terminal monitoring)."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg

from lab.core.gpu_lease import force_release
from lab.core.gpu_lease import status as gpu_lease_status
from lab.core.settings import get_settings
from lab.observability.log import get_logger
from lab.sweep.runner.runtime import _clear_pidfile, _pidfile_dir, read_pidfile

log = get_logger(__name__)


@dataclass
class SweepStatus:
    """Snapshot of in-flight sweep state for status reporting."""

    in_progress: list[dict[str, Any]]  # one row per active experiment_run
    gpu_lease_holder: str | None
    gpu_lease_ttl: int
    sweep_pids: list[tuple[str, int]]  # (slug, pid)


def get_sweep_status() -> SweepStatus:
    """Snapshot in-flight sweeps from the DB + GPU lease + pidfile dir."""
    rows: list[dict[str, Any]] = []
    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT r.run_id, e.slug, m.litellm_id, r.task_id, r.seed, r.started_at
            FROM experiment_runs r
            JOIN experiments e ON e.experiment_id = r.experiment_id
            JOIN models m ON m.model_id = r.model_id
            WHERE r.status IN ('running', 'in_progress')
            ORDER BY r.started_at DESC
            LIMIT 50
            """
        )
        for row in cur.fetchall():
            rows.append(
                {
                    "run_id": row[0],
                    "experiment_slug": row[1],
                    "model": row[2],
                    "task_id": int(row[3]),
                    "seed": int(row[4]),
                    "started_at": row[5],
                }
            )
    holder, ttl = gpu_lease_status()
    pids: list[tuple[str, int]] = []
    pidfile_dir = _pidfile_dir()
    if pidfile_dir.exists():
        for f in sorted(pidfile_dir.glob("*.pid")):
            slug = f.stem
            pid = read_pidfile(slug)
            if pid is not None:
                pids.append((slug, pid))
    return SweepStatus(
        in_progress=rows,
        gpu_lease_holder=holder,
        gpu_lease_ttl=ttl,
        sweep_pids=pids,
    )


def cancel_sweep(slug: str, *, release_lease: bool = True) -> dict[str, Any]:
    """Cancel an in-flight sweep by slug. Signals the runner PID with SIGTERM.

    Returns {"signaled": pid|None, "released_lease": bool}.
    """
    import signal

    pid = read_pidfile(slug)
    signaled: int | None = None
    if pid is not None:
        try:
            os.kill(pid, signal.SIGTERM)
            signaled = pid
        except (ProcessLookupError, PermissionError) as exc:
            log.warning("sweep_cancel_signal_failed", pid=pid, slug=slug, error=str(exc))
    released = False
    if release_lease:
        # Brief grace period for the signal handler; then force-release as a backstop.
        time.sleep(0.5)
        try:
            holder, _ttl = gpu_lease_status()
            if holder:
                released = force_release()
        except Exception as exc:
            log.error("gpu_lease_release_failed", slug=slug, error=str(exc))
    _clear_pidfile(slug)
    return {"signaled": signaled, "released_lease": released}


def preflight_litellm_keep_alive_or_raise(
    config_path: Path | None = None,
) -> None:
    """Read the LiteLLM proxy config; raise if any local Ollama model lacks `keep_alive`.

    Surfaced by EXP-001 postmortem: a missing `keep_alive` caused VRAM thrash
    when the proxy unloaded a model between cells of the same sweep.
    """
    from lab.sweep.preflight import check_litellm_keep_alive

    check_litellm_keep_alive(config_path)


__all__ = [
    "SweepStatus",
    "cancel_sweep",
    "get_sweep_status",
    "preflight_litellm_keep_alive_or_raise",
]
