"""Memory-capped UDS entry point for the persistent perception sidecar."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

MAX_MEMORY_BYTES = 12 * 1024**3


def main() -> None:
    from lab.platform.hf_env import pin_hf_cache

    # This call is deliberately before any Transformers import.
    pin_hf_cache()

    from lab.vision.client import default_socket_path
    from lab.vision.gpu_worker import GpuWorkerManager
    from lab.vision.service import create_app

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, default=default_socket_path())
    parser.add_argument("--no-preload", action="store_true")
    args = parser.parse_args()
    _require_memory_cap()

    # The parent (this process) holds NO models and never initializes CUDA. All
    # GPU work runs in the manager's persistent child, which is spawned lazily on
    # the first request and evicted after the idle timeout. Foundation-loader
    # warming (CPU-only) happens in that child, not here.
    manager = GpuWorkerManager(preload=not args.no_preload)
    args.socket.parent.mkdir(parents=True, exist_ok=True)
    args.socket.unlink(missing_ok=True)

    import uvicorn

    uvicorn.run(create_app(manager), uds=str(args.socket), log_level="info")


def _require_memory_cap() -> None:
    """Refuse startup outside a cgroup capped at 12 GiB or less."""
    cgroup_line = Path("/proc/self/cgroup").read_text().strip().splitlines()
    unified = next((line.split("::", 1)[1] for line in cgroup_line if "::" in line), None)
    if unified is None:
        raise RuntimeError("lab-vision requires a cgroup-v2 MemoryMax=12G cap")
    memory_max = Path("/sys/fs/cgroup") / unified.lstrip("/") / "memory.max"
    value = memory_max.read_text().strip()
    if value == "max" or int(value) > MAX_MEMORY_BYTES:
        raise RuntimeError(
            "lab-vision must run under systemd-run --user --scope "
            "-p MemoryMax=12G -p MemorySwapMax=0"
        )
    swap_max = memory_max.with_name("memory.swap.max")
    if not swap_max.is_file() or swap_max.read_text().strip() != "0":
        raise RuntimeError("lab-vision requires MemorySwapMax=0")
    if os.getpid() == 1:
        raise RuntimeError("lab-vision must not run as the host init process")


if __name__ == "__main__":
    main()
