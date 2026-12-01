"""Real end-to-end certificate for detection counting and zero-idle sidecar VRAM.

The sidecar is a persistent-parent + GPU-child architecture (see ``gpu_worker``):
the parent never initializes CUDA, and the GPU child is evicted after an idle
timeout. This cert measures GPU by the whole sidecar PROCESS TREE (parent + every
descendant) and proves three things:

  1. before any request the tree holds 0 GPU (the child has not spawned);
  2. during/right after a real detect the tree holds > 0 GPU (real GPU inference
     ran in the child — a stub would stay at 0) and the count is correct;
  3. after ``idle_timeout + margin`` with no requests the tree returns to 0 GPU
     (the watchdog evicted the child, freeing the whole ~310 MiB CUDA context).
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import io
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import TextIO

import httpx
from lab.vision.client import VisionClient

from lab.core.settings import get_settings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--query", required=True)
    parser.add_argument("--threshold", type=float, default=0.3)
    parser.add_argument(
        "--expected-count",
        type=int,
        default=3,
        help="Required detection count for the curated image/query (correctness anchor).",
    )
    parser.add_argument("--startup-timeout", type=float, default=600.0)
    parser.add_argument(
        "--idle-margin",
        type=float,
        default=6.0,
        help="Seconds to wait beyond LAB_VISION_IDLE_TIMEOUT_SEC before the 0-idle check.",
    )
    args = parser.parse_args()
    if not args.image.is_file():
        parser.error(f"image not found: {args.image}")
    _refuse_foreign_gpu_holder()

    idle_timeout = float(os.environ.get("LAB_VISION_IDLE_TIMEOUT_SEC", "8"))

    socket = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / (
        f"lab-vision-cert-{os.getpid()}.sock"
    )
    socket.unlink(missing_ok=True)
    with tempfile.TemporaryFile(mode="w+") as log:
        scope = _start_sidecar(socket, log, idle_timeout)
        sidecar_pid: int | None = None
        try:
            sidecar_pid = _wait_for_sidecar(socket, scope, log, args.startup_timeout)

            # (1) No request yet: the GPU child has not spawned, so the tree is 0.
            before_raw, before_mib = _tree_gpu_snapshot(sidecar_pid)
            print(f"sidecar_pid={sidecar_pid}")
            print(f"process_tree_pids={sorted(_process_tree(sidecar_pid))}")
            print("nvidia_smi_before:")
            print(before_raw or "<no compute processes>")
            print(f"tree_vram_before_mib={before_mib}")
            if before_mib != 0:
                raise RuntimeError(f"sidecar tree held {before_mib} MiB before any request")

            # (2) Real detect: correctness anchor + proof that the GPU actually ran.
            with VisionClient(socket, timeout_sec=args.startup_timeout) as client:
                response = client.detect(
                    args.image,
                    args.query,
                    threshold=args.threshold,
                    mode="auto",
                )
                during_raw, during_mib = _tree_gpu_snapshot(sidecar_pid)
            print(f"detected_count={response.count}")
            print(f"detector_model={response.model}")
            print(f"peak_vram_mib={response.metrics.peak_vram_bytes / 1024**2:.1f}")
            print(f"allocator_idle_bytes={response.metrics.idle_allocated_bytes}")
            print(f"allocator_reserved_bytes={response.metrics.idle_reserved_bytes}")
            print("nvidia_smi_during:")
            print(during_raw or "<no compute processes>")
            print(f"tree_vram_during_mib={during_mib}")
            if response.count != args.expected_count:
                raise RuntimeError(
                    f"expected detected_count={args.expected_count}, got {response.count}"
                )
            if during_mib <= 0:
                raise RuntimeError(
                    "tree held 0 GPU during inference — no real GPU work ran in the child"
                )

            # (3) Idle eviction: after idle_timeout + margin the child is gone.
            wait_for = idle_timeout + args.idle_margin
            print(f"waiting {wait_for:g}s for idle eviction (idle_timeout={idle_timeout:g}s)...")
            deadline = time.monotonic() + wait_for
            after_mib = -1
            after_raw = ""
            while time.monotonic() < deadline:
                time.sleep(1.0)
                after_raw, after_mib = _tree_gpu_snapshot(sidecar_pid)
                if after_mib == 0:
                    break
            print("nvidia_smi_after_idle:")
            print(after_raw or "<no compute processes>")
            print(f"tree_vram_after_idle_mib={after_mib}")
            if after_mib != 0:
                raise RuntimeError(
                    f"sidecar tree still held {after_mib} MiB after idle eviction window"
                )
            print("zero_idle_vram=PASS")
        finally:
            if sidecar_pid is not None:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(sidecar_pid, signal.SIGTERM)
            try:
                scope.wait(timeout=30.0)
            except subprocess.TimeoutExpired:
                scope.terminate()
                scope.wait(timeout=10.0)
            socket.unlink(missing_ok=True)


def _start_sidecar(socket: Path, log: TextIO, idle_timeout: float) -> subprocess.Popen[str]:
    command = [
        "systemd-run",
        "--user",
        "--scope",
        "--quiet",
        "-p",
        "MemoryMax=12G",
        "-p",
        "MemorySwapMax=0",
        "--",
        sys.executable,
        "-m",
        "lab.vision.sidecar_main",
        "--socket",
        str(socket),
    ]
    environment = os.environ.copy()
    # Preserve this worktree's absolute source roots even though the child uses
    # the canonical repo cwd so Settings can read the host's untracked .env.
    environment["PYTHONPATH"] = os.pathsep.join(path for path in sys.path if path)
    environment["LAB_VISION_IDLE_TIMEOUT_SEC"] = str(idle_timeout)
    return subprocess.Popen(
        command,
        stdout=log,
        stderr=subprocess.STDOUT,
        text=True,
        cwd=get_settings().code_root,
        env=environment,
    )


def _wait_for_sidecar(
    socket: Path,
    process: subprocess.Popen[str],
    log: TextIO,
    timeout_sec: float,
) -> int:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"sidecar exited during startup:\n{_read_log(log)}")
        if socket.exists():
            try:
                transport = httpx.HTTPTransport(uds=str(socket))
                with httpx.Client(transport=transport, base_url="http://lab-vision") as client:
                    response = client.get("/health")
                    response.raise_for_status()
                    return int(response.json()["pid"])
            except (httpx.HTTPError, KeyError, ValueError):
                pass
        time.sleep(0.25)
    raise TimeoutError(f"sidecar did not become healthy:\n{_read_log(log)}")


def _read_log(log: TextIO) -> str:
    log.flush()
    log.seek(0)
    return log.read()


def _process_tree(root_pid: int) -> set[int]:
    """Return ``root_pid`` and every descendant, via /proc (dependency-free)."""
    tree = {root_pid}
    frontier = [root_pid]
    while frontier:
        pid = frontier.pop()
        for child in _child_pids(pid):
            if child not in tree:
                tree.add(child)
                frontier.append(child)
    return tree


def _child_pids(pid: int) -> list[int]:
    children: list[int] = []
    task_dir = Path(f"/proc/{pid}/task")
    try:
        thread_dirs = list(task_dir.iterdir())
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        return children
    for thread in thread_dirs:
        try:
            raw = (thread / "children").read_text()
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
        children.extend(int(token) for token in raw.split())
    return children


def _nvidia_compute_apps() -> str:
    return subprocess.check_output(
        [
            "nvidia-smi",
            "--query-compute-apps=pid,used_memory",
            "--format=csv,noheader,nounits",
        ],
        text=True,
    ).strip()


def _tree_gpu_snapshot(root_pid: int) -> tuple[str, int]:
    """Sum nvidia-smi used_memory (MiB) over every pid in the sidecar tree."""
    tree = _process_tree(root_pid)
    raw = _nvidia_compute_apps()
    total = 0
    for row in csv.reader(io.StringIO(raw)):
        if len(row) >= 2 and int(row[0].strip()) in tree:
            total += int(row[1].strip())
    return raw, total


def _refuse_foreign_gpu_holder() -> None:
    raw = _nvidia_compute_apps()
    heavy: list[str] = []
    for row in csv.reader(io.StringIO(raw)):
        if len(row) < 2:
            continue
        pid = int(row[0].strip())
        used_mib = int(row[1].strip())
        if pid != os.getpid() and used_mib > 3072:
            heavy.append(f"pid={pid} used_memory={used_mib} MiB")
    if heavy:
        raise RuntimeError(
            "foreign GPU process exceeds 3 GiB; wait, do not evict: " + ", ".join(heavy)
        )


if __name__ == "__main__":
    main()
