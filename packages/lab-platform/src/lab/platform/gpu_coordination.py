"""Unified GPU coordination: probe + lease together.

The two primitives live in separate modules for historical reasons:

* :mod:`lab.core.gpu_lease` — Valkey-backed mutual exclusion (the bouncer).
* :mod:`lab.platform.gpu_probe` — ``nvidia-smi`` + ollama state probe.

This module composes them into the call sites that actually load torch models:

* :func:`with_gpu_for` — wait for the GPU to be free (probe + lease), then
  acquire the lease for the duration of a context.
* :func:`is_gpu_free_service` — opt-out for services that provably never load
  a model (e.g. EXP-030b timer actions).

Usage in a torch loader:

    from lab.platform.gpu_coordination import with_gpu_for

    with with_gpu_for("qwen3-embedding-0.6b", vram_threshold_mb=2000):
        model = SentenceTransformer(model_dir, device="cuda", revision="main")
        ...

The ``vram_threshold_mb`` is advisory metadata stored with the lease. It lets
probes and a future scheduler know how much VRAM is spoken for before the
model's memory shows up in ``nvidia-smi``.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager

from lab.core.gpu_lease import LeaseTimeout, gpu_lease
from lab.platform import gpu_probe

logger = logging.getLogger(__name__)

GPU_FREE_ENV_VARS = ("LAB_AGENT_GPU_FREE", "LAB_GPU_COORDINATION_MODE")


def _stamp_gpu_on_current_job(holder: str) -> None:
    """Record that the current labjob holds the GPU (ADR-077 §6). Fail-soft.

    Stamps ``resources.gpu=true`` + ``meta.gpu_holder=<holder>`` onto the job
    returned by ``current_job()`` (PG via ``_store`` + the Valkey hash) so the
    board shows who holds the 12 GB card. A lease taken with **no** current job is
    a violation of the "heavy work is a registered labjob" rule — logged at
    WARNING so an unattributable holder is visible. Any labjobs/PG/Valkey error is
    swallowed: GPU coordination must never fail because the registry is down.
    """
    try:
        from lab.platform.labjobs import current_job

        job = current_job()
    except Exception:
        return
    if job is None:
        logger.warning(
            "GPU lease acquired for %r with no current labjob — the holder is "
            "unattributable on the board (register heavy work as a labjob).",
            holder,
        )
        return
    try:
        from lab.platform.labjobs import _protocol as P
        from lab.platform.labjobs import _store

        _store.set_resources(job.id, {"gpu": True})
        _store.set_meta(job.id, {"gpu_holder": holder})
        job.resources["gpu"] = True
        job.meta["gpu_holder"] = holder
        job._live.hset(
            P.KEY_JOB_HASH.format(job_id=job.id),
            {"gpu": "1", "gpu_holder": holder},
            ttl=P.JOB_TTL_SECONDS,
        )
    except Exception as exc:
        logger.debug("gpu-holder stamp on labjob %s skipped (fail-soft): %s", job.id, exc)


def is_gpu_free_service() -> bool:
    """Return True if the running service has declared itself GPU-free.

    Used by timer / cron services that never load a torch model. The current
    consumers are the EXP-030b systemd units, which set
    ``LAB_AGENT_GPU_FREE=1``.
    """
    for key in GPU_FREE_ENV_VARS:
        val = os.environ.get(key, "").strip().lower()
        if val in ("1", "true", "yes", "none"):
            return True
    return False


@contextmanager
def with_gpu_for(
    owner: str,
    *,
    vram_threshold_mb: int | None = None,
    wait_sec: float = 600.0,
    ttl_sec: int = 1800,
    poll_interval_sec: float = gpu_probe.DEFAULT_POLL_INTERVAL_SEC,
) -> Iterator[str]:
    """Wait for the GPU, acquire a lease, and yield the holder tag.

    Args:
        owner: human label for the workload (model name, sweep slug, etc.).
        vram_threshold_mb: optional reservation size written into the lease.
        wait_sec: how long to wait for the GPU to become free before raising.
        ttl_sec: lease TTL; renewed by heartbeat while the context is held.
        poll_interval_sec: probe poll interval while waiting.

    Raises:
        LeaseTimeout: if the GPU is still busy/leased after ``wait_sec``.
    """
    if is_gpu_free_service():
        logger.debug("gpu-free service; skipping lease for %s", owner)
        yield "gpu-free"
        return

    if gpu_probe.gpu_busy(respect_lease=True):
        logger.info(
            "GPU busy/leased at %s load time; waiting up to %.0fs...",
            owner,
            wait_sec,
        )
        if not gpu_probe.wait_for_gpu_free(
            timeout_sec=wait_sec,
            poll_interval_sec=poll_interval_sec,
            respect_lease=True,
        ):
            raise LeaseTimeout(f"could not get the GPU for {owner!r} within {wait_sec:.0f}s")
        logger.info("GPU free; acquiring lease for %s", owner)

    with gpu_lease(
        owner,
        vram_threshold_mb=vram_threshold_mb,
        ttl_sec=ttl_sec,
        wait_sec=0.0,  # we already waited above
    ) as tag:
        _stamp_gpu_on_current_job(tag)
        yield tag
