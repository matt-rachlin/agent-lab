"""PID-file convention, signal handling, and sandbox image-hash drift guard."""

from __future__ import annotations

import contextlib
import os
import signal
import sys
from pathlib import Path
from types import FrameType
from typing import Any

from lab.core.gpu_lease import force_release
from lab.core.gpu_lease import status as gpu_lease_status
from lab.core.settings import get_settings
from lab.observability.log import get_logger


def _r() -> Any:
    """Return the lab.sweep.runner package module (for late-bound lookups)."""
    return sys.modules["lab.sweep.runner"]


log = get_logger(__name__)


# ----------------------------------------------------------------------------
# PID-file convention for inter-process status/cancel
# ----------------------------------------------------------------------------


def _pidfile_dir() -> Path:
    """Resolved at call time so LAB_SERVICES_ROOT overrides take effect."""
    return get_settings().services_root / "sweep-pids"


def __getattr__(name: str) -> object:
    # Lazy module attribute so `from runtime import PIDFILE_DIR` reflects
    # current env at import time. 2026-06-15 audit P3.1.
    if name == "PIDFILE_DIR":
        return _pidfile_dir()
    raise AttributeError(name)


# Sandbox image hash file. Recorded by `lab agent sandbox build`; read by
# the in-sweep drift guard (see `ImageHashDriftError`).
_SANDBOX_IMAGE_HASH_PATH = Path("conf/sandbox-image.sha")


class ImageHashDriftError(RuntimeError):
    """Raised when the sandbox image hash changes mid-sweep.

    F-005 EXP-002 follow-up: during EXP-002 the sweep saw three distinct
    `sandbox_image_hash` values for cells nominally descended from the same
    Containerfile commit. Root cause: a background `podman image prune`
    reaped layers between cells, triggering Containerfile rebuilds the next
    time the sweep pulled the image. The launch-time preflight catches
    mismatches against the registered experiment but NOT within-sweep
    drift — this guard closes the gap.

    The error message intentionally names both hashes so the operator can
    diff Containerfile and figure out which rebuild produced the second
    image. The sweep aborts cleanly (no further cells run) but already-
    executed cells stay in the DB tagged with whichever hash they ran
    against — F-005 analysis can still attribute results.
    """


def _read_sandbox_image_hash() -> str | None:
    """Return the recorded sandbox image hash, or None if absent.

    Written by `lab agent sandbox build`. Returns None if the file is
    missing or empty — the drift guard treats `None` as "no hash known"
    and silently skips the check (so non-agent sweeps don't blow up).

    NOTE: reads ``_SANDBOX_IMAGE_HASH_PATH`` through the runner package
    namespace so ``monkeypatch.setattr(runner_mod, "_SANDBOX_IMAGE_HASH_PATH",
    ...)`` in tests is respected at call time.
    """
    path: Path = _r()._SANDBOX_IMAGE_HASH_PATH

    if not path.exists():
        return None
    try:
        text = path.read_text().strip()
    except OSError:
        return None
    return text or None


def _pidfile_for(slug: str) -> Path:
    return _pidfile_dir() / f"{slug}.pid"


def _write_pidfile(slug: str) -> Path | None:
    """Write our PID into the slug's pidfile. Returns the path, or None on failure."""
    try:
        _pidfile_dir().mkdir(parents=True, exist_ok=True)
        path = _pidfile_for(slug)
        path.write_text(f"{os.getpid()}\n", encoding="utf-8")
        return path
    except OSError as exc:
        log.warning("sweep_pidfile_write_failed", slug=slug, error=str(exc))
        return None


def _clear_pidfile(slug: str) -> None:
    with contextlib.suppress(OSError):
        _pidfile_for(slug).unlink(missing_ok=True)


def read_pidfile(slug: str) -> int | None:
    """Return the PID recorded for an active sweep, or None if none/stale."""
    path = _pidfile_for(slug)
    if not path.exists():
        return None
    try:
        pid = int(path.read_text().strip())
    except (OSError, ValueError):
        return None
    # Stale-check: signal 0 raises if the process doesn't exist
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return None
    except PermissionError:
        return pid  # exists, just not ours
    return pid


# ----------------------------------------------------------------------------
# Signal handling: SIGTERM/SIGINT → release lease, exit cleanly. Idempotent.
# ----------------------------------------------------------------------------


_shutdown_requested = False


def _install_signal_handlers(slug: str) -> None:
    """Trap SIGTERM and SIGINT: release the GPU lease and exit cleanly.

    Idempotent — running twice is a no-op. Safe to call from non-main thread
    contexts (we only call signal.signal here, which Python guards).
    """

    def _handler(signum: int, _frame: FrameType | None) -> None:
        global _shutdown_requested  # noqa: PLW0603 — module-level flag, by design
        if _shutdown_requested:
            return
        _shutdown_requested = True
        sig_name = signal.Signals(signum).name
        log.warning("sweep_shutdown_signal", signal=sig_name, slug=slug)
        try:
            holder, _ttl = gpu_lease_status()
            if holder:
                force_release()
        except Exception as exc:
            log.error("gpu_lease_release_failed", slug=slug, error=str(exc))
        _clear_pidfile(slug)
        # Exit non-zero on cancellation (Codex runtime.py:160): sys.exit(0) made
        # pueue/schedulers classify a SIGTERM/SIGINT-cancelled sweep as SUCCESS,
        # hiding the cancellation. Use the conventional 128+signum (143=SIGTERM,
        # 130=SIGINT) so the terminal state is legibly a cancellation.
        sys.exit(128 + signum)

    for sig in (signal.SIGTERM, signal.SIGINT):
        # Skip silently if we're not on the main thread
        with contextlib.suppress(ValueError, OSError):
            signal.signal(sig, _handler)
