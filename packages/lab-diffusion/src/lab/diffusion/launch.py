"""Memory-capped launch seam for every diffusion model-load subprocess.

The box has been OOM-killed by uncapped model loads three times (twice
2026-07-12, once 2026-07-15 — the third was this package's own smoke
workers dispatched around the cap). ADR-076 rule 3 makes detached
memory-capped execution an INVARIANT; this module gives it teeth:

* :func:`capped_argv` — wrap any worker/scorer argv in
  ``systemd-run --user --scope`` with ``MemoryMax``/``MemorySwapMax`` so
  the kernel kills the one scope, never the box. EVERY caller that
  spawns a model-loading subprocess must build its argv through this.
* :func:`assert_memory_capped` — called by the worker entrypoints
  themselves: refuse to proceed when the process's cgroup has no finite
  memory limit. Belt for the braces — a caller that forgets
  :func:`capped_argv` gets a loud refusal, not a dead box.

Containers (podman) already run inside capped cgroups, so the guard
passes there without systemd-run. Tests and intentionally-uncapped
debugging can set ``LAB_DIFFUSION_ALLOW_UNCAPPED=1`` (logged).
"""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)

DEFAULT_MEMORY_MAX = "40G"
_ALLOW_ENV = "LAB_DIFFUSION_ALLOW_UNCAPPED"
# 48 GiB — anything at or below this counts as a real cap on a 64 GB box.
_SANE_CAP_BYTES = 48 * 1024**3


def capped_argv(
    argv: list[str],
    *,
    memory_max: str = DEFAULT_MEMORY_MAX,
    unit_hint: str | None = None,
) -> list[str]:
    """Wrap ``argv`` in a memory-capped transient systemd scope.

    Synchronous (``--scope``): the caller still waits on the child and
    reads its stdout; the kernel enforces the cap. Falls back to the bare
    argv (with a warning) only when systemd-run is unavailable AND the
    current process is already inside a capped cgroup (e.g. containers).
    """
    systemd_run = shutil.which("systemd-run")
    if systemd_run is None:
        if current_cgroup_memory_max() is None:
            logger.warning(
                "systemd-run unavailable and no inherited memory cap — "
                "launching %s uncapped (container expected to cap externally)",
                argv[0],
            )
        return argv
    wrapped = [
        systemd_run,
        "--user",
        "--scope",
        "--quiet",
        "--collect",
        "-p",
        f"MemoryMax={memory_max}",
        "-p",
        "MemorySwapMax=0",
    ]
    if unit_hint:
        wrapped += ["--unit", unit_hint]
    return wrapped + argv


def current_cgroup_memory_max() -> int | None:
    """The finite memory.max (bytes) of this process's cgroup chain, or None."""
    try:
        rel = Path("/proc/self/cgroup").read_text().strip().split(":", 2)[-1]
    except OSError:
        return None
    node = Path("/sys/fs/cgroup") / rel.lstrip("/")
    while node != node.parent and str(node).startswith("/sys/fs/cgroup"):
        mm = node / "memory.max"
        if mm.exists():
            try:
                raw = mm.read_text().strip()
            except OSError:
                raw = "max"
            if raw != "max":
                try:
                    return int(raw)
                except ValueError:
                    pass
        node = node.parent
    return None


def assert_memory_capped(*, role: str) -> None:
    """Refuse to run a model-loading process without a finite memory cap.

    ``role`` names the entrypoint for the error/log line. Override with
    ``LAB_DIFFUSION_ALLOW_UNCAPPED=1`` (tests / deliberate debugging only).
    """
    if os.environ.get(_ALLOW_ENV) == "1":
        logger.warning("%s running UNCAPPED (%s=1 override)", role, _ALLOW_ENV)
        return
    cap = current_cgroup_memory_max()
    if cap is None or cap > _SANE_CAP_BYTES:
        raise SystemExit(
            f"REFUSED: {role} has no finite memory cap "
            f"(cgroup memory.max={'none' if cap is None else cap}). "
            "Model loads have OOM-killed this box; launch via "
            "lab.diffusion.launch.capped_argv / systemd-run "
            f"-p MemoryMax={DEFAULT_MEMORY_MAX} -p MemorySwapMax=0, or set "
            f"{_ALLOW_ENV}=1 if you truly mean it (ADR-076 rule 3)."
        )
