"""GPU probe — read GPU/ollama state to avoid cron + sweep collisions.

Renamed from ``lab.platform.gpu_lease`` (2026-07-10): this module never held
a lease — it polls ``nvidia-smi`` and Ollama and reports what it sees. The
real mutual-exclusion lease lives in :mod:`lab.core.gpu_lease` (Valkey-backed,
compare-and-swap, TTL heartbeat). The deprecated module path was removed after
repository callers migrated; import probe helpers from this module directly.

Today's lesson (2026-06-20): ``steward.timer`` fired at 07:15 and loaded
gemma4:12b (10.2 GB) into Ollama, blocking Mathlib + EXP-046 dispatches
that were trying to start a few minutes later. The 12 GB envelope can't
host the steward agent + a sweep at the same time. Cron-style ML
workloads need an explicit GPU probe check.

This module provides:

- :func:`current_gpu_use_mb` — read GPU memory used via ``nvidia-smi``
- :func:`available_gpu_mb` — read free GPU memory
- :func:`gpu_busy` — true if used memory > ``threshold_mb`` (or unknown)
- :func:`wait_for_gpu_free` — poll until used memory < threshold or
  timeout, returns bool
- :func:`ollama_loaded_models` — list models currently in ollama VRAM

Usage pattern in a script:

    from lab.platform.gpu_probe import gpu_busy, wait_for_gpu_free

    if gpu_busy(threshold_mb=2000):
        # Another sweep is using the GPU; back off.
        if not wait_for_gpu_free(threshold_mb=2000, timeout_sec=600):
            print("GPU still busy after 10 min; aborting")
            sys.exit(2)
    # GPU has < 2 GB used → safe to load a large model.

Default thresholds are conservative: ``threshold_mb=2000`` (2 GB).
Chrome/X11 baseline is ~200 MB; anything above 2 GB likely means an LLM
or similar is loaded.

**Fail-safe probe (2026-07-10).** A probe failure (``nvidia-smi`` missing,
hung, or erroring) now returns ``None`` ("unknown") and logs a warning,
NOT ``0``. The old behaviour reported 0 MB used, so ``gpu_busy()`` said
"free" precisely when we'd lost visibility — the opposite of safe. Callers
treat unknown as busy: :func:`gpu_busy` returns True and
:func:`wait_for_gpu_free` never declares the GPU free while the probe is
blind.
"""

from __future__ import annotations

import json
import logging
import subprocess
import time
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_BUSY_THRESHOLD_MB = 2000
DEFAULT_POLL_INTERVAL_SEC = 5.0
DEFAULT_OLLAMA_URL = "http://localhost:11434"


def current_lease() -> tuple[str | None, int, int | None]:
    """Read the current lease without importing the Redis client at probe import time."""
    from lab.core.gpu_lease import current_lease as read_current_lease

    return read_current_lease()


def lease_held() -> bool:
    """Return True if a GPU lease is currently held.

    Fail-safe: if the lease store can't be reached, treat the GPU as held so
    callers back off rather than racing into a possibly-occupied envelope.
    """
    try:
        holder, _ttl, _vram = current_lease()
        return holder is not None
    except Exception as exc:
        logger.warning("gpu lease probe failed (%s); treating as held", exc)
        return True


def current_gpu_use_mb() -> int | None:
    """Return used GPU memory in MB across all visible devices.

    Fail-safe: returns ``None`` (unknown) if ``nvidia-smi`` is unavailable or
    errors, and logs a warning. Callers treat unknown as busy.
    """
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        lines = out.decode().strip().split("\n")
        return sum(int(line.strip()) for line in lines if line.strip().isdigit())
    except Exception as exc:
        logger.warning("nvidia-smi 'used' probe failed (%s); treating GPU as busy/unknown", exc)
        return None


def available_gpu_mb() -> int | None:
    """Return free GPU memory in MB across all visible devices.

    Fail-safe: returns ``None`` (unknown) if ``nvidia-smi`` is unavailable or
    errors, and logs a warning.
    """
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        lines = out.decode().strip().split("\n")
        return sum(int(line.strip()) for line in lines if line.strip().isdigit())
    except Exception as exc:
        logger.warning("nvidia-smi 'free' probe failed (%s); free memory unknown", exc)
        return None


def total_gpu_memory_mb() -> int | None:
    """Return total GPU memory in MB across all visible devices.

    Returns ``None`` if total VRAM cannot be probed. Keeping this as a separate
    probe also makes threshold validation testable without a real GPU.
    """
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        totals = [int(line.strip()) for line in out.decode().splitlines() if line.strip().isdigit()]
        if not totals:
            logger.warning("nvidia-smi 'total' probe returned no GPUs; total memory unknown")
            return None
        return sum(totals)
    except Exception as exc:
        logger.warning("nvidia-smi 'total' probe failed (%s); total memory unknown", exc)
        return None


def gpu_busy(*, threshold_mb: int = DEFAULT_BUSY_THRESHOLD_MB, respect_lease: bool = True) -> bool:
    """Return True if current GPU usage exceeds ``threshold_mb``.

    An unknown reading (probe failure) is treated as busy — we never claim the
    GPU is free when we can't see it.

    If ``respect_lease`` is True (default), a held Valkey lease also makes the
    GPU busy. The lease is the authoritative reservation; a model load should
    not start just because the current ``nvidia-smi`` reading hasn't risen yet.
    """
    if respect_lease and lease_held():
        return True
    used = current_gpu_use_mb()
    if used is None:
        return True
    return used > threshold_mb


