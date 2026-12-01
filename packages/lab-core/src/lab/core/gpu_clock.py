"""GPU memory + graphics clock locking for the duration of a sweep.

Why this exists
---------------
On NVIDIA Wayland setups (Fedora 43 + RTX 3080 Ti + Hyprland here), the GPU
display engine briefly loses sync whenever the memory clock transitions between
idle (~405 MHz) and compute (9501 MHz) states. Visible as a monitor flash.
Locking memory + graphics clocks high for the duration of a workload suppresses
the transitions and therefore the flashes.

What this module does
---------------------
`locked_high()` is a context manager that, on entry, runs
`sudo -n nvidia-smi --lock-memory-clocks=MAX,MAX --lock-gpu-clocks=MAX,MAX`,
and on exit (including KeyboardInterrupt / exception), runs
`--reset-memory-clocks --reset-gpu-clocks`.

It is **defensive**: if sudo is not passwordless, if nvidia-smi is missing, or
if the host has no NVIDIA GPU at all, it logs a single warning and yields
without doing anything — sweeps still run, they just won't suppress flashes.

It is **idempotent + nest-safe** at the process level via a thread-safe counter:
multiple nested `locked_high()` blocks share one underlying lock; the lock is
released only when the outermost block exits.

It does **not** coordinate across processes. If you want cross-process
serialization, wrap your work in the existing GPU lease too (lab.core.gpu_lease).

Default lock values come from the card's reported max clocks; override with
`GPU_CLOCK_LOCK_MEM_MHZ` / `GPU_CLOCK_LOCK_GFX_MHZ` env vars.

Disable entirely with `GPU_CLOCK_LOCK=0`.
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import subprocess
import threading
from collections.abc import Iterator
from contextlib import contextmanager

log = logging.getLogger(__name__)

_lock = threading.Lock()
_holder_count = 0
_active = False  # True iff WE applied the lock and need to release it on exit


def _query_max(field: str) -> int | None:
    try:
        out = subprocess.run(
            ["nvidia-smi", f"--query-gpu={field}", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if out.returncode != 0:
            return None
        first = out.stdout.strip().splitlines()[0].strip()
        return int(first)
    except (OSError, ValueError, IndexError):
        return None


def _sudo_works() -> bool:
    try:
        return (
            subprocess.run(
                ["sudo", "-n", "true"],
                capture_output=True,
                timeout=2,
                check=False,
            ).returncode
            == 0
        )
    except OSError:
        return False


def _apply_lock(mem_mhz: int, gfx_mhz: int) -> bool:
    """Best-effort: lock memory + graphics clocks. Return True on success."""
    try:
        rc1 = subprocess.run(
            ["sudo", "-n", "nvidia-smi", f"--lock-memory-clocks={mem_mhz},{mem_mhz}"],
            capture_output=True,
            timeout=5,
            check=False,
        ).returncode
        rc2 = subprocess.run(
            ["sudo", "-n", "nvidia-smi", f"--lock-gpu-clocks={gfx_mhz},{gfx_mhz}"],
            capture_output=True,
            timeout=5,
            check=False,
        ).returncode
        return rc1 == 0 and rc2 == 0
    except OSError:
        return False


def _release_lock() -> None:
    """Best-effort: release clock locks. Errors are swallowed (we are usually in finally)."""
    for arg in ("--reset-memory-clocks", "--reset-gpu-clocks"):
        with contextlib.suppress(OSError):
            subprocess.run(
                ["sudo", "-n", "nvidia-smi", arg],
                capture_output=True,
                timeout=5,
                check=False,
            )


def _disabled() -> bool:
    return os.environ.get("GPU_CLOCK_LOCK", "1") in {"0", "false", "no", ""}


@contextmanager
def locked_high() -> Iterator[bool]:
    """Lock memory + graphics clocks high for the duration of the block.

    Yields True if the lock was applied (either by this call or an outer one),
    False if locking was skipped (missing nvidia-smi, no sudo, disabled, error).

    Nested calls share a single underlying lock — only the outermost release
    actually unlocks.
    """
    global _holder_count, _active  # noqa: PLW0603 — module-level holder counter is the simplest correct shape here

    if _disabled():
        yield False
        return

    if not shutil.which("nvidia-smi"):
        log.info("gpu_clock.locked_high: nvidia-smi not found; skipping")
        yield False
        return

    if not _sudo_works():
        log.warning(
            "gpu_clock.locked_high: sudo -n nvidia-smi not available; "
            "skipping clock lock (run `sudo visudo` to add a passwordless rule)"
        )
        yield False
        return

    mem_mhz = (
        int(os.environ.get("GPU_CLOCK_LOCK_MEM_MHZ", "0"))
        or _query_max("clocks.max.memory")
        or 9501
    )
    gfx_mhz = (
        int(os.environ.get("GPU_CLOCK_LOCK_GFX_MHZ", "0"))
        or _query_max("clocks.max.graphics")
        or 2100
    )

    with _lock:
        is_outermost = _holder_count == 0
        if is_outermost:
            ok = _apply_lock(mem_mhz, gfx_mhz)
            _active = ok
            if ok:
                log.info("gpu_clock: locked mem=%d gfx=%d", mem_mhz, gfx_mhz)
            else:
                log.warning("gpu_clock: lock command failed; sweeps will run without it")
        # Only take a holder slot when we are actually going to enter the
        # try/finally below. The apply-failed case does NOT increment.
        lock_failed = is_outermost and not _active
        if not lock_failed:
            _holder_count += 1

    # CRITICAL: yield OUTSIDE the `with _lock` block. `_lock` is a plain
    # (non-reentrant) Lock; suspending the generator at a `yield` while still
    # holding it would deadlock a nested locked_high() or any other thread that
    # calls it during the block. The old code yielded on the failure path from
    # inside the lock.
    if lock_failed:
        yield False
        return

    try:
        yield _active
    finally:
        with _lock:
            _holder_count -= 1
            if _holder_count == 0 and _active:
                _release_lock()
                log.info("gpu_clock: released mem + gfx locks")
                _active = False