def wait_for_gpu_free(
    *,
    threshold_mb: int = DEFAULT_BUSY_THRESHOLD_MB,
    free_floor_mb: int | None = None,
    timeout_sec: float = 600.0,
    poll_interval_sec: float = DEFAULT_POLL_INTERVAL_SEC,
    respect_lease: bool = True,
) -> bool:
    """Block until GPU usage falls below a used-memory ceiling or timeout.

    ``threshold_mb`` is the maximum allowed *used* memory, not a desired free
    memory floor. Alternatively, pass ``free_floor_mb`` and the used ceiling is
    computed as total VRAM minus that floor.

    Returns True on success (GPU free), False on timeout. An unknown reading
    (probe failure) is treated as busy: the function keeps waiting rather than
    declaring the GPU free while blind.

    If ``respect_lease`` is True (default), the function also waits out an
    active Valkey lease. The lease is the authoritative reservation, so a GPU
    load must not start between the moment the lease is taken and the moment
    the model actually appears in ``nvidia-smi``.
    """
    total_vram_mb = total_gpu_memory_mb()
    if free_floor_mb is not None:
        if total_vram_mb is None:
            raise RuntimeError("cannot compute a used-memory ceiling: total VRAM is unknown")
        if not 0 <= free_floor_mb <= total_vram_mb:
            raise ValueError(
                f"free_floor_mb={free_floor_mb} must be between 0 and total VRAM "
                f"({total_vram_mb} MiB)"
            )
        threshold_mb = total_vram_mb - free_floor_mb
    elif total_vram_mb is not None and threshold_mb * 5 >= total_vram_mb * 4:
        raise ValueError(
            f"threshold_mb={threshold_mb} is >= 80% of total VRAM "
            f"({total_vram_mb} MiB). threshold_mb is a used-memory ceiling, "
            "not a free-memory floor; pass free_floor_mb for a desired amount "
            "of free VRAM."
        )

    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        if respect_lease and lease_held():
            logger.info("GPU lease held; waiting %ds...", poll_interval_sec)
            time.sleep(poll_interval_sec)
            continue
        used = current_gpu_use_mb()
        if used is not None and used <= threshold_mb:
            return True
        logger.info(
            "GPU busy (%s MB used, %d MB threshold); waiting %ds...",
            "unknown" if used is None else used,
            threshold_mb,
            poll_interval_sec,
        )
        time.sleep(poll_interval_sec)
    return False


def ollama_loaded_models(*, url: str = DEFAULT_OLLAMA_URL) -> list[dict[str, Any]]:
    """Return list of models currently loaded in ollama (via /api/ps).

    Each entry has ``name``, ``size_vram`` (bytes), ``expires_at``. Empty
    list if ollama is unreachable.
    """
    try:
        import httpx

        resp = httpx.get(f"{url}/api/ps", timeout=5)
        resp.raise_for_status()
        data = resp.json()
        models = data.get("models", [])
        if not isinstance(models, list):
            return []
        return [m for m in models if isinstance(m, dict)]
    except Exception as exc:
        logger.debug("ollama /api/ps probe failed: %s", exc)
        return []


def unload_ollama_model(model_name: str, *, url: str = DEFAULT_OLLAMA_URL) -> bool:
    """Force-unload a specific model from ollama by setting keep_alive=0.

    Returns True if the unload request succeeded, False otherwise.
    """
    try:
        import httpx

        resp = httpx.post(
            f"{url}/api/generate",
            json={"model": model_name, "keep_alive": 0},
            timeout=10,
        )
        return resp.status_code == 200
    except Exception as exc:
        logger.warning("ollama unload of %s failed: %s", model_name, exc)
        return False


def gpu_state_summary() -> dict[str, Any]:
    """Return a structured snapshot of GPU + ollama + lease state, for logging.

    ``used_mb`` / ``free_mb`` / ``total_mb`` are ``None`` when the probe is
    blind; ``busy_at_2gb_threshold`` is fail-safe True in that case.
    """
    used = current_gpu_use_mb()
    free = available_gpu_mb()
    models = ollama_loaded_models()
    total = used + free if (used is not None and free is not None) else None
    try:
        holder, lease_ttl, lease_vram = current_lease()
    except Exception as exc:
        logger.debug("could not read gpu lease for summary: %s", exc)
        holder, lease_ttl, lease_vram = None, -1, None
    return {
        "used_mb": used,
        "free_mb": free,
        "total_mb": total,
        "busy_at_2gb_threshold": used is None or used > DEFAULT_BUSY_THRESHOLD_MB,
        "lease_held": holder is not None,
        "lease_holder": holder,
        "lease_ttl_sec": lease_ttl,
        "lease_vram_threshold_mb": lease_vram,
        "ollama_loaded": [
            {
                "name": m.get("name"),
                "size_vram_mb": int(m.get("size_vram", 0)) // (1024 * 1024),
                "expires_at": m.get("expires_at"),
            }
            for m in models
        ],
    }


def main() -> int:
    """CLI: print current GPU state."""

    summary = gpu_state_summary()
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if not summary["busy_at_2gb_threshold"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
